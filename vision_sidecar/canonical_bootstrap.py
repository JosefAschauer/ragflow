"""Deny side effects before importing the unchanged fork; no parser substitutes."""
import functools
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import resource
import signal
import socket
import sys
import tempfile
import threading
from types import SimpleNamespace
from typing import Any

from canonical import (BoundaryError, Closed, LOCAL_LAYOUT_PARSERS, MAX_SOURCE, SideEffectDenied, deny, failure_code,
                       fields, record_failure)
from canonical_index import IMAGE_KEY_FILE

# The pinned image's venv uses this interpreter. This is image-owned stdlib,
# not a mounted home directory; neither its parent nor other versions are allowed.
RUNTIME_STDLIB = Path("/root/.local/share/uv/python/cpython-3.13.11-linux-x86_64-gnu/lib/python3.13")
RUNTIME_ARCHIVE = RUNTIME_STDLIB.parent / "python313.zip"
_PROCESS_EVENTS = {"subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.forkpty", "os.exec"}
# Process creation is allowed and recorded (operator decision 2026-10-03): the
# fork's own tools (Tesseract under Docling, native capability probes) run
# unchanged. This hook governs only the Python process: children are bound by
# the container alone (network none, read-only root/sources/resources, no
# capabilities, PID limit). The inventory lists programs the Python process
# starts directly, as named in their arguments; their own children are not seen.
TESSERACT = "/usr/bin/tesseract"
MAX_RECORDED_PROGRAMS = 256
MAX_PROGRAM_BYTES = 4096
EXECUTED: dict[str, int] = {}
_EXECUTED_LOCK = threading.Lock()


def _program(event, args):
    if event == "os.system":
        return "/bin/sh"
    if event in {"os.fork", "os.forkpty"}:
        return event
    value = args[0] if args else None
    if not value and event == "subprocess.Popen" and len(args) > 1 and isinstance(args[1], (list, tuple)) and args[1]:
        value = args[1][0]
    if not isinstance(value, (str, bytes, os.PathLike)):
        return "unknown"
    return os.fsdecode(value)


def record_process(event, args):
    program = _program(event, args)
    if not program or len(program.encode("utf-8", "surrogateescape")) > MAX_PROGRAM_BYTES or "\x00" in program:
        raise SideEffectDenied("process_inventory")
    with _EXECUTED_LOCK:
        if program not in EXECUTED and len(EXECUTED) >= MAX_RECORDED_PROGRAMS:
            raise SideEffectDenied("process_inventory")
        EXECUTED[program] = EXECUTED.get(program, 0) + 1


def executed():
    with _EXECUTED_LOCK:
        snapshot = sorted(EXECUTED.items())
    return [dict(program=program, count=count) for program, count in snapshot]


# Index mode admits exactly the trusted gateway and model endpoints: name
# resolution only for those host:port pairs, connections only to the IPs they
# resolved to. Canonical mode admits none.
_RESOLVE_ALLOW: set[tuple[str, int]] = set()
_CONNECT_ALLOW: set[tuple[str, int]] = set()
# Files only query mode may read: the rerank model's own key (vision_sidecar/QUERY.md). isolate() sets
# _MODE_READS once, before the hook is installed.
QUERY_READS = frozenset({Path("/run/secrets/rerank-model-api-key")})
# Answer mode reads the SELECT-only database user's password (w0_design_v3.md §2.2) and, when the api mounts
# them, the operator symbol maps (d13_bootstrap_design.md); no model key file.
ANSWER_DB_PASSWORD = Path("/run/secrets/answer-db-password")
ANSWER_READS = frozenset({ANSWER_DB_PASSWORD})
# Canonical (parse) mode reads the image model's own key, in cloud mode only (figure description, P-PARSERS T1).
CANONICAL_READS = frozenset({Path(IMAGE_KEY_FILE)})
# Production's own path for the operator maps (RAGFLOW_SYMBOL_MAP_PATHS, rag/utils/symbol_lexicon.py:1069).
SYMBOL_MAPS = Path("/config/symbol_maps")
SYMBOL_MAP_ENV = "RAGFLOW_SYMBOL_MAP_PATHS"
_MODE_READS: frozenset[Path] = frozenset()
_MODE: str | None = None


def _port(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _host(value):
    """A host as the allowlists spell it: str. Resolvers such as anyio pass bytes;
    ASCII-decodable (strict) bytes are the same name, anything else stays unmatchable."""
    if isinstance(value, bytes):
        try:
            return value.decode("ascii")
        except UnicodeDecodeError:
            return None
    return value if isinstance(value, str) else None


def allow_endpoint(host, port):
    """Admit one trusted host:port; returns the IPs it resolved to."""
    port = int(port)
    _RESOLVE_ALLOW.add((host, port))
    addresses = {str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    if not addresses:
        raise BoundaryError("endpoint_unresolved")
    _CONNECT_ALLOW.update((address, port) for address in addresses)
    return sorted(addresses)


def allow_database(host, port):
    """Admit the lab database's host:port (answer mode only, w0_design_v3.md §2.2); returns its IPs."""
    if _MODE != ANSWER_MODE:
        raise BoundaryError("database_endpoint")
    return allow_endpoint(host, port)


def _mount_point(field):
    """A mountinfo mount-point field with its octal escapes (\\040 for a space, ...) decoded."""
    return re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), field)


def _symbol_map_reads(mountinfo_text, root):
    """The operator symbol maps answer mode admits: (env, reads).

    `root` not a mount point: ({}, frozenset()). A mount point: it must be read-only, else
    BoundaryError("readonly_mounts_required"); env names it in RAGFLOW_SYMBOL_MAP_PATHS, and reads are the
    resolved `*.json` entries, the loader's own enumeration of a directory (symbol_lexicon.py:1075-1076). Each
    entry must be a regular file, not a symlink, resolving inside `root` (BoundaryError("symbol_map_entry")).
    Computed once, before the hook: a file added later is not admitted."""
    root = Path(root)
    options = None
    for line in mountinfo_text.splitlines():
        parts = line.split()
        if len(parts) > 5 and Path(_mount_point(parts[4])) == root:
            options = parts[5].split(",")
    if options is None:
        return {}, frozenset()
    if "ro" not in options:
        raise BoundaryError("readonly_mounts_required")
    reads = set()
    for entry in sorted(root.glob("*.json")):
        # A direct child of the mount point that is not a symlink resolves inside it.
        if entry.is_symlink() or not entry.is_file():
            raise BoundaryError("symbol_map_entry")
        reads.add(entry.resolve())
    return {SYMBOL_MAP_ENV: str(root)}, frozenset(reads)


def _connected_peer(sock):
    """(host, port) of a connected IP socket's current peer, or None. The C method is called unbound, so a subclass
    override is never consulted; an unconnected, closed or reset socket (OSError), a non-socket (TypeError) and a
    non-IP peer (AF_UNIX: a str) give None."""
    try:
        peer = socket.socket.getpeername(sock)
    except (OSError, TypeError):
        return None
    if not isinstance(peer, tuple) or len(peer) < 2:
        return None
    return _host(peer[0]), _port(peer[1])


def audit(event, args):
    if event in _PROCESS_EVENTS:
        record_process(event, args)
        return
    if event == "socket.getaddrinfo" and args and (_host(args[0]), _port(args[1])) in _RESOLVE_ALLOW:
        return
    if event in {"socket.connect", "socket.connect_ex"} and len(args) > 1 and isinstance(args[1], tuple) and \
            (_host(args[1][0]), _port(args[1][1])) in _CONNECT_ALLOW:
        return
    # gethostbyname and gethostbyname_ex both emit "socket.gethostbyname" with (name,); a name
    # is admitted when any trusted endpoint uses it (no port is carried, and a connection still
    # needs its resolved IP in _CONNECT_ALLOW). Reverse lookups (gethostbyaddr, getnameinfo) ask a
    # resolver about an arbitrary address and nothing the fork runs needs them: always denied.
    if event == "socket.gethostbyname" and args and _host(args[0]) in {host for host, _ in _RESOLVE_ALLOW}:
        return
    # sendto/sendmsg carry (socket, address); the address must be a connect-admitted (IP, port) like connect.
    # sendmsg on a connected socket emits the event with address None (asyncio's selector transport writes queued
    # buffers this way, e.g. an HTTPS request body): admitted when the socket's current peer is connect-admitted.
    # send() on that socket raises no audit event at all, so this admits nothing it could not already send.
    if event in {"socket.sendto", "socket.sendmsg"} and len(args) > 1 and isinstance(args[1], tuple) and \
            len(args[1]) >= 2 and (_host(args[1][0]), _port(args[1][1])) in _CONNECT_ALLOW:
        return
    if event == "socket.sendmsg" and len(args) > 1 and args[1] is None and _connected_peer(args[0]) in _CONNECT_ALLOW:
        return
    if event in {"socket.connect", "socket.connect_ex", "socket.bind", "socket.getaddrinfo", "socket.sendto",
                 "socket.sendmsg", "socket.gethostbyname", "socket.gethostbyaddr", "socket.getnameinfo"}:
        raise SideEffectDenied("side_effect_denied")
    if event == "open" and isinstance(args[0], (str, bytes)):
        path = Path(os.fsdecode(args[0])).resolve()
        mode, flags = args[1:3]
        writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
            isinstance(flags, int) and bool(flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)))
        if writing and not path.is_relative_to("/tmp") and path != Path("/dev/null"):
            raise SideEffectDenied("file_write_denied")
        allowed = ("/sidecar", "/lab-python", "/lab-assets", "/lab-hf", "/tmp", "/usr", "/lib", "/lib64", "/proc", "/sys", "/dev")
        if not any(path.is_relative_to(root) for root in (*allowed, RUNTIME_STDLIB)) and path not in {
                RUNTIME_ARCHIVE, Path("/etc/ld.so.cache"), Path("/etc/localtime"), Path("/etc/os-release"),
                Path("/etc/mime.types"), Path("/run/secrets/model-api-key"),
                Path("/run/secrets/chat-model-api-key")} and path not in _MODE_READS:
            raise SideEffectDenied("file_read_denied")
        if path.is_relative_to("/lab-assets/conf") and path.name != "llm_factories.json":
            raise SideEffectDenied("config_read_denied")


# Wall-clock budget per mode, in seconds: the fork's own bounds. Canonical mode
# is ChunkService.build_chunks (@timeout(60 * 80), chunk_service.py:137); index
# mode is the rest of the fork's task (@timeout(60 * 60 * 3), task_handler.py:211).
# Plan mode imports the fork and counts pages or rows; it parses nothing. CPU
# time is never tighter than the wall clock on every core: the fork's parsers
# and OCR run multithreaded, and no fork bound limits CPU separately.
# Enrich mode runs the fork's whole-document enrichment (a vision-ON document reads all its lates; the
# fork's own lock lease is 1800 s, renewable): the index budget.
# Visual-graph mode builds one dataset's graph (the fork's TCM build ran 59,471 s), including the wait for the
# tenant CollectionLock inside its lease acquire (design V4, V8): 24 h; Go's VisualGraphBudget is 24 h + 1 min.
# Abstain mode (canonical_abstain.py, ABSTAIN.md) runs the fork's abstain export for one document or its A/B over a
# dataset's labelled records, without a call cap (Decision 11): enrich mode's budget; Go's AbstainBudget is 3 h + 1 min.
BUDGETS = {"canonical": 60 * 80, "index": 60 * 60 * 3, "plan": 150, "enrich": 60 * 60 * 3,
           "visual_graph": 24 * 60 * 60, "abstain": 60 * 60 * 3}
# RLIMIT_FSIZE of every child: 512 MiB, one Docling source copy at MAX_SOURCE
# (the /tmp tmpfs is 1 GiB, shared). A Docling run that writes a larger file
# ends with SIGXFSZ.
MAX_FILE = 512 * 1024 * 1024
# Query mode is a long-lived worker serving one request at a time: no
# process-lifetime alarm and no cumulative CPU limit. Its parent bounds the
# start-up (until the ready frame) and every request with its own deadline, and
# kills and replaces the worker on overrun (vision_sidecar/QUERY.md).
QUERY_MODE = "query"
# Validate mode (vision_sidecar/VALIDATE.md) is long-lived the same way; it reads
# nothing beyond the shared allow list and admits no endpoint.
VALIDATE_MODE = "validate"
# Admit mode (vision_sidecar/ADMIT.md) is long-lived the same way: plan mode's
# fork modules and predicates, no source, no endpoint, no extra read.
ADMIT_MODE = "admit"
# Answer mode (w0_design_v3.md §2.1, canonical_answer.py) is long-lived the same way: it reads ANSWER_READS and
# the mounted operator symbol maps, and connects to the lab database (allow_database) besides its endpoints.
ANSWER_MODE = "answer"
# Probe mode (vision_sidecar/PROBE.md, canonical_probe.py) is query mode for the fork's coverage and evaluation jobs:
# query mode's reads plus the mounted operator symbol maps (as answer mode admits them), the same endpoints.
PROBE_MODE = "probe"
LONG_LIVED_MODES = (QUERY_MODE, VALIDATE_MODE, ADMIT_MODE, ANSWER_MODE, PROBE_MODE)
# The modes that read the mounted operator symbol maps.
SYMBOL_MAP_MODES = (ANSWER_MODE, PROBE_MODE)
# The parse and index modes see the GPU when the container has one (the ingestor's CDI device), as production's
# DEVICE=cuda executor does: Docling's layout model and the vision sparse encoder then run on CUDA. Every other mode
# and a container without the device keep CUDA hidden.
GPU_MODES = ("canonical", "index")
GPU_DEVICE = Path("/dev/nvidiactl")


INPUT_DEADLINE = 60

# The fork's Docling working-copy directory (DOCLING_OUTPUT_DIR; its default, the cwd, is read-only here). A
# canonical call gets its own: Go passes /tmp/docling/<range task id> in CANONICAL_WORKDIR_ENV, because the request
# is read after isolate(), and removes it once the child is reaped (a killed child cleans up nothing). Two calls then
# never share the working copy of one source name. Every other mode, and a call without it, uses DOCLING_DIR.
DOCLING_DIR = "/tmp/docling"
CANONICAL_WORKDIR_ENV = "FORK_CANONICAL_WORKDIR"
_CANONICAL_WORKDIR = re.compile(r"/tmp/docling/[0-9a-f]{32}")


def canonical_workdir(environ, mode):
    """The call's Docling directory: Go's per-call directory in canonical mode (exactly /tmp/docling/ and the
    32-hex range task id, else BoundaryError("canonical_workdir")), DOCLING_DIR otherwise."""
    value = environ.get(CANONICAL_WORKDIR_ENV)
    if mode != "canonical" or value is None:
        return DOCLING_DIR
    if not _CANONICAL_WORKDIR.fullmatch(value):
        raise BoundaryError("canonical_workdir")
    return value


def arm_input_deadline():
    """Bound reading the request before isolate() sets the mode's budget."""
    def deadline(*args):
        raise SideEffectDenied("deadline")
    signal.signal(signal.SIGALRM, deadline)
    signal.alarm(INPUT_DEADLINE)


def isolate(mode="canonical"):
    global _MODE_READS, _MODE
    if mode not in BUDGETS and mode not in LONG_LIVED_MODES:
        raise BoundaryError("isolation_mode")
    if sys.version_info[:3] != (3, 13, 11) or Path(sys.prefix).resolve() != Path("/lab-python"):
        raise BoundaryError("isolated_python_required")
    if Path(__file__).resolve().parent != Path("/sidecar"):
        raise BoundaryError("isolated_source_required")
    mountinfo = Path("/proc/self/mountinfo").read_text()
    mounts = {}
    for line in mountinfo.splitlines():
        fields = line.split()
        mounts[fields[4]] = fields[5].split(",")
    if any("ro" not in mounts.get(path, []) for path in ("/sidecar", "/lab-python", "/lab-assets", "/lab-hf")):
        raise BoundaryError("readonly_mounts_required")
    symbol_env, symbol_reads = _symbol_map_reads(mountinfo, SYMBOL_MAPS) if mode in SYMBOL_MAP_MODES else ({}, frozenset())
    # Resource limits apply from here on (imports and computation); input was
    # read under arm_input_deadline. Parent enforces container memory/PIDs and
    # cancellation; no success survives a deadline. There is no address-space
    # limit: the container cgroup bounds memory, and RLIMIT_AS truncates native
    # code that reserves virtual memory (Docling's preprocess then fails with
    # bad_alloc and returns a partial page set). The cgroup is shared with the Go
    # ingestor and the other jobs' sidecars, so this process is the first OOM victim.
    Path("/proc/self/oom_score_adj").write_text("1000")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if mode in LONG_LIVED_MODES:
        # Cancels the input deadline the start frame was read under; nothing replaces it.
        signal.alarm(0)
    else:
        wall = BUDGETS[mode]
        cpu = wall * (os.cpu_count() or 1)
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
    # Docling writes the source (up to MAX_SOURCE) and page renders to /tmp, a
    # tmpfs shared by every child; one file is bounded by MAX_FILE, and a write
    # beyond it ends the process with SIGXFSZ.
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_FILE, MAX_FILE))
    if mode not in LONG_LIVED_MODES:
        def deadline(*args):
            raise SideEffectDenied("deadline")
        signal.signal(signal.SIGALRM, deadline)
        signal.alarm(wall)
    gpu = mode in GPU_MODES and GPU_DEVICE.exists()
    docling_dir = canonical_workdir(os.environ, mode)
    os.environ.clear()
    os.environ.update(PATH="/lab-python/bin:/usr/bin:/bin", HOME="/tmp", TMPDIR="/tmp",
                      PYTHONDONTWRITEBYTECODE="1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      HF_HOME="/lab-hf", HF_HUB_DISABLE_TELEMETRY="1",
                      DOCLING_OUTPUT_DIR=docling_dir, TESSERACT_CMD=TESSERACT,
                      CUDA_VISIBLE_DEVICES="0" if gpu else "", DEVICE="cuda" if gpu else "cpu",
                      NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data",
                      LITELLM_LOCAL_MODEL_COST_MAP="True", DB_TYPE="mysql",
                      OMP_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", MKL_NUM_THREADS="2",
                      TOKENIZERS_PARALLELISM="false")
    # Answer and probe mode only, with the maps mounted: set by subscript, so the fixed keywords above stay the
    # isolation environment (harness/q1e_driver.py ISOLATION_ENV).
    for name, value in symbol_env.items():
        os.environ[name] = value
    sys.dont_write_bytecode = True
    # This compute process has no network capability. urllib3 otherwise binds
    # an IPv6 socket during import to test a compile-time capability flag.
    socket.has_ipv6 = False
    if docling_dir != DOCLING_DIR:
        # Go's per-call directory holds the inert config too, so its removal takes both. A directory left by an
        # ingestor restart during a call is reused.
        Path(docling_dir).mkdir(parents=True, exist_ok=True)
        write_inert_config(docling_dir)
    else:
        write_inert_config()
    if mode == QUERY_MODE:
        _MODE_READS = QUERY_READS
    elif mode == ANSWER_MODE:
        _MODE_READS = ANSWER_READS | symbol_reads
    elif mode == PROBE_MODE:
        _MODE_READS = QUERY_READS | symbol_reads
    elif mode == "canonical":
        _MODE_READS = CANONICAL_READS
    else:
        _MODE_READS = frozenset()
    _MODE = mode
    sys.addaudithook(audit)
    # multiprocessing's spawn (the fork's isolated PDF renderer) creates its
    # child through _posixsubprocess.fork_exec, which raises no audit event;
    # record it here so the process inventory stays complete.
    import multiprocessing.util as mp_util
    spawn = mp_util.spawnv_passfds

    def recorded_spawn(path, args, passfds):
        record_process("multiprocessing.spawn", (path,))
        return spawn(path, args, passfds)
    mp_util.spawnv_passfds = recorded_spawn


def write_inert_config(parent="/tmp"):
    """Inert local configuration permits ORM class definition, never connection."""
    config_dir = Path(tempfile.mkdtemp(prefix="canonical-", dir=parent))
    config = config_dir / "service_conf.yaml"
    config.write_text("mysql:\n  name: canonical_isolated\n  host: 127.0.0.1\n  port: 1\n  user: denied\n  password: ''\nredis: {}\n", encoding="utf-8")
    os.environ["RAGFLOW_CONFIG"] = str(config)


def _import_executor():
    # Import real dependencies only: never task dispatch, parser computation,
    # boundary wiring or result serialization.
    return importlib.import_module("rag.svr.task_executor")


class TenantRow:
    """The tenant's model columns as the canonical task carries them. Any other
    column is outside the boundary: reading it denies."""
    FIELDS = ("llm_id", "tenant_llm_id", "embd_id", "tenant_embd_id", "img2txt_id", "tenant_img2txt_id", "asr_id")

    def __init__(self, task):
        for name in self.FIELDS:
            object.__setattr__(self, name, task.get(name))

    def __getattr__(self, name):
        raise SideEffectDenied("tenant_field")


class TenantLookup(Closed):
    """TenantService for canonical mode: get_by_id answers the request's tenant;
    every other attribute denies (SideEffectDenied, which fork handlers cannot
    swallow)."""

    def __init__(self, lookup):
        object.__setattr__(self, "get_by_id", lookup)


def image_construction(llm_bundle):
    """figure_parser.LLMBundle for a resolved image slot: the fork's own bundle, whose construction failure (the
    provider has no CV class, `assert self.mdl` in LLM4Tenant) ends the parse as image_model_construction.

    T1 design D4, decided by the operator 2026-12-02: fail by name. The fork skips figure descriptions silently here
    (its `except Exception` at figure_parser.py:134-135); the lab fails the document, because Go resolved a row that
    claims the image capability. This wrapper is the one place that decides it (installed by
    install_figure_adapters)."""
    @functools.wraps(llm_bundle)
    def build(*args, **kwargs):
        try:
            return llm_bundle(*args, **kwargs)
        except Exception as error:
            raise SideEffectDenied("image_model_construction") from error
    return build


def figure_job(describe, carrier):
    """figure_parser.picture_vision_llm_chunk for a resolved image slot (T1 design 7.2): the fork's function, called
    with the arguments it was given. A BaseException that is not an Exception out of it (layer 2: the
    SideEffectDenied("parser_failure") the lab's progress raised from callback(-1, ...), its message already
    recorded; layer 4: any other denial inside the job) would end the @timeout thread with nothing queued and leave
    the fork's wait loop spinning. It is recorded with its boundary code and leaves as the fork's own
    TaskCanceledException (`carrier`), which the @timeout target queues, the wait loop's `except Exception`
    answers by cancelling the queued jobs, and the fork's handlers pass on unchanged; compute then ends the parse
    with the recorded code. Everything else is the fork's."""
    @functools.wraps(describe)
    def job(*args, **kwargs):
        try:
            return describe(*args, **kwargs)
        except BaseException as error:
            if isinstance(error, Exception):
                raise
            code = failure_code(error)
            record_failure(code)
            raise carrier("figure job failed: " + code) from error
    return job


def install_model_construction_once(request):
    """Model construction without its ORM and Langfuse side effects (install_model_construction), installed once per
    parse process when either model slot carries a config: the installer unwraps the class attribute it reads, so a
    second call would raise (P-PARSERS T2 section 5.1)."""
    if request["image_model_config"] is None and request["chat_model_config"] is None:
        return
    from api.db.services.tenant_llm_service import TenantLangfuseService, TenantLLMService
    from canonical_index import install_model_construction
    install_model_construction(TenantLLMService, TenantLangfuseService)


def chat_construction(llm_bundle):
    """chunk_post_processor.LLMBundle for the extras' chat slot: the fork's own bundle, whose construction failure (the
    provider has no chat class, `assert self.mdl`) ends the parse as chat_model_construction. The fork fails the task
    there too (no handler around the construction, chunk_post_processor.py:103, :145, :225); the lab names it."""
    @functools.wraps(llm_bundle)
    def build(*args, **kwargs):
        try:
            return llm_bundle(*args, **kwargs)
        except Exception as error:
            raise SideEffectDenied("chat_model_construction") from error
    return build


def no_llm_cache(*args, **kwargs):
    """chunk_post_processor's get_llm_cache and set_llm_cache in parse mode: no cache (P-PARSERS T2 D6, deviation X1),
    as the fork's own functions answer while Redis is down: a miss, and a write that does nothing."""
    return None


class ErrorWatch:
    """The chat model as one extras call sees it: every attribute is the model's; async_chat notes whether the answer
    is the chat client's error text (`**ERROR**`, rag/llm/chat_model.py), the text the fork's own functions test for."""
    def __init__(self, model):
        self._model = model
        self.failed = False

    def __getattr__(self, name):
        return getattr(self._model, name)

    async def async_chat(self, *args, **kwargs):
        answer = await self._model.async_chat(*args, **kwargs)
        text = answer[0] if isinstance(answer, tuple) else answer
        if isinstance(text, str) and "**ERROR**" in text:
            self.failed = True
        return answer


def counted_extra(call, extra):
    """chunk_post_processor's keyword_extraction, question_proposal or gen_metadata: the fork's own function on a
    watching view of its chat model, its answer unchanged; a chunk whose call failed is counted (U12)."""
    import canonical

    @functools.wraps(call)
    async def counted(chat_mdl, *args, **kwargs):
        model = ErrorWatch(chat_mdl)
        answer = await call(model, *args, **kwargs)
        if model.failed:
            canonical.count_extras_failure(extra)
        return answer
    return counted


def install_extras_adapters(request, metadata):
    """The LLM extras' side effects at chunk_post_processor's own import-time bindings (P-PARSERS T2 section 5.1). The
    metadata writers there write to the capture's extras view (extracted, built_in), always. With a chat slot, the model lookup answers exactly the
    slot (chat_model_lookup), construction fails by name, and the LLM cache is off. Without one nothing else is
    replaced: the guard (extras_inputs) has refused every task that would call them."""
    from canonical import MetadataView
    from rag.svr.task_executor_refactor import chunk_post_processor
    chunk_post_processor.DocMetadataService = MetadataView(metadata, "built_in", extracted=True)
    if request["chat_model_config"] is None:
        return
    from canonical_index import chat_model_lookup
    chunk_post_processor.resolve_model_config = chat_model_lookup(request)
    chunk_post_processor.LLMBundle = chat_construction(chunk_post_processor.LLMBundle)
    chunk_post_processor.get_llm_cache = no_llm_cache
    chunk_post_processor.set_llm_cache = no_llm_cache
    import canonical
    canonical.EXTRAS_FAILURES = dict.fromkeys(canonical.EXTRAS, 0)
    for extra, name in (("keywords", "keyword_extraction"), ("questions", "question_proposal"), ("metadata", "gen_metadata")):
        setattr(chunk_post_processor, name, counted_extra(getattr(chunk_post_processor, name), extra))


def install_figure_adapters(request):
    """The image slot of a parse request at the fork's figure-description boundary (figure_parser.py:123-166), by
    name: the tenant default's resolve_model_config step answers from the slot, and for a resolved model its
    construction runs without its ORM and Langfuse side effects (install_model_construction_once) and fails by name
    (image_construction), and a failure inside a figure job cannot hang the parse (figure_job). The CV class is the
    fork's own, chosen by llm_factory. Without a config and without the unresolvable flag nothing is replaced."""
    config, unresolvable = request["image_model_config"], request["image_model_unresolvable"]
    if config is None and not unresolvable:
        return
    from api.db.joint_services import tenant_model_service
    from canonical_index import image_model_lookup
    tenant_model_service.resolve_model_config = image_model_lookup(request, tenant_model_service.resolve_model_config)
    if config is None:
        return
    from common.exceptions import TaskCanceledException
    from deepdoc.parser import figure_parser
    figure_parser.LLMBundle = image_construction(figure_parser.LLMBundle)
    figure_parser.picture_vision_llm_chunk = figure_job(figure_parser.picture_vision_llm_chunk, TaskCanceledException)


def docling_fallback(*args, **kwargs):
    """The fork's OCR fallback for a PDF Docling rejects as invalid (naive.by_docling's loop over by_mineru and
    by_paddleocr) needs OCR provider discovery and a MinerU route the lab does not have yet: the document fails by
    this name (register RC-383; the fix is the follow-on unit T-OCR)."""
    raise SideEffectDenied("docling_fallback")


def refuse_docling_fallback(naive):
    """Replace the two fallback parsers the loop reads from rag.app.naive's globals at call time. The module's
    PARSERS table keeps the originals (it serves the MinerU and PaddleOCR layouts, which read_request refuses)."""
    naive.by_mineru = docling_fallback
    naive.by_paddleocr = docling_fallback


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
        if model_id not in LOCAL_LAYOUT_PARSERS:
            raise SideEffectDenied("unsupported_model_lookup")
        # Local layout parsers are labels, never rows in this empty local model scope.
        # Preserve the real resolver's LookupError and real parser dispatch.
        return False, None
    setattr(TenantModelService, "get_by_id", staticmethod(builtin_lookup))
    # get_tenant_default_model_by_type reads the tenant row (DeepDOC figure
    # description, figure_parser.py:131). The task carries the tenant's model
    # columns; answering from them lets the fork's own "No default ... model is
    # set." path run. A default goes on to resolve_model_config, which the image
    # slot answers (install_figure_adapters): Go's resolved model, or the fork's
    # LookupError for a default Go found unresolvable.
    from api.db.joint_services import tenant_model_service
    tenant_row = TenantRow(request["task"])
    def tenant_lookup(tenant_id):
        if tenant_id != request["scope"]["tenant_id"]:
            raise SideEffectDenied("tenant_scope")
        return True, tenant_row
    tenant_model_service.TenantService = TenantLookup(tenant_lookup)
    install_model_construction_once(request)
    install_figure_adapters(request)
    from rag.app import naive
    refuse_docling_fallback(naive)
    # The fork's Docling parser never checks ConversionResult.status; a PARTIAL
    # conversion would complete the task with pages silently missing. Wrapping
    # the class attribute covers every converter instance the parser builds. The
    # remote Docling server path is already denied: it needs DOCLING_SERVER_URL
    # (environment cleared) and a socket connect, which the audit hook refuses.
    from docling.document_converter import DocumentConverter
    from docling.datamodel.base_models import ConversionStatus
    convert = DocumentConverter.convert
    @functools.wraps(convert)
    def checked_convert(self, *args, **kwargs):
        result = convert(self, *args, **kwargs)
        if result.status != ConversionStatus.SUCCESS:
            raise SideEffectDenied("docling_partial")
        return result
    DocumentConverter.convert = checked_convert
    from rag.svr.task_executor_refactor import (chunk_builder, chunk_post_processor, chunk_service, recording_context,
                                                task_context)
    for module in (chunk_builder, chunk_post_processor, chunk_service, recording_context, task_context):
        if not module.__file__ or not Path(module.__file__).resolve().is_relative_to(VENDOR / "rag/svr/task_executor_refactor"):
            raise BoundaryError("executor_origin")
    # The refactored outline write imports its own service binding: the capture's outline view.
    from canonical import MetadataView
    chunk_builder.DocMetadataService = MetadataView(metadata, "outline")
    install_extras_adapters(request, metadata)
    from canonical import chat_llm_id
    # task_handler.py:995-996 before build_chunks: the task's llm_id becomes the document's effective chat id. The
    # tenant row (TenantRow, above) keeps the request's own task.
    task: Any = dict(request["task"], llm_id=chat_llm_id(request["task"]["parser_config"], request["task"].get("llm_id")))
    from rag.nlp import rag_tokenizer
    async def build(binary):
        # Same construction as TaskManager.run_refactored_task, stopping at the
        # chunk set: no TaskHandler, embedding, insert or progress persistence.
        context = task_context.TaskContext(
            task=task,
            limiters=task_context.TaskLimiters(chat=executor.chat_limiter, minio=executor.minio_limiter,
                                               chunk=executor.chunk_limiter, embed=executor.embed_limiter,
                                               kg=executor.kg_limiter),
            callbacks=task_context.TaskCallbacks(progress=progress, has_canceled=executor.has_canceled),
            recording_context=recording_context.get_recording_context())
        # TaskHandler.handle's first step (task_handler.py:218-220, F-Q-15): the task's language
        # for every tokenisation of the chunking (the title's included, rag/app/naive.py:1182).
        rag_tokenizer.tokenizer.set_language(context.language)
        return await chunk_service.ChunkService(context).build_chunks(binary)
    return build, provenance


# The fork's text sparse triple (settings.QDRANT sparse_model, sparse_vocab_size, text_index_tokenizer): production's
# service_conf.yaml qdrant keys (ragflow_test /ragflow/conf/service_conf.yaml:51-53). Go sends it from
# fork_sidecar.qdrant_text_sparse in the query start frame and in every index request; both modes admit exactly
# these values through read_settings, and set them as settings.QDRANT with DOC_ENGINE_QDRANT true.
QDRANT_TEXT_SPARSE = {"sparse_model": "token", "sparse_vocab_size": 2 ** 32, "text_index_tokenizer": "multilingual"}


def read_settings(settings):
    """The "settings" object of a query start frame or an index request: exactly {"qdrant": QDRANT_TEXT_SPARSE},
    every value of its exact type. Returns a copy of the triple."""
    fields(settings, ("qdrant",))
    qdrant = settings["qdrant"]
    if not isinstance(qdrant, dict) or set(qdrant) != set(QDRANT_TEXT_SPARSE) or any(
            type(qdrant[key]) is not type(value) or qdrant[key] != value for key, value in QDRANT_TEXT_SPARSE.items()):
        raise BoundaryError("qdrant_settings")
    return dict(qdrant)


def load_index_modules():
    """Fork modules for index mode, with the same ORM guards and origin checks
    as the canonical stage. Cancellation belongs to Go (the gateway refuses
    mutations of a cancelled attempt; the parent terminates this process)."""
    import peewee
    peewee.Database.connect = deny
    peewee.Database.execute_sql = deny
    from lab_imports import activate, BASE, VENDOR
    activate(resource_base="/lab-assets")
    manifest_bytes = (BASE / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    os.chdir(VENDOR)
    sys.argv = ["canonical"]
    executor: Any = _import_executor()
    if not executor.__file__ or Path(executor.__file__).resolve() != VENDOR / "rag/svr/task_executor.py":
        raise BoundaryError("executor_origin")
    executor.REDIS_CONN = Closed()
    executor.set_progress = deny
    executor.close_connection = deny
    executor.has_canceled = lambda *args: False
    modules = {"executor": executor,
               "provenance": dict(fork_commit=manifest["source_head"],
                                  manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest())}
    for key, name in (("task_context", "rag.svr.task_executor_refactor.task_context"),
                      ("recording_context", "rag.svr.task_executor_refactor.recording_context"),
                      ("chunk_service", "rag.svr.task_executor_refactor.chunk_service"),
                      ("embedding_service", "rag.svr.task_executor_refactor.embedding_service"),
                      # The TOC step runs the fork's own handler method and post-processor insert.
                      ("task_handler", "rag.svr.task_executor_refactor.task_handler"),
                      ("post_processor", "rag.svr.task_executor_refactor.post_processor"),
                      ("llm_service", "api.db.services.llm_service"),
                      ("qdrant_conn", "rag.utils.qdrant_conn"),
                      ("text_lexical_migration", "rag.utils.text_lexical_migration"),
                      # The tokenizer whose language index mode sets before embedding (set_task_language).
                      ("rag_tokenizer", "rag.nlp.rag_tokenizer")):
        module = importlib.import_module(name)
        if not module.__file__ or not Path(module.__file__).resolve().is_relative_to(VENDOR):
            raise BoundaryError("executor_origin")
        modules[key] = module
    return modules


QUERY_MODULES = (("qdrant_conn", "rag.utils.qdrant_conn"),
                 ("search", "rag.nlp.search"),
                 ("settings", "common.settings"),
                 ("vision_rag", "rag.utils.vision_rag"),
                 ("vision_sparse", "rag.utils.vision_sparse"),
                 # The retrieval core's lazy imports, loaded at start-up so no request pays for them.
                 ("knowledgebase_service", "api.db.services.knowledgebase_service"),
                 ("llm_service", "api.db.services.llm_service"),
                 ("document_service", "api.db.services.document_service"),
                 ("tenant_llm_service", "api.db.services.tenant_llm_service"),
                 ("tenant_model_service", "api.db.joint_services.tenant_model_service"),
                 ("redis_conn", "rag.utils.redis_conn"))


def load_query_modules():
    """Fork modules for query mode: the retrieval core without `api.apps` and without
    `init_settings()`, under the ORM guard and origin checks of the other modes."""
    import peewee
    peewee.Database.connect = deny
    peewee.Database.execute_sql = deny
    from lab_imports import activate, BASE, VENDOR
    activate(resource_base="/lab-assets")
    manifest_bytes = (BASE / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    os.chdir(VENDOR)
    sys.argv = ["canonical"]
    modules: dict[str, Any] = {"provenance": dict(fork_commit=manifest["source_head"],
                                                  manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest())}
    for key, name in QUERY_MODULES:
        module = importlib.import_module(name)
        if not module.__file__ or not Path(module.__file__).resolve().is_relative_to(VENDOR):
            raise BoundaryError("executor_origin")
        modules[key] = module
    return modules


PLAN_MODULES = (("task_service", "api.db.services.task_service"),
                ("settings", "common.settings"),
                ("vision_rag", "rag.utils.vision_rag"),
                ("metadata_utils", "common.metadata_utils"),
                ("table_es_metadata", "rag.utils.table_es_metadata"),
                ("ocr_config", "rag.utils.ocr_config"),
                ("element_grouping", "rag.utils.element_grouping"),
                ("chunk_post_processor", "rag.svr.task_executor_refactor.chunk_post_processor"))
_PLAN_MODULES: dict[str, Any] = {}


def load_plan_modules():
    """Fork modules for plan mode, with the canonical stage's ORM guard and
    origin checks. Loaded once per process; the adapters are installed per plan."""
    if _PLAN_MODULES:
        return _PLAN_MODULES
    import peewee
    peewee.Database.connect = deny
    peewee.Database.execute_sql = deny
    from lab_imports import activate, VENDOR
    activate(resource_base="/lab-assets")
    os.chdir(VENDOR)
    sys.argv = ["canonical"]
    modules = {}
    for key, name in PLAN_MODULES:
        module = importlib.import_module(name)
        if not module.__file__ or not Path(module.__file__).resolve().is_relative_to(VENDOR):
            raise BoundaryError("executor_origin")
        modules[key] = module
    _PLAN_MODULES.update(modules)
    return _PLAN_MODULES
