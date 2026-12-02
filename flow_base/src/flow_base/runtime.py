"""Shared runtime infrastructure. Does not import any speech/ML package."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import time
import uuid
import warnings
from contextlib import closing, contextmanager
from contextvars import ContextVar
from pathlib import Path

from filelock import FileLock, Timeout

from . import __version__

_DISPOSABLE_TRIAL_ROOT = ContextVar("disposable_trial_root", default=None)


@contextmanager
def disposable_trial_writes(workspace: Path):
    """Flush case scratch files without syncing them before the verifier exits."""
    root = workspace.resolve()
    scope = _DISPOSABLE_TRIAL_ROOT.set(root)
    try:
        yield
    finally:
        _DISPOSABLE_TRIAL_ROOT.reset(scope)


def sync_file(file, path: Path):
    """Persist writes outside trial scratch, including its retained evidence."""
    file.flush()
    root = _DISPOSABLE_TRIAL_ROOT.get()
    if root is not None:
        try:
            logical = path.absolute().relative_to(root)
            resolved = path.resolve().relative_to(root)
            if all(relative.parts and relative.parts[0] != "evidence" for relative in (logical, resolved)):
                return
        except (OSError, RuntimeError, ValueError):
            pass
    os.fsync(file.fileno())


class FlowError(Exception):
    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code, self.details = code, details

    def as_dict(self):
        return {"ok": False, "error": {"code": self.code, "message": str(self), "details": self.details}}


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_json(path):
    with Path(path).open(encoding="utf-8") as f:
        return json.load(f)


def atomic_json(path: Path, value):
    atomic_bytes(path, (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())


def atomic_bytes(path: Path, value: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".writing-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(value)
            sync_file(f, Path(temp))
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def atomic_copy(source: Path, target: Path):
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".copy-", dir=target.parent)
    try:
        with source.open("rb") as src, os.fdopen(fd, "wb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
            sync_file(dst, Path(name))
        os.replace(name, target)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def event(name, **data):
    from .presentation import render_event
    render_event(name, data)


def default_home() -> Path:
    override = os.environ.get("FLOW_BASE_HOME")
    if override:
        return Path(override).expanduser().resolve()
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "flow_base"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/flow_base"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "flow_base"


def existing_parent(path: Path):
    while not path.is_dir():
        if path.parent == path:
            raise OSError('找不到可用的磁碟目錄')
        path = path.parent
    return path


def free_bytes(path: Path):
    return shutil.disk_usage(existing_parent(path)).free


def memory_info():
    """Best-effort observation. Unknown is never reported as zero RAM."""
    try:
        if sys.platform.startswith("linux"):
            fields = {}
            for line in Path("/proc/meminfo").read_text().splitlines():
                key, value = line.split(":", 1)
                fields[key] = int(value.split()[0]) * 1024
            return {"total": fields["MemTotal"], "available": fields.get("MemAvailable"), "source": "proc"}
        if os.name == "nt":
            import ctypes
            class MemoryStatus(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                    ["total", "available", "total_page", "available_page", "total_virtual", "available_virtual", "extended"]]
            status = MemoryStatus()
            status.length = ctypes.sizeof(status)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return {"total": status.total, "available": status.available, "source": "GlobalMemoryStatusEx"}
        if sys.platform == "darwin":
            total = int(run_process(["sysctl", "-n", "hw.memsize"], timeout=5).strip())
            return {"total": total, "available": None, "source": "sysctl"}
    except (OSError, ValueError, FlowError):
        pass
    return {"total": None, "available": None, "source": "unknown"}


def require_space(path: Path, required: int):
    available = free_bytes(path)
    from .core.run_context import current

    scope = current()
    if scope is not None:
        from .efficiency.operation_metrics import record_operation

        record_operation(scope.runtime, "space", {"required_bytes": required, "available_bytes": available})
    if available < required:
        raise FlowError("DISK_SPACE", "Not enough free disk space", required=required, available=available, path=str(path))


def log_tail(log, limit=8000):
    if log is None:
        return ''
    try:
        with Path(log).open('rb') as source:
            source.seek(0, 2)
            source.seek(max(0, source.tell() - limit))
            return source.read(limit).decode('utf-8', errors='replace')
    except OSError:
        return ''


def run_process(argv, *, timeout=60, cwd=None, env=None, log: Path | None = None, progress=None,
                cancel_event=None, grace_seconds=10, max_log_bytes=4_000_000,
                max_log_segments=4, process_observation=None):
    from .execution.process import run_process as controlled
    return controlled(argv, timeout=timeout, cwd=cwd, env=env, log=log, progress=progress,
                      cancel_event=cancel_event, grace_seconds=grace_seconds,
                      max_log_bytes=max_log_bytes, max_log_segments=max_log_segments,
                      process_observation=process_observation)


def inspect_environment(home: Path, output: Path | None = None):
    from .hardware import inspect_gpu
    gpu = inspect_gpu(run_process)
    return {"schema_version": 1, "runtime_version": __version__, "os": platform.system(), "machine": platform.machine(),
            "python": {"executable": sys.executable, "version": platform.python_version(), "bits": 64 if sys.maxsize > 2**32 else 32},
            "uv": shutil.which("uv"), "gpu": gpu, "memory": memory_info(), "home": str(home),
            "free_bytes": {"home": free_bytes(home), "output": free_bytes(output or Path.cwd())},
            "profile_support": "Declared by each installed workflow"}


class Runtime:
    def __init__(self, home: Path | None = None):
        self.home = (home or default_home()).expanduser().resolve()
        self.external_profiles = {}
        self.workers = {}
        self.logs = self.home.parent / "share_logs"
        self.secret_names = {"FLOW_BASE_API_KEY"}
        self._legacy_action_context = ContextVar(f'action_context_{id(self)}', default=None)

    @property
    def workspace_root(self):
        parent = self.home.parent
        if parent.name == 'flow_base' and (parent.parent / 'workflows').is_dir():
            return parent.parent.resolve()
        return parent.resolve()

    @property
    def action_context(self):
        """Compatibility facade for adapters that read action metadata."""
        from .core.run_context import current
        context = current(self)
        return context.action_payload if context and context.action_payload is not None else self._legacy_action_context.get()

    @action_context.setter
    def action_context(self, value):
        self._legacy_action_context.set(value)

    def record_token_usage(self, request_id, usage=None, *, pending=False):
        """Adapters register provider receipts without sharing prompt/response text."""
        from .presentation import ACTIVE
        reporter = ACTIVE.get()
        if reporter is None:
            raise FlowError('RUN_CONTEXT_REQUIRED', 'Token receipts require an active workflow run')
        if not isinstance(request_id, str) or not request_id:
            raise FlowError('USAGE_REQUEST_ID', 'A stable request ID is required')
        reporter.token_receipt(request_id, usage, pending=pending)

    def initialize(self, *, recover_runs=True):
        self.home.mkdir(parents=True, exist_ok=True)
        # Journal mode belongs to the database. Serialize the initial transition
        # across processes; ordinary connections must not try to change it.
        with FileLock(self.home / 'state.initialize.lock', timeout=30):
            database = self.home / 'state.sqlite3'
            existed = database.exists()
            with closing(self.connect()) as db:
                from .storage.migrations import migrate
                migrate(db, database, existed=existed)
                if db.execute("PRAGMA journal_mode").fetchone()[0] != "wal":
                    db.execute("PRAGMA journal_mode=WAL")
            if not recover_runs:
                return
            from .core.lifecycle import RunStore
            from .execution.supervisor import identity_matches
            from .storage.delivery import recover_graph_previews
            recover_graph_previews(self)
            store = RunStore(self)
            store.reconcile(identity_matches)
            from .storage.delivery import delivery_root, recover_transactions
            with closing(self.connect()) as db:
                outputs = {row[0] for row in db.execute(
                    'SELECT DISTINCT r.output FROM runs r JOIN deliveries d ON d.run_id=r.run_id WHERE r.output IS NOT NULL'
                )}
                if db.execute("SELECT 1 FROM sqlite_master WHERE name='handoff_receipts' AND type='table'").fetchone():
                    outputs.update(row[0] for row in db.execute(
                        """SELECT json_extract(h.evidence_json,'$.output') FROM handoff_receipts h
                           WHERE h.issuer='runtime' AND h.stage='delivery.publish' AND h.status='intent'
                           AND NOT EXISTS (SELECT 1 FROM handoff_receipts done WHERE done.issuer=h.issuer
                                           AND done.stage=h.stage AND done.operation_key=h.operation_key
                                           AND done.status IN ('committed','superseded'))"""
                    ) if row[0])
            for name in sorted(outputs):
                try:
                    output = Path(name).resolve()
                    if not delivery_root(output).is_dir():
                        continue
                    path = self.home / 'locks' / (digest('output:' + str(output)) + '.lock')
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with FileLock(path, timeout=0.1):
                        recover_transactions(output, store)
                except (FlowError, OSError, Timeout):
                    # Read-only history remains available; a later output lock retries.
                    continue

    def connect(self):
        db = sqlite3.connect(self.home / "state.sqlite3", timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=30000")
        db.execute("PRAGMA foreign_keys=ON")
        trial_root = _DISPOSABLE_TRIAL_ROOT.get()
        if trial_root is not None:
            try:
                trial_database = (self.home / "state.sqlite3").resolve()
            except (OSError, RuntimeError):
                pass
            else:
                if trial_database == trial_root / "share_states" / "state.sqlite3":
                    db.execute("PRAGMA synchronous=NORMAL")
        return db

    def read_state(self, query):
        from .storage.readonly import read_state

        return read_state(self.home / 'state.sqlite3', query)

    def register_flow(self, task_id, version, fingerprint, title, *, preserve_existing=False):
        self.initialize()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT flow_id FROM flows WHERE task_id=?', (task_id,)).fetchone()
            now = time.time()
            if row:
                flow_id = row['flow_id']
                if not preserve_existing:
                    db.execute('UPDATE flows SET version=?,fingerprint=?,title=?,updated=? WHERE flow_id=?',
                               (version, fingerprint, title, now, flow_id))
            else:
                flow_id = 'flow_' + digest({'task_id': task_id})[:32]
                db.execute('INSERT INTO flows VALUES(?,?,?,?,?,?,?)',
                           (flow_id, task_id, version, fingerprint, title, now, now))
        return flow_id

    def start_run(self, flow_id, source, output, *, job_id=None, spec_hash=None, idempotency_key=None,
                  revision_fingerprint=None, revision_version=None):
        from .core.lifecycle import RunStore
        self.initialize()
        with closing(self.connect()) as db:
            flow = db.execute('SELECT version,fingerprint FROM flows WHERE flow_id=?', (flow_id,)).fetchone()
        if flow is None:
            raise FlowError('FLOW_UNKNOWN', '找不到已登錄工作流', flow_id=flow_id)
        job_id = job_id or digest({'flow_id': flow_id, 'source': str(source), 'output': str(output)})[:32]
        fingerprint = revision_fingerprint if revision_fingerprint is not None else flow['fingerprint']
        version = revision_version if revision_version is not None else flow['version']
        revision_id = 'rev_' + digest({'flow_id': flow_id, 'version': version, 'fingerprint': fingerprint})[:32]
        spec_hash = spec_hash or digest({'revision_id': revision_id, 'source': str(source), 'output': str(output)})
        run_id = 'run_' + uuid.uuid4().hex
        actual = RunStore(self).create(run_id=run_id, job_id=job_id, revision_id=revision_id,
                                     spec_hash=spec_hash, idempotency_key=idempotency_key,
                                     flow_id=flow_id, source=source, output=output,
                                     revision_fingerprint=fingerprint, revision_version=version)
        if actual == run_id:
            from .observability.events import EventRecorder
            EventRecorder(self, run_id, self.logs / flow_id / run_id).record('run.created')
        return actual

    def update_run(self, run_id, status, *, job_id=None, error=None, finished=False):
        with self.connect() as db:
            db.execute('UPDATE runs SET status=?,job_id=COALESCE(?,job_id),error=?,finished=? WHERE run_id=?',
                       (status, job_id, error, time.time() if finished else None, run_id))

    def history(self, flow_id=None, limit=30):
        self.initialize()
        with self.connect() as db:
            if flow_id:
                rows = db.execute('SELECT * FROM runs WHERE flow_id=? ORDER BY started DESC LIMIT ?', (flow_id, limit))
            else:
                rows = db.execute('SELECT * FROM runs ORDER BY started DESC LIMIT ?', (limit,))
            return [dict(row) for row in rows]

    def events(self, run_id, *, cursor=None, limit=100):
        self.initialize()
        with closing(self.connect()) as db:
            row = db.execute('SELECT flow_id FROM runs WHERE run_id=?', (run_id,)).fetchone()
        if row is None:
            raise FlowError('RUN_UNKNOWN', '找不到指定 Run', run_id=run_id)
        from .observability.events import EventRecorder
        return EventRecorder(self, run_id, self.logs / row['flow_id'] / run_id).read(cursor=cursor, limit=limit)

    @contextmanager
    def lock(self, key, timeout=1):
        self.initialize()
        with self.state_lock(key, timeout):
            yield

    @contextmanager
    def state_lock(self, key, timeout=1):
        """Serialize local state changes without recovering unrelated Runs."""
        path = self.home / "locks" / (digest(key) + ".lock")
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(path, timeout=timeout):
                yield
        except Timeout as e:
            raise FlowError("BUSY", "Another process holds this resource/workflow lock", key=str(key)) from e

    def cached(self, key):
        return self.lookup_cache(key)[0]

    def lookup_cache(self, key):
        from .outputs import reject_links

        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM steps WHERE cache_key=? AND status='done'", (key,)).fetchone()
        if row is None:
            return None, 'miss'
        if not isinstance(row["artifact"], str):
            return None, 'invalid_result'
        relative = Path(row["artifact"])
        if relative.anchor or ".." in relative.parts:
            return None, 'invalid_scope'
        path = self.home / relative
        try:
            reject_links(path)
            if path.is_file() and sha256(path) == row["artifact_hash"]:
                return path, 'hit'
        except FlowError:
            return None, 'invalid_scope'
        except OSError:
            pass
        return None, 'invalid_result'

    def remember(self, key, artifact):
        relative = artifact.resolve().relative_to(self.home).as_posix()
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO steps VALUES(?,?,?,?,?)",
                       (key, "done", relative, sha256(artifact), time.time()))

    def profile_source(self, profile):
        if profile in self.external_profiles:
            return self.external_profiles[profile]
        raise FlowError("PROFILE_MISSING", "Workflow has not registered this profile", profile=profile)

    def register_profile(self, name, project):
        if name == "core":
            raise FlowError("PROFILE_COLLISION", "Cannot replace a built-in profile")
        source = Path(project).resolve()
        for file in ("pyproject.toml", "uv.lock", ".python-version"):
            if not (source / file).is_file():
                raise FlowError("PROFILE_INVALID", "Custom profile requires a locked uv project", missing=file)
        version = (source / ".python-version").read_text().strip()
        import tomllib
        project_data = tomllib.loads((source / "pyproject.toml").read_text())
        uv_config = project_data.get("tool", {}).get("uv", {})
        if uv_config.get("package") is not False or "workspace" in uv_config:
            raise FlowError("PROFILE_INVALID", "Custom profile must be a standalone dependency project with tool.uv.package=false")
        import re
        if not re.fullmatch(r"3\.(?:11|12|13)(?:\.\d+)?", version):
            raise FlowError("PROFILE_INVALID", "Custom profile must pin Python 3.11, 3.12 or 3.13")
        self.external_profiles[name] = source

    def profile_key(self, profile):
        source = self.profile_source(profile)
        return digest({"lock": sha256(source / "uv.lock"),
                       "project": sha256(source / "pyproject.toml"),
                       "os": platform.system(), "arch": platform.machine(),
                       "python": (source / ".python-version").read_text().strip()})[:24]

    def environment(self, profile):
        root = self.home / "environments" / self.profile_key(profile)
        python = root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        return root, python

    def profile_ready(self, profile):
        root, python = self.environment(profile)
        if not python.is_file():
            return False
        try:
            return read_json(root / "location.json") == {"path": str(root)}
        except (OSError, ValueError):
            return False

    def prepare_profile(self, profile, offline=False):
        if profile == "core":
            return Path(sys.executable)
        source = self.profile_source(profile)
        root, python = self.environment(profile)
        with self.lock("env:" + self.profile_key(profile), timeout=600):
            root.mkdir(parents=True, exist_ok=True)
            location = root / "location.json"
            location_record = {"path": str(root)}
            if (root / ".venv").exists() and (not location.exists() or read_json(location) != location_record):
                shutil.rmtree(root / ".venv")
            for name in ("pyproject.toml", "uv.lock", ".python-version"):
                shutil.copyfile(source / name, root / name)
            uv = shutil.which("uv")
            if not uv:
                raise FlowError("UV_MISSING", "Install uv with the included launcher, then retry")
            env = os.environ.copy()
            python_install_dir = self.home / "python"
            local_app_data = env.get("LOCALAPPDATA")
            if os.name == "nt" and local_app_data and (self.home / "launcher" / "use-local-python").is_file():
                python_install_dir = Path(local_app_data) / "RoutineKeel" / "python"
            env.update({"UV_CACHE_DIR": str(self.home / "packages"), "UV_PYTHON_INSTALL_DIR": str(python_install_dir),
                        "UV_PROJECT_ENVIRONMENT": str(root / ".venv"), "UV_NO_PROGRESS": "1"})
            version = (source / ".python-version").read_text().strip()
            required = tuple(int(part) for part in version.split("."))
            matches = sys.implementation.name == "cpython" and sys.version_info[:len(required)] == required
            python_target = sys.executable if matches else version
            argv = [uv, "sync", "--locked", "--no-dev", "--no-editable", "--python", python_target, "--no-build"]
            if offline:
                argv += ["--offline"]
            from .presentation import ACTIVE
            reporter = ACTIVE.get()
            from .core.run_context import current
            context = current(self)
            run_process(argv, cwd=root, env=env, timeout=1800, log=self.logs / "install" / (self.profile_key(profile) + ".log"),
                        progress=reporter.progress if reporter else None,
                        cancel_event=context.cancel_requested if context else None)
            if not python.is_file():
                raise FlowError("ENV_INVALID", "Profile Python was not created")
            atomic_json(location, location_record)
        return python

    def worker(self, profile, request, *, timeout=60, log=None, context=None):
        from .core.run_context import current

        context = context or current(self)
        if context is not None and context.runtime is not self:
            raise FlowError('RUN_CONTEXT_MISMATCH', 'Worker context belongs to another Runtime')
        if request.get("required_device") is not None:
            from .efficiency.device import record_device_block, require_selected_device

            try:
                require_selected_device(request)
            except FlowError as error:
                record_device_block(self, request, context, error.details)
                raise
        if context is None and log is None:
            warnings.warn('Worker has no RunContext; pass context explicitly across threads', RuntimeWarning, stacklevel=2)
        environment, python = self.environment(profile)
        if not python.is_file():
            raise FlowError("ENV_MISSING", "Run prepare first", profile=profile)
        work = self.home / "requests"
        work.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(suffix=".json", dir=work)
        os.close(fd)
        path = Path(name)
        response = path.with_suffix(".response.json")
        try:
            from .observability.trace import current_span
            active_span = current_span()
            metadata = ({'run_id': context.run_id, 'attempt_id': context.attempt_id,
                         'span_id': active_span.span_id if active_span else context.span_id,
                         'parent_span_id': active_span.parent_span_id if active_span else None}
                        if context is not None else {})
            from .efficiency import collection_enabled

            process_observation = {} if context and context.event_sink and collection_enabled() else None
            profile_fingerprint = digest(["runtime_profile", environment.name])
            if process_observation is not None:
                metadata["collect_performance"] = True
            atomic_json(path, {**request, **metadata, "response_path": str(response)})
            from .execution.process import worker_environment
            env = worker_environment()
            worker_log = log or ((context.logdir if context else self.logs / 'workers') / (path.stem + '.log'))
            from .presentation import ACTIVE
            reporter = context.reporter if context else ACTIVE.get()
            from .execution.deadline import remaining_time

            remaining = remaining_time()
            if remaining is not None:
                from .efficiency.operation_metrics import record_operation

                bounded_timeout = min(timeout, max(0, remaining))
                record_operation(self, "deadline", {"remaining_ms": remaining * 1000,
                                                       "operation_limit_ms": bounded_timeout * 1000,
                                                       "operation_started": bounded_timeout > 0})
                if bounded_timeout <= 0:
                    raise FlowError("TIME_LIMIT", "迭代期限已到，停止啟動 Worker。")
                timeout = bounded_timeout
            worker_started = time.monotonic_ns()
            try:
                run_process([python, self.workers[profile], path], timeout=timeout, env=env, log=worker_log,
                            progress=reporter.progress if reporter else None,
                            cancel_event=context.cancel_requested if context else None,
                            process_observation=process_observation)
            except FlowError as error:
                if process_observation is not None:
                    from .efficiency.worker_metrics import record_performance

                    record_performance(self, context, request, profile_fingerprint, process_observation,
                                       failure_code=error.code)
                raise
            result = read_json(response)
            if isinstance(result, dict) and isinstance(result.get("execution_profiling"), dict):
                from .efficiency.resource_signals import collect_backend_profiling

                result["execution_profiling"] = collect_backend_profiling(result, request, profile_fingerprint, env)
            if process_observation is not None:
                from .efficiency.worker_metrics import record_performance

                record_performance(self, context, request, profile_fingerprint, process_observation, result=result)
            if isinstance(result, dict) and isinstance(result.get("execution_device"), dict):
                from .efficiency.device import record_device

                record_device(self, request, result["execution_device"], context,
                              elapsed_ms=(time.monotonic_ns() - worker_started) // 1_000_000)
            if request.get("required_device") is not None:
                from .efficiency.device import require_observed_device

                try:
                    require_observed_device(request, result.get("execution_device") if isinstance(result, dict) else None)
                except FlowError as error:
                    record_device_block(self, request, context, error.details)
                    raise
            return result
        finally:
            path.unlink(missing_ok=True)
            response.unlink(missing_ok=True)
