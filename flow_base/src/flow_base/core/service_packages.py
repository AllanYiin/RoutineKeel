"""Workflow package preflight, installation, updates and cache transfer."""
from __future__ import annotations

import os
from pathlib import Path

from ..runtime import FlowError, read_json


def _preflight_archive(service, archive):
    from ..workflow_sources import checked_package_path

    supplied = Path(archive).expanduser()
    path = Path(os.path.abspath(service.workspace.root / supplied))
    if not path.is_relative_to(service.workspace.root) and path not in service.authorized_external_paths:
        raise FlowError('PERMISSION_DENIED', 'Service 未授權讀取此工作流套件。')
    return checked_package_path(path)


def workflow_preflight(service, archive):
    from .package_preflight import inspect_package

    return inspect_package(service.workspace, service._preflight_archive(archive))


def preflight_install_sha256(service, archive, expected):
    from .package_preflight import check_receipt

    return check_receipt(service.workspace, service._preflight_archive(archive), expected)


def install_workflow(service, *, archive=None, draft_id=None, resolution=None, cases=None,
                     build_id=None, install_hash=None, member=None, offset=0, _approval=None,
                     preflight_sha256=None):
    from ..blueprints import installer
    from ..blueprints.source import require
    if archive is not None:
        require(all(v is None for v in (draft_id, resolution, cases, build_id, install_hash, member)),
                '先匯入藍圖，再依草稿識別碼試做')
        checked = None if preflight_sha256 is None else service.preflight_install_sha256(archive, preflight_sha256)
        return installer.import_source(service.workspace, service._path(archive, allow_external=True), expected_sha=checked)
    require(preflight_sha256 is None, '預檢指紋須搭配套件附件。')
    if member is not None:
        require(all(v is None for v in (resolution, cases, build_id, install_hash)), '預覽只接受成員名稱與位移')
        return installer.read_member(service.workspace, draft_id, member, offset)
    if resolution is not None:
        require(build_id is None and install_hash is None, '試做與正式安裝須分開')
        return installer.verify(service.workspace, draft_id, resolution, cases)
    if build_id is not None or install_hash is not None:
        require(build_id and install_hash and cases is None, '正式安裝需要建置編號與驗證指紋')
        return installer.install(service.workspace, draft_id, build_id, install_hash, approval=_approval)
    require(cases is None, '試做需要 resolution 與 cases')
    folder = installer.draft_dir(service.workspace, draft_id)
    require((folder / 'blueprint.json').is_file(), '找不到草稿')
    return {'source': read_json(folder / 'blueprint.json'),
            'builds': [read_json(p) for p in sorted(folder.glob('builds/*/verification.json'))]}


def preview_workflow_update(service, archive, *, task=None):
    from ..package_updates import preview_update
    return preview_update(service.workspace, service._path(archive, allow_external=True), task)


def update_workflow(service, archive, *, plan_hash, task=None):
    from ..package_updates import apply_update
    return apply_update(service.workspace, service._path(archive, allow_external=True), plan_hash, task)


def rollback_workflow_update(service, update_id):
    from ..package_updates import rollback_update
    return rollback_update(service.workspace, update_id)


def recover_workflow_update(service):
    from ..package_updates import recover_update
    return recover_update(service.workspace)


def transfer_cache(service, task_id, *, direction, source=None, output=None, resources=None, overrides=None):
    from ..resources import export_resources, import_resources
    task = service.workspace.task(task_id)
    adapter = task.load(service.workspace.runtime)
    task.configuration(service.workspace.runtime, overrides or {})
    if not hasattr(adapter, 'resources'):
        raise FlowError('TASK_CAPABILITY', '此流程沒有可攜資源')
    catalogue = adapter.resources()
    if direction == 'export':
        if output is None or not resources:
            raise FlowError('INVALID_CONFIGURATION', '匯出需要目標檔與資源名稱')
        return export_resources(service.workspace.runtime, service._path(output, allow_external=True),
                                resources or [], catalogue)
    if direction == 'import':
        if source is None:
            raise FlowError('INVALID_CONFIGURATION', '匯入需要來源檔')
        return import_resources(service.workspace.runtime, service._path(source, allow_external=True), catalogue)
    raise FlowError('INVALID_CONFIGURATION', '未知的快取傳輸方向')
