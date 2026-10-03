"""Deny side effects before importing the unchanged fork; no parser substitutes."""
import hashlib
import importlib
import json
import os
from pathlib import Path
import resource
import signal
import socket
import sys
import tempfile
from types import SimpleNamespace
from typing import Any

from canonical import BoundaryError, Closed, MAX_SOURCE, SideEffectDenied, deny

# The pinned image's venv uses this interpreter. This is image-owned stdlib,
# not a mounted home directory; neither its parent nor other versions are allowed.
RUNTIME_STDLIB = Path("/root/.local/share/uv/python/cpython-3.13.11-linux-x86_64-gnu/lib/python3.13")
RUNTIME_ARCHIVE = RUNTIME_STDLIB.parent / "python313.zip"
_dependency_import = False
_PROCESS_EVENTS = {"subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.forkpty", "os.exec"}


def audit(event, args):
    if event in _PROCESS_EVENTS:
        if _dependency_import:
            # Deny before creation, but let stdlib ancillary capability probes
            # handle an unavailable subprocess during dependency initialization only.
            raise PermissionError(1, "subprocess_capability_denied")
        raise SideEffectDenied("side_effect_denied")
    if event in {"socket.connect", "socket.connect_ex", "socket.bind", "socket.getaddrinfo"}:
        raise SideEffectDenied("side_effect_denied")
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0])).resolve()
        mode, flags = args[1:3]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)))
        if writing and not path.is_relative_to("/tmp") and path != Path("/dev/null"):
            raise SideEffectDenied("file_write_denied")
        allowed = ("/sidecar", "/lab-python", "/lab-assets", "/tmp", "/usr", "/lib", "/lib64", "/proc", "/sys", "/dev")
        if not any(path.is_relative_to(root) for root in (*allowed, RUNTIME_STDLIB)) and path not in {
                RUNTIME_ARCHIVE, Path("/etc/ld.so.cache"), Path("/etc/localtime"), Path("/etc/os-release"),
                Path("/etc/mime.types")}:
            raise SideEffectDenied("file_read_denied")
        if path.is_relative_to("/lab-assets/conf") and path.name != "llm_factories.json":
            raise SideEffectDenied("config_read_denied")


def isolate():
    if sys.version_info[:3] != (3, 13, 11) or Path(sys.prefix).resolve() != Path("/lab-python"):
        raise BoundaryError("isolated_python_required")
    if Path(__file__).resolve().parent != Path("/sidecar"):
        raise BoundaryError("isolated_source_required")
    mounts = {}
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields = line.split()
        mounts[fields[4]] = fields[5].split(",")
    if any("ro" not in mounts.get(path, []) for path in ("/sidecar", "/lab-python", "/lab-assets")):
        raise BoundaryError("readonly_mounts_required")
    # Resource limits also apply during import and input reading. Parent enforces
    # container memory/PIDs and cancellation; no success survives a deadline.
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (150, 150))
    resource.setrlimit(resource.RLIMIT_AS, (16 * 1024**3, 16 * 1024**3))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024**2, 64 * 1024**2))
    def deadline(*args):
        raise SideEffectDenied("deadline")
    signal.signal(signal.SIGALRM, deadline)
    signal.alarm(180)
    os.environ.clear()
    os.environ.update(PATH="/lab-python/bin:/usr/bin:/bin", HOME="/tmp", TMPDIR="/tmp",
                      PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HOME="/tmp/hf", CUDA_VISIBLE_DEVICES="", DEVICE="cpu",
                      NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data",
                      LITELLM_LOCAL_MODEL_COST_MAP="True", DB_TYPE="mysql",
                      OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2",
                      TOKENIZERS_PARALLELISM="false")
    sys.dont_write_bytecode = True
    # This compute process has no network capability. urllib3 otherwise binds
    # an IPv6 socket during import to test a compile-time capability flag.
    socket.has_ipv6 = False
    config_dir = Path(tempfile.mkdtemp(prefix="canonical-", dir="/tmp"))
    config = config_dir / "service_conf.yaml"
    # Inert local configuration permits ORM class definition, never connection.
    config.write_text("mysql:\n  name: canonical_isolated\n  host: 127.0.0.1\n  port: 1\n  user: denied\n  password: ''\nredis: {}\n", encoding="utf-8")
    os.environ["RAGFLOW_CONFIG"] = str(config)
    sys.addaudithook(audit)


def _import_executor():
    # Import real dependencies and initialize local native capabilities, never
    # task dispatch, parser computation, boundary wiring or result serialization.
    # A process-scoped flag cannot leak via an asyncio task's copied context.
    # This isolated job performs one synchronous executor import.
    global _dependency_import
    _dependency_import = True
    try:
        executor = importlib.import_module("rag.svr.task_executor")
        # Public metadata discovery primes libc before strict parser execution.
        # It still inspects newly loaded libraries on subsequent calls.
        importlib.import_module("threadpoolctl").threadpool_info()
        return executor
    finally:
        _dependency_import = False


def build_recording_context():
    from rag.svr.task_executor_refactor.recording_context import NullRecordingContext, recording_context_manager
    return recording_context_manager(NullRecordingContext())


def load_chunk_service(request, capture, metadata, progress):
    """The fork worker's default path (TE_RUN_MODE "0"): refactored ChunkService.

    Returns the bound build coroutine function and verified provenance.
    """
    # Guard the actual ORM before any fork service imports. No DB/model fixture
    # packages are injected into sys.modules; algorithms import directly.
    import peewee
    peewee.Database.connect = deny
    peewee.Database.execute_sql = deny
    from lab_imports import activate, BASE, VENDOR
    activate(resource_base="/lab-assets")
    manifest_bytes = (BASE / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    provenance = dict(fork_commit=manifest["source_head"],
                      manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest())
    os.chdir(VENDOR)
    sys.argv = ["canonical"]
    executor: Any = _import_executor()
    if not executor.__file__ or Path(executor.__file__).resolve() != VENDOR / "rag/svr/task_executor.py":
        raise BoundaryError("executor_origin")
    executor.settings.STORAGE_IMPL = capture
    executor.settings.DOC_MAXIMUM_SIZE = MAX_SOURCE
    executor.settings.docStoreConn = Closed()
    executor.settings.retriever = Closed()
    executor.settings.kg_retriever = Closed()
    executor.REDIS_CONN = Closed()
    for name in ("DocumentService", "TaskService", "KnowledgebaseService", "DocMetadataService", "PipelineOperationLogService"):
        setattr(executor, name, Closed())
    def storage_address(*, doc_id):
        if doc_id != request["scope"]["doc_id"]:
            raise SideEffectDenied("source_scope")
        return "canonical-source", request["source"]["name"]
    executor.File2DocumentService = SimpleNamespace(get_storage_address=storage_address)
    executor.set_progress = deny
    executor.close_connection = deny
    executor.LLMBundle = deny
    # Parent owns cancellation by terminating this single job process. This is
    # not a simulated Redis status read; any other Redis use remains forbidden.
    executor.has_canceled = lambda *args: False
    from api.db.services.tenant_model_service import TenantModelService
    def builtin_lookup(model_id):
        if model_id != "DeepDOC":
            raise SideEffectDenied("unsupported_model_lookup")
        # DeepDOC is a parser label, never a row in this empty local model scope.
        # Preserve the real resolver's LookupError and real parser dispatch.
        return False, None
    setattr(TenantModelService, "get_by_id", staticmethod(builtin_lookup))
    from rag.svr.task_executor_refactor import chunk_builder, chunk_service, recording_context, task_context
    for module in (chunk_builder, chunk_service, recording_context, task_context):
        if not module.__file__ or not Path(module.__file__).resolve().is_relative_to(VENDOR / "rag/svr/task_executor_refactor"):
            raise BoundaryError("executor_origin")
    # The refactored outline write imports its own service binding.
    chunk_builder.DocMetadataService = metadata
    async def build(binary):
        # Same construction as TaskManager.run_refactored_task, stopping at the
        # chunk set: no TaskHandler, embedding, insert or progress persistence.
        context = task_context.TaskContext(
            task=request["task"],
            limiters=task_context.TaskLimiters(chat=executor.chat_limiter, minio=executor.minio_limiter,
                                               chunk=executor.chunk_limiter, embed=executor.embed_limiter,
                                               kg=executor.kg_limiter),
            callbacks=task_context.TaskCallbacks(progress=progress, has_canceled=executor.has_canceled),
            recording_context=recording_context.get_recording_context())
        return await chunk_service.ChunkService(context).build_chunks(binary)
    return build, provenance
