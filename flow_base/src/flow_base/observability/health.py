"""Read-only observations for Doctor's state and installed-product checks."""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from routinekeel_contracts.runtime_environment import (
    PRODUCT_ENVIRONMENT_MARKER,
    product_manifest_path,
    PRODUCT_STATE,
    active_product_environment,
    product_environment,
    product_upgrade_error,
)

from .. import __version__
from ..core.queue import EXECUTION_ID
from ..runtime import FlowError, sha256
from ..storage.readonly import observed_at

QUEUE_AGE_SECONDS = 300


def check(name, status, code, message, next_action, at, **evidence):
    return {'name': name, 'status': status, 'code': code, 'scope': name, 'message': message,
            'next_action': next_action, 'observed_at': at,
            'query': {'cli': 'doctor --format=json', 'mcp': 'doctor'}, **evidence}


def _database_evidence(db):
    integrity = db.execute('PRAGMA quick_check').fetchone()[0]
    schema = db.execute('PRAGMA user_version').fetchone()[0]
    result = {'integrity': integrity, 'schema_version': schema, 'oldest': None, 'leases': [], 'queue_readable': False}
    if integrity != 'ok':
        return result
    queue_columns = {row['name'] for row in db.execute('PRAGMA table_info(execution_queue)')}
    if {'execution_id', 'status', 'submitted_at'} <= queue_columns:
        result['queue_readable'] = True
        oldest = db.execute("SELECT execution_id,submitted_at FROM execution_queue WHERE status='queued' "
                            'ORDER BY julianday(submitted_at), execution_id LIMIT 1').fetchone()
        result['oldest'] = dict(oldest) if oldest else None
    if {'execution_id', 'status', 'worker_token', 'lease_expires_at'} <= queue_columns:
        result['leases'].extend(dict(row) for row in db.execute("""SELECT execution_id AS id,lease_expires_at,
            'execution_queue' AS authority FROM execution_queue
            WHERE status IN ('dispatching','running','cancel_requested') AND worker_token IS NOT NULL"""))
    run_columns = {row['name'] for row in db.execute('PRAGMA table_info(run_executions)')}
    if {'run_id', 'execution_status', 'supervisor_token', 'lease_expires_at'} <= run_columns:
        result['leases'].extend(dict(row) for row in db.execute("""SELECT run_id AS id,lease_expires_at,
            'run_executions' AS authority FROM run_executions
            WHERE execution_status IN ('preparing','running','publishing','cancelling') AND supervisor_token IS NOT NULL"""))
    return result


def _queue_check(data, at, source):
    oldest = data.get('oldest')
    age = None
    if oldest:
        try:
            age = max(0.0, (datetime.fromisoformat(at) - datetime.fromisoformat(oldest['submitted_at'])).total_seconds())
        except (TypeError, ValueError):
            pass
    evidence = {'source': source, 'threshold_seconds': QUEUE_AGE_SECONDS, 'oldest': oldest, 'age_seconds': age}
    if not data.get('queue_readable') or (oldest is not None and age is None):
        return check('queue', 'unknown', 'QUEUE_OBSERVATION_UNAVAILABLE', '無法確認排隊年齡。',
                     '核對 SQLite 檢查結果後重新查詢。', at, **evidence)
    if age is not None and age >= QUEUE_AGE_SECONDS:
        execution_id = oldest['execution_id']
        if isinstance(execution_id, str) and EXECUTION_ID.fullmatch(execution_id):
            evidence['follow_up'] = {'cli': ['execution-status', execution_id], 'mcp': 'get_workflow_status',
                                     'arguments': {'execution_id': execution_id}}
        return check('queue', 'warning', 'QUEUE_OLDEST_AGED', '最舊待處理工作已排隊至少 300 秒。',
                     '查詢同一 execution_id 的狀態，並確認 Worker 的租約。', at, **evidence)
    return check('queue', 'ok', 'QUEUE_AGE_OK', '待處理工作未達提醒門檻。', None, at, **evidence)


def _worker_check(data, at, source):
    leases = []
    for row in data.get('leases', []):
        try:
            expires = float(row['lease_expires_at'])
        except (TypeError, ValueError):
            expires = None
        if expires is None or not math.isfinite(expires):
            leases.append({**row, 'lease_expires_at': None, 'state': 'unknown'})
        else:
            state = 'expired' if expires < datetime.fromisoformat(at).timestamp() else 'current'
            leases.append({**row, 'lease_expires_at': expires, 'state': state})
    evidence = {'source': source, 'leases': leases}
    if any(row['state'] == 'expired' for row in leases):
        return check('worker', 'warning', 'WORKER_LEASE_EXPIRED', '執行記錄中有租約逾期。',
                     '查詢原執行記錄的狀態與事件。', at, **evidence)
    if not leases or any(row['state'] == 'unknown' for row in leases):
        return check('worker', 'unknown', 'WORKER_OBSERVATION_UNAVAILABLE', '目前缺少完整的 Worker 租約觀測。',
                     '有待處理工作時，查詢原 execution_id 並確認本機 Worker。', at, **evidence)
    return check('worker', 'ok', 'WORKER_LEASE_CURRENT', '觀測到有效執行租約。', None, at, **evidence)


def observe_database(runtime):
    from ..storage.migrations import MIGRATIONS

    observation = runtime.read_state(_database_evidence)
    at, source = observation.observed_at, observation.source()
    data = observation.value or {}
    evidence = {'source': source, 'wal_visible': observation.wal_visible,
                'wal_bytes': observation.wal_bytes, 'schema_version': data.get('schema_version')}
    if observation.code == 'DB_NOT_INITIALIZED':
        sqlite = check('sqlite', 'warning', observation.code, '狀態資料庫尚未建立。',
                       '首次執行流程時由底座建立；此檢查不會建立資料庫。', at, **evidence)
    elif observation.code:
        sqlite = check('sqlite', 'warning' if observation.code == 'DB_BUSY' else 'error',
                       observation.code, '無法取得狀態資料庫的安全唯讀觀測。',
                       '保留原檔，確認資料庫權限與寫入狀況後重新查詢。', at, **evidence)
    else:
        integrity, schema = data['integrity'], data['schema_version']
        message = f'資料庫完整性：{integrity}；schema 版本：{schema}。'
        if integrity == 'ok' and 1 <= schema <= MIGRATIONS[-1].VERSION:
            sqlite = check('sqlite', 'ok', 'DB_READ_OK', message, None, at, **evidence)
        elif integrity == 'ok' and schema == 0:
            sqlite = check('sqlite', 'warning', 'DB_SCHEMA_LEGACY', message, '依 migration 指引先備份再升級。', at, **evidence)
        else:
            code = 'SCHEMA_TOO_NEW' if integrity == 'ok' else 'SCHEMA_MISMATCH'
            sqlite = check('sqlite', 'error', code, message, '停止寫入，依 migration 備份指引查核。', at, **evidence)
    return sqlite, _queue_check(data, at, source), _worker_check(data, at, source)


def _studio_version():
    from ..studio import studio_python

    try:
        python = studio_python()
        if python == Path(sys.executable):
            return version('workflow-studio')
        probe = subprocess.run([str(python), '-I', '-B', '-c',
                                'from importlib.metadata import version; print(version("workflow-studio"))'],
                               capture_output=True, check=True, encoding='utf-8', timeout=2)
        return probe.stdout.strip() or None
    except (FlowError, OSError, PackageNotFoundError, subprocess.SubprocessError):
        return None


def observe_versions():
    studio = _studio_version()
    return check('versions', 'ok' if studio else 'unknown', 'VERSIONS_OBSERVED' if studio else 'STUDIO_VERSION_UNAVAILABLE',
                 f'底座版本 {__version__}；Studio 版本 {studio or "未確認"}。',
                 None if studio else '核對目前可讀取的 Studio 安裝。', observed_at(),
                 runtime_version=__version__, studio_version=studio)


def observe_product(root, versions):
    at = observed_at()
    manifest_path = product_manifest_path(root)
    if not manifest_path.exists() and not manifest_path.is_symlink():
        return check('product', 'unknown', 'PRODUCT_MANIFEST_UNAVAILABLE', '工作區未提供產品 manifest。',
                     '使用已安裝產品的工作區查詢產品摘要。', at, matches_manifest=None)
    evidence = {'matches_manifest': None, 'version': None, 'manifest_sha256': None, 'active_manifest_sha256': None}
    try:
        if manifest_path.is_symlink():
            raise ValueError('Linked product manifest')
        body = manifest_path.read_bytes()
        manifest = json.loads(body)
        evidence.update(version=manifest['version'], manifest_sha256=hashlib.sha256(body).hexdigest())
        active_path = root / PRODUCT_STATE / 'active.json'
        environment = active_product_environment(root)
        if environment is None:
            if not active_path.exists() and not active_path.is_symlink():
                return check('product', 'unknown', 'PRODUCT_ACTIVATION_UNAVAILABLE', '找不到使用中產品包的啟用紀錄。',
                             '確認工作區的已安裝產品。', at, **evidence)
            raise ValueError('Invalid product activation receipt')
        active = json.loads(active_path.read_bytes())
        active_digest = active['fingerprint']['manifest_sha256']
        evidence['active_manifest_sha256'] = active_digest
        marker = (environment / PRODUCT_ENVIRONMENT_MARKER).read_text(encoding='ascii')
        components = manifest['components']
        if (manifest['schema_version'] != 1 or not manifest['wheels'] or active.get('ready') is not True
                or active_digest != evidence['manifest_sha256'] or active_digest != marker
                or active.get('version') != manifest['version'] or active.get('components') != components
                or (product_environment(sys.prefix) is not None and Path(sys.prefix).resolve() != environment)
                or (Path(sys.prefix).resolve() == environment and (
                    components['flow-base'] != versions['runtime_version'] or
                    components['workflow-studio'] != versions['studio_version']))):
            raise ValueError('Product activation or versions differ from manifest')
        for name in manifest['wheels']:
            wheel = root / name
            if wheel.resolve() != wheel or not wheel.is_relative_to(root) or sha256(wheel) != manifest['files'][name]:
                raise ValueError('Product wheel differs from manifest')
    except (ValueError, TypeError, KeyError):
        return check('product', 'error', 'PRODUCT_MANIFEST_MISMATCH', '使用中產品包與 manifest 不一致。',
                     '保留安裝資料，核對原產品包與啟用紀錄。', at, **{**evidence, 'matches_manifest': False})
    except OSError:
        return check('product', 'unknown', 'PRODUCT_EVIDENCE_UNAVAILABLE', '無法讀取完整產品摘要。',
                     '確認產品包、manifest 與啟用紀錄的讀取權限。', at, **evidence)
    if product_upgrade_error(root):
        return check('product', 'warning', 'PRODUCT_UPGRADE_PENDING', '產品升級尚未完成。',
                     '以原啟動器查詢、接續或回復原升級。', at, **{**evidence, 'matches_manifest': True})
    return check('product', 'ok', 'PRODUCT_MANIFEST_MATCH', '啟用紀錄與產品套件符合 manifest。', None,
                 at, **{**evidence, 'matches_manifest': True})
