"""Gate Q1 slice Q1-e2b production harness: the vendored `POST /api/v1/retrieval` against production, read-only.

Plan: docs/develop/audits/go_query_seam_20261008/q1e2_plan_v2.md "Production harness (Q1-e2b)" (amended by
q1e2_plan_v2_1.md, q1e2_plan_v2_2.md) on the oracle design q1e_plan_v2.md "Production harness" + "Production safety"
(amended by q1e_plan_v2_1.md N3/N6/N8/N11/N12, q1e_plan_v2_2.md R1/V5).

Runs in the lab image on the lab runtime (/lab-python, 3.13), `--network host`, `--user 0:1000`, `--read-only`,
`--cap-drop ALL`, `no-new-privileges`, a /tmp tmpfs, the sidecar and lab runtime mounted read-only. It is long-lived:
  stdin line 1   the boot document {"conf": <secret-free YAML>, "secrets": {"mysql_password", "minio_user",
                 "minio_password"}, "ports": {...}, "tenant": <owner id>, "env": {name: value}}; the secrets stay in
                 process memory (the vendored config dicts) and are never written, printed or logged
  stdout         one JSON line `{"ready": ...}` after start-up, then one JSON line per request line
  stdin lines    {"op": "retrieve", "case": k, "payload": {...}} | {"op": "stats"} | {"op": "quit"}
The vendored code's own prints go to stderr. `--probe-sockets <ports-json>` runs only the isolation and the socket
and process guards, tries one connection per named denial and one process creation per route (the dry run's
negative probes); nothing is imported from the fork.

Adapters (the only replaced crossings; everything else is the vendored code, run unchanged). Each one has a
vendored-source assertion (VENDORED_ASSERTIONS, checked before anything is imported) and a negative test
(test_q1e_prod.py):
  conf        built by the driver from production's /ragflow/conf/service_conf.yaml, secrets and the MinIO user
              dropped, only hosts and ports rewritten (MySQL 127.0.0.1:3306, MinIO 127.0.0.1:9000, Qdrant the `ro`
              proxy); the secrets are put into common.config_utils.CONFIGS in memory before common.settings is
              imported (install_adapters, whose order is pinned by a test with fake modules)
  env         the driver mirrors an allowlist of production names; a name the isolation already set is refused
  sockets     SocketGuard on socket.getaddrinfo and socket.socket.connect/connect_ex: only 127.0.0.1:<allowed ports>;
              the named denials (6379 Redis, 6333 Qdrant bypassing ro, 8081 jina runtime, 8002 reranker) and every
              other address are refused and counted; canonical_bootstrap's audit hook (query mode) is the backstop.
              Both are in-process: they bind this Python process only, hence the process guard
  processes   ProcessGuard (Python level only, best-effort against the unmodified vendored code): an audit hook
              refuses every process-creation event (subprocess, os.system, posix_spawn, fork, forkpty, exec, spawn)
              except a subprocess.Popen of exactly `uname -p` (no env) or `/sbin/ldconfig -p` (ctypes' env), cwd None
              (the standard library's own probes on the import path: platform, ctypes.util.find_library);
              _posixsubprocess.fork_exec and its aliases need that admission's one-shot token (cleared when the Popen
              returns or fails), the runtime's argument layout with no preexec_fn and no callable, and exec only the
              program resolved at install; re-creating _posixsubprocess or _imp is refused; multiprocessing's
              spawnv_passfds is a refusal. Native code (ctypes, C extensions), the probes' own children and
              references reached through the guard itself are not seen. canonical_bootstrap's inventory (`processes` in the ready frame and in stats) records every
              audited attempt; `process_guard` records the admitted programs
  MySQL       pymysql init_command 'SET SESSION TRANSACTION READ ONLY' (conf connect params); every new connection
              checked with SELECT @@session.transaction_read_only = 1 (MySQLDatabase._connect); every statement through
              peewee.Database.execute_sql passes StatementGuard: one SELECT, no ';', no locking clause, no GET_LOCK,
              no INTO OUTFILE/DUMPFILE, no comment; a refusal raises GuardRefused and is counted
  Redis       InertRedis replaces rag.utils.redis_conn.REDIS_CONN before `import api.apps` and is rebound everywhere;
              get_or_create_secret_key answers locally; every call is logged; an unknown method raises and is counted
  storage     GuardedStorage over the vendored RAGFlowMinio admits get/obj_exist only (each call logged); the minio
              client's _url_open admits HTTP GET/HEAD only; anything else raises and is counted
  usage       TenantLLMService.increase_usage_by_id is a recording no-op (call site file:line recorded, returns 1)
  Langfuse    TenantLangfuseService.filter_by_tenant returns None (no auth_check, no traces)
  models      TenantLLMService.model_instance gets a copy of the config whose api_base is rewritten by host to the
              q1e-model-host listeners (jina-hf-runtime:8080 -> embed, jina-reranker-m0:8000 -> rerank); any other
              api_base is refused and counted; the bundle keeps the original config (its `id` drives usage)
  auth        an app before_request hook sets g.user to the production tenant owner's `user` row (read by SELECT,
              owner role checked in user_tenant); `_load_user` returns g.user first
"""
import hashlib
import importlib
import json
import os
import re
import socket
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
SIDECAR = os.path.dirname(HERE)
LOOPBACK = "127.0.0.1"
NAMED_DENIALS = {6379: "redis", 6333: "qdrant (bypasses ro)", 8081: "jina runtime", 8002: "reranker"}
# Production's model base URLs on the retrieval path (the HuggingFace and VLLM `default` instances) mapped to the
# q1e-model-host listener names; the driver passes the listener ports.
MODEL_HOSTS = {("jina-hf-runtime", 8080): "embed", ("jina-reranker-m0", 8000): "rerank"}
READ_ONLY_INIT = "SET SESSION TRANSACTION READ ONLY"
SECRET_KEY_NAME = "ragflow:system:secret_key"


class GuardRefused(Exception):
    """An adapter refused a crossing. A plain Exception, so a swallowing fork site still shows in the counters."""


class Counters:
    """Thread-safe counters and bounded event logs of every adapter."""

    def __init__(self):
        self.lock = threading.Lock()
        self.counts = {}
        self.logs = {}

    def add(self, name, n=1):
        with self.lock:
            self.counts[name] = self.counts.get(name, 0) + n

    def log(self, name, record, limit=5000):
        with self.lock:
            items = self.logs.setdefault(name, [])
            if len(items) < limit:
                items.append(record)
            else:
                self.counts["log_overflow." + name] = self.counts.get("log_overflow." + name, 0) + 1

    def snapshot(self):
        with self.lock:
            return {"counts": dict(self.counts), "log_sizes": {k: len(v) for k, v in self.logs.items()}}

    def logs_since(self, sizes):
        with self.lock:
            return {k: v[sizes.get(k, 0):] for k, v in self.logs.items() if len(v) > sizes.get(k, 0)}


REFUSAL_COUNTERS = ("socket.denied_named", "socket.denied_other", "sql.refused", "sql.read_only_check_failed",
                    "redis.unmapped", "storage.refused", "storage.http_refused", "model.refused", "process.refused")


def delta(before, after):
    out = {}
    for key in sorted(set(before) | set(after)):
        if after.get(key, 0) != before.get(key, 0):
            out[key] = after.get(key, 0) - before.get(key, 0)
    return out


# ------------------------------------------------------------------------------------------------ sockets
class SocketGuard:
    """Only 127.0.0.1:<allowed> may be resolved or connected; everything else is refused in-process before the
    socket call (this Python process only: children are the process guard's)."""

    def __init__(self, allowed_ports, counters, original_getaddrinfo, original_connect, original_connect_ex):
        self.allowed = {int(p) for p in allowed_ports}
        self.counters = counters
        self.original_getaddrinfo = original_getaddrinfo
        self.original_connect = original_connect
        self.original_connect_ex = original_connect_ex

    def admit(self, host, port, via):
        host = host.decode("ascii", "replace") if isinstance(host, bytes) else host
        try:
            port = int(port)
        except (TypeError, ValueError):
            port = None
        if host == LOOPBACK and port in self.allowed:
            self.counters.add("socket.admitted." + via)
            return
        if host == LOOPBACK and port in NAMED_DENIALS:
            self.counters.add("socket.denied_named")
            self.counters.add("socket.denied_named.%d" % port)
            self.counters.log("socket", {"denied": "%s:%s" % (host, port), "named": NAMED_DENIALS[port], "via": via})
        else:
            self.counters.add("socket.denied_other")
            self.counters.log("socket", {"denied": "%r:%r" % (host, port), "via": via})
        raise GuardRefused("q1e harness socket guard: %r:%r is not allowed" % (host, port))

    def getaddrinfo(self, host, port, *args, **kwargs):
        self.admit(host, port, "resolve")
        return self.original_getaddrinfo(host, port, *args, **kwargs)

    def _address(self, address):
        if isinstance(address, tuple) and len(address) >= 2:
            return address[0], address[1]
        return repr(address), None

    def connect(self, sock, address):
        self.admit(*self._address(address), via="connect")
        return self.original_connect(sock, address)

    def connect_ex(self, sock, address):
        self.admit(*self._address(address), via="connect")
        return self.original_connect_ex(sock, address)

    def install(self):
        guard = self
        socket.getaddrinfo = self.getaddrinfo
        socket.socket.connect = lambda sock, address: guard.connect(sock, address)
        socket.socket.connect_ex = lambda sock, address: guard.connect_ex(sock, address)


# ------------------------------------------------------------------------------------------------ processes
# The audit events of process creation (canonical_bootstrap records them and lets them proceed; the harness refuses).
PROCESS_EVENTS = frozenset({"subprocess.Popen", "os.system", "os.posix_spawn", "os.fork", "os.forkpty", "os.exec",
                            "os.spawn"})
# The only children admitted: a subprocess.Popen whose full argv, cwd and env are exactly one of these rows, run as the
# program resolved at install time. They are the standard library's own probes on the vendored import path (measured
# offline, fix round 1): platform's processor probe `uname -p` (azure.identity's user agent; no env, PATH lookup) and
# ctypes.util.find_library's `/sbin/ldconfig -p` (trio, torch; ctypes passes this exact env). Neither opens a socket or
# takes input from the harness.
PROCESS_ALLOWED = {("uname", "-p"): None, ("/sbin/ldconfig", "-p"): {"LC_ALL": "C", "LANG": "C"}}


def _argv(value):
    if not isinstance(value, (list, tuple)):
        return None
    try:
        return tuple(os.fsdecode(a) for a in value)
    except TypeError:
        return None


def _env(value):
    """A Popen env as {str: str} (None stays None; anything else that is not a mapping is returned as given)."""
    if value is None or not hasattr(value, "items"):
        return value
    try:
        return {os.fsdecode(k): os.fsdecode(v) for k, v in value.items()}
    except TypeError:
        return value


def resolve_program(name, path=None):
    """The absolute program a Popen of `name` runs: `name` itself when it has a slash (it must be executable), else
    the PATH lookup (shutil.which over `path`, default os.environ's PATH). None when it does not resolve."""
    import shutil
    if os.path.dirname(name):
        return name if os.path.isfile(name) and os.access(name, os.X_OK) else None
    return shutil.which(name, path=path)


# _posixsubprocess.fork_exec's positional layout per runtime: (argument count, index of preexec_fn), read from each
# runtime's subprocess.py (lab 3.13.11: 23 arguments, preexec_fn at 21, then _USE_VFORK; host 3.10: 21, preexec_fn
# last). Any other runtime has no admitted layout: every fork_exec is refused there (fail closed).
FORK_EXEC_LAYOUT = {(3, 10): (21, 20), (3, 13): (23, 21)}
# Modules whose re-creation would hand back an original: a fresh _posixsubprocess instance carries the original
# fork_exec, a fresh _imp the original create_builtin (and so a fresh _posixsubprocess).
REIMPORT_REFUSED = frozenset({"_posixsubprocess", "_imp"})


class ProcessGuard:
    """No child process but the two admitted probes: a child would run without the socket, statement, Redis and
    storage guards and, under --network host, could reach production directly. Enforced at the Python level only, and
    best-effort against the unmodified vendored code (not against code written to evade it):
      - an audit hook refuses every process-creation event except a subprocess.Popen whose argv is a PROCESS_ALLOWED
        row with cwd None, env exactly the row's env and executable None or argv[0]; that admission sets a one-shot,
        per-thread token, which subprocess.Popen._execute_child clears on every exit (a Popen that fails after its
        audit event leaves no token behind);
      - _posixsubprocess.fork_exec (and every module binding of it, e.g. 3.13's subprocess._fork_exec) is replaced by a
        wrapper that refuses any call without the token, with keyword arguments or another argument count than this
        runtime's layout (FORK_EXEC_LAYOUT), with a preexec_fn or any other callable argument, or whose argv, cwd or
        env differ from the token; every existing candidate in the executable list must resolve to the program
        resolved at install time, and the child is exec'd from that program alone (a PATH change or a planted
        symlink cannot choose the binary);
      - re-creating _posixsubprocess or _imp (REIMPORT_REFUSED) is refused: the `import` audit event and
        _imp.create_builtin/create_dynamic (importlib.import_module, module_from_spec and __import__ all create a
        builtin module through it);
      - multiprocessing's spawnv_passfds (which raises no audit event) is a refusal.
    Not seen: process creation by native code (ctypes, C extensions call fork/exec/system directly), the children of
    the admitted probes (/sbin/ldconfig is a shell script in the image), and references to an original taken before
    install or reached through the guard object itself (gc, the wrapper's own attributes). canonical_bootstrap's own
    hook runs first and records every audited attempt in its process inventory."""

    def __init__(self, counters, program=None, path=None):
        self.counters = counters
        self.program = program
        self.original_fork_exec = None
        self.token = threading.local()
        self.layout = FORK_EXEC_LAYOUT.get(tuple(sys.version_info[:2]))
        self.resolved = {}
        for argv in PROCESS_ALLOWED:
            found = resolve_program(argv[0], path)
            if found is not None:
                self.resolved[argv] = (found, os.path.realpath(found))

    def record(self):
        """The admitted programs as resolved at install (the ready frame and stats carry it)."""
        return [{"argv": list(argv), "program": found, "realpath": real, "env": PROCESS_ALLOWED[argv]}
                for argv, (found, real) in sorted(self.resolved.items())]

    def refuse(self, event, args):
        try:
            program = self.program(event, args) if self.program else event
        except Exception:
            program = "unknown"
        self.counters.add("process.refused")
        self.counters.log("process", {"event": event, "program": str(program)[:200]})
        raise GuardRefused("q1e harness: process creation refused (%s %s)" % (event, program))

    def audit(self, event, args):
        if event == "import" and args and args[0] in REIMPORT_REFUSED:
            self.token.value = None
            self.refuse("import", ("re-import of %s" % args[0],))
        if event not in PROCESS_EVENTS:
            return
        self.token.value = None
        if event == "subprocess.Popen" and len(args) > 3:
            argv = _argv(args[1])
            if argv in self.resolved and (args[0] is None or os.fsdecode(args[0]) == argv[0]) and args[2] is None \
                    and _env(args[3]) == PROCESS_ALLOWED[argv]:
                self.token.value = argv
                self.counters.log("process", {"event": event, "audited": list(argv)})
                return
        self.refuse(event, args)

    def spawnv_passfds(self, path, args, passfds):
        self.refuse("multiprocessing.spawn", (path,))

    def fork_exec(self, *args, **kwargs):
        token, self.token.value = getattr(self.token, "value", None), None
        argv = _argv(args[0]) if args else None
        why = None
        if token is None:
            why = "no admitted subprocess.Popen before it"
        elif argv != token or kwargs:
            why = "argv differs from the admitted Popen"
        elif self.layout is None or len(args) != self.layout[0]:
            why = "argument count is not this runtime's fork_exec layout"
        elif args[self.layout[1]] is not None:
            why = "preexec_fn set"
        elif any(callable(a) for a in args):
            why = "callable argument"
        elif args[4] is not None:
            why = "cwd set"
        else:
            env = PROCESS_ALLOWED[token]
            want = None if env is None else sorted(os.fsencode("%s=%s" % kv) for kv in env.items())
            got = None if args[5] is None else sorted(os.fsencode(e) for e in args[5])
            program, real = self.resolved[token]
            candidates = [os.fsdecode(c) for c in (args[1] or ())]
            existing = [c for c in candidates if os.path.lexists(c)]
            if got != want:
                why = "env differs from the admitted Popen"
            elif not existing or any(os.path.realpath(c) != real for c in existing):
                why = "executable list does not resolve to %s" % program
        if why is not None:
            self.refuse("_posixsubprocess.fork_exec", ("%s: %s" % (argv[0] if argv else None, why),))
        self.counters.add("process.admitted")
        self.counters.log("process", {"event": "_posixsubprocess.fork_exec", "admitted": list(argv),
                                      "program": program})
        return self.original_fork_exec(args[0], (os.fsencode(program),), *args[2:])

    def creation(self, original):
        """An _imp.create_builtin/create_dynamic wrapper refusing the specs named in REIMPORT_REFUSED."""
        guard = self

        def create(spec, *args, **kwargs):
            name = getattr(spec, "name", None)
            if not isinstance(name, str) or name in REIMPORT_REFUSED:
                guard.token.value = None
                guard.refuse("_imp.create", ("re-creation of %s" % (name,),))
            return original(spec, *args, **kwargs)
        return create

    def execute_child(self, original):
        """A subprocess.Popen._execute_child wrapper: the token its audit event set never outlives the call."""
        guard = self

        def _execute_child(popen, *args, **kwargs):
            try:
                return original(popen, *args, **kwargs)
            finally:
                guard.token.value = None
        return _execute_child

    def install(self, addaudithook, mp_util, posixsubprocess, imp, popen):
        """`imp` is the _imp module and `popen` subprocess.Popen (fakes in the unit tests)."""
        import subprocess  # noqa: F401  (3.13 aliases fork_exec as subprocess._fork_exec at import: rebound below)
        addaudithook(self.audit)
        mp_util.spawnv_passfds = self.spawnv_passfds
        popen._execute_child = self.execute_child(popen._execute_child)
        imp.create_builtin = self.creation(imp.create_builtin)
        imp.create_dynamic = self.creation(imp.create_dynamic)
        self.original_fork_exec = posixsubprocess.fork_exec
        posixsubprocess.fork_exec = self.fork_exec
        rebind(self.original_fork_exec, self.fork_exec)


def process_inventory():
    """canonical_bootstrap's record of every process-creation attempt (refused ones included)."""
    cb = sys.modules.get("canonical_bootstrap")
    return cb.executed() if cb is not None else []


# ------------------------------------------------------------------------------------------------ MySQL
LOCKING = ("for update", "for share", "lock in share mode", "get_lock", "release_lock", "into outfile",
           "into dumpfile")


class StatementGuard:
    """Admits a single SELECT: no ';', no locking clause, no named lock, no file write, no comment."""

    def __init__(self, counters):
        self.counters = counters

    def reason(self, sql):
        text = sql.decode("utf-8", "replace") if isinstance(sql, bytes) else str(sql)
        low = re.sub(r"\s+", " ", text.strip().lower())
        if not re.match(r"^select\s", low + " "):
            return "not a SELECT"
        if ";" in text:
            return "';'"
        if "/*" in text or "#" in text or "--" in text:
            return "comment"
        for clause in LOCKING:
            if clause in low:
                return clause
        return None

    def check(self, sql):
        why = self.reason(sql)
        if why is None:
            self.counters.add("sql.admitted")
            return
        self.counters.add("sql.refused")
        self.counters.log("sql_refused", {"reason": why, "sql": str(sql)[:300]})
        raise GuardRefused("q1e harness statement guard: %s" % why)

    def wrap_execute_sql(self, original):
        guard = self

        def execute_sql(db, sql, params=None, *args, **kwargs):
            guard.check(sql)
            return original(db, sql, params, *args, **kwargs)
        return execute_sql


def read_only_connect(original, counters):
    """MySQLDatabase._connect wrapper: every new connection must report @@session.transaction_read_only = 1."""
    def _connect(db, *args, **kwargs):
        conn = original(db, *args, **kwargs)
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT @@session.transaction_read_only")
            row = cursor.fetchone()
        finally:
            cursor.close()
        value = row[0] if row else None
        if str(value) != "1":
            counters.add("sql.read_only_check_failed")
            try:
                conn.close()
            finally:
                raise GuardRefused("q1e harness: new MySQL connection is not read-only (%r)" % (value,))
        counters.add("sql.read_only_checked")
        return conn
    return _connect


# ------------------------------------------------------------------------------------------------ Redis
class InertRedis:
    """Never reaches Redis: known calls answer inert defaults and are logged; any other method raises."""
    DEFAULTS = {"get": None, "set": True, "exist": False, "set_obj": True, "mget": None, "delete": True,
                "is_alive": False}

    def __init__(self, counters):
        object.__setattr__(self, "_counters", counters)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        counters = self._counters

        def call(*args, **kwargs):
            counters.add("redis.calls")
            counters.log("redis", {"call": name, "key": str(args[0])[:120] if args else None})
            if name == "get_or_create_secret_key":
                return args[1] if len(args) > 1 else kwargs.get("new_value")
            if name not in self.DEFAULTS:
                counters.add("redis.unmapped")
                raise GuardRefused("q1e harness: redis.%s is not mapped" % name)
            return self.DEFAULTS[name]
        return call


# ------------------------------------------------------------------------------------------------ storage
STORAGE_READS = ("get", "obj_exist")


class GuardedStorage:
    """Production MinIO through the vendored client: get/obj_exist only, every call logged."""

    def __init__(self, real, counters):
        object.__setattr__(self, "_real", real)
        object.__setattr__(self, "_counters", counters)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        real, counters = self._real, self._counters
        if name not in STORAGE_READS:
            def refused(*args, **kwargs):
                counters.add("storage.refused")
                counters.log("storage", {"op": name, "refused": True, "args": [str(a)[:120] for a in args[:2]]})
                raise GuardRefused("q1e harness: storage.%s is not a read" % name)
            return refused
        method = getattr(real, name)

        def read(*args, **kwargs):
            started = time.monotonic()
            record = {"op": name, "args": [str(a)[:160] for a in args[:2]]}
            try:
                value = method(*args, **kwargs)
            except Exception as err:
                record["error"] = "%s: %s" % (type(err).__name__, str(err)[:200])
                raise
            finally:
                record["seconds"] = round(time.monotonic() - started, 3)
                counters.add("storage." + name)
                counters.log("storage", record)
            record["result"] = len(value) if isinstance(value, (bytes, bytearray)) else (
                bool(value) if name == "obj_exist" else type(value).__name__)
            return value
        return read


def guard_url_open(original, counters):
    """minio.Minio._url_open wrapper: HTTP GET/HEAD only."""
    def _url_open(client, method, *args, **kwargs):
        counters.add("storage.http.%s" % method)
        if method not in ("GET", "HEAD"):
            counters.add("storage.http_refused")
            counters.log("storage", {"http": method, "refused": True})
            raise GuardRefused("q1e harness: MinIO %s is not a read" % method)
        return original(client, method, *args, **kwargs)
    return _url_open


# ------------------------------------------------------------------------------------------------ usage, Langfuse
class UsageRecorder:
    """increase_usage_by_id as a recording no-op: the vendored call site and the would-be write are recorded."""

    def __init__(self, counters):
        self.counters = counters

    def __call__(self, model_id, used_tokens, *args, **kwargs):
        site = None
        for frame in reversed(traceback.extract_stack()[:-1]):
            if os.path.basename(frame.filename) != os.path.basename(__file__):
                site = "%s:%d" % (os.path.basename(frame.filename), frame.lineno)
                break
        self.counters.add("usage.calls")
        self.counters.log("usage", {"site": site, "model_id": model_id, "used_tokens": used_tokens})
        return 1


def langfuse_none(counters):
    def filter_by_tenant(*args, **kwargs):
        counters.add("langfuse.filter_by_tenant")
        return None
    return filter_by_tenant


# ------------------------------------------------------------------------------------------------ models
def split_base(url):
    from urllib.parse import urlsplit
    parts = urlsplit(url or "")
    return parts.scheme, parts.hostname, parts.port, parts.path


def rewrite_model_config(config, ports, counters):
    """A copy of `config` whose api_base points at the q1e-model-host listener for its production host; any other
    api_base is refused. `ports` maps a listener name (embed, rerank) to its 127.0.0.1 port."""
    scheme, host, port, path = split_base(config.get("api_base"))
    listener = MODEL_HOSTS.get((host, port))
    if scheme != "http" or listener is None or listener not in ports:
        counters.add("model.refused")
        counters.log("model", {"refused": config.get("api_base"), "llm_name": config.get("llm_name")})
        raise GuardRefused("q1e harness: model api_base %r is not mapped" % (config.get("api_base"),))
    out = dict(config)
    out["api_base"] = "http://%s:%d%s" % (LOOPBACK, int(ports[listener]), path.rstrip("/"))
    counters.add("model.rewritten." + listener)
    counters.log("model", {"from": config.get("api_base"), "to": out["api_base"], "llm_name": config.get("llm_name"),
                           "model_type": str(config.get("model_type")), "id": config.get("id")})
    return out


# ------------------------------------------------------------------------------------------------ vendored assertions
# (file under vendor/, line number or None, exact text): each adapter's crossing as the vendored code spells it.
VENDORED_ASSERTIONS = (
    ("conf", "common/config_utils.py", None, "CONFIGS = read_config()"),
    ("conf", "common/config_utils.py", None, "    return CONFIGS.get(key, default)"),
    ("conf", "common/settings.py", None, "DATABASE = load_database_config(DATABASE_TYPE)"),
    ("conf", "common/settings.py", None, '        MINIO = decrypt_database_config(name="minio")'),
    ("conf", "common/settings.py", None, "        docStoreConn = qdrant_conn_module.QdrantConnection()"),
    ("conf", "rag/utils/qdrant_conn.py", None, '        self.url = conf.get("url") or f"{scheme}://{host}:{http_port}"'),
    ("MySQL", "api/db/db_models.py", None, "DB = BaseDataBase().database_connection"),
    ("MySQL", "api/db/db_models.py", None, "        self.database_connection = PooledDatabase[settings.DATABASE_TYPE.upper()].value(db_name, **database_config)"),
    ("MySQL", "api/db/db_models.py", None, "class RetryingPooledMySQLDatabase(PooledMySQLDatabase):"),
    ("MySQL", "api/db/db_models.py", None, "                return super().execute_sql(sql, params, commit)"),
    ("Redis", "rag/utils/redis_conn.py", None, "REDIS_CONN = RedisDB()"),
    ("Redis", "common/settings.py", None, '    secret_key = REDIS_CONN.get_or_create_secret_key("ragflow:system:secret_key", generated_key)'),
    ("storage", "common/settings.py", None, "    storage_impl = StorageFactory.create(Storage[STORAGE_IMPL_TYPE])"),
    ("storage", "rag/utils/minio_conn.py", None, '                access_key=settings.MINIO["user"],'),
    ("storage", "rag/utils/minio_conn.py", None, '                secret_key=settings.MINIO["password"],'),
    ("usage", "api/db/services/tenant_llm_service.py", None, "    def increase_usage_by_id(cls, tenant_model_id: int, used_tokens: int):"),
    ("usage", "api/db/services/tenant_llm_service.py", None, "            update_cnt = cls.model.update(used_tokens=cls.model.used_tokens + used_tokens).where(cls.model.id == tenant_model_id).execute()"),
    ("usage", "api/db/services/llm_service.py", 254, '            TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens)'),
    ("usage", "api/db/services/llm_service.py", 260, '            TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens)'),
    ("usage", "api/db/services/llm_service.py", 343, '        if self.model_config.get("id") and not TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens):'),
    ("usage", "api/db/services/llm_service.py", 362, '        if self.model_config.get("id") and not TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens):'),
    ("usage", "api/db/services/llm_service.py", 410, '        if self.model_config.get("id") and not TenantLLMService.increase_usage_by_id(self.model_config["id"], used_tokens):'),
    ("Langfuse", "api/db/services/langfuse_service.py", None, "    def filter_by_tenant(cls, tenant_id):"),
    ("Langfuse", "api/db/services/tenant_llm_service.py", None, "        langfuse_keys = TenantLangfuseService.filter_by_tenant(tenant_id=tenant_id)"),
    ("models", "api/db/services/tenant_llm_service.py", None, "        self.mdl = TenantLLMService.model_instance(model_config, lang=lang, **kwargs)"),
    ("models", "api/db/services/tenant_llm_service.py", None, '    def model_instance(cls, model_config: dict, lang="Chinese", **kwargs):'),
    ("models", "api/apps/restful_apis/chunk_api.py", None, "        embd_mdl = LLMBundle(kb.tenant_id, embd_model_config)"),
    ("models", "api/apps/restful_apis/chunk_api.py", None, "            rerank_mdl = LLMBundle(kb.tenant_id, rerank_model_config)"),
    ("auth", "api/apps/__init__.py", None, '    if getattr(g, "user", None) and (not explicit_auth_types or getattr(g, "auth_type", None) in auth_types):'),
    ("auth", "api/apps/restful_apis/chunk_api.py", None, '@manager.route("/retrieval", methods=["POST"])  # noqa: F821'),
)


def vendored_assertion_failures(vendor_dir):
    """Each VENDORED_ASSERTIONS row whose text is not where it is expected (a list of strings; [] = all hold)."""
    failures, cache = [], {}
    for adapter, rel, line, text in VENDORED_ASSERTIONS:
        path = os.path.join(vendor_dir, rel)
        if path not in cache:
            try:
                with open(path, encoding="utf-8") as stream:
                    cache[path] = stream.read().split("\n")
            except OSError as err:
                cache[path] = None
                failures.append("%s: %s unreadable (%s)" % (adapter, rel, err))
        lines = cache[path]
        if lines is None:
            continue
        if line is None:
            if text not in lines:
                failures.append("%s: %s lacks %r" % (adapter, rel, text[:100]))
        elif line > len(lines) or lines[line - 1] != text:
            failures.append("%s: %s:%d is not %r" % (adapter, rel, line, text[:100]))
    return failures


def rebind(original, replacement, skip=()):
    """Replace every module-level binding of `original` (from-imports included)."""
    for module in list(sys.modules.values()):
        d = getattr(module, "__dict__", None)
        if not d or module in skip:
            continue
        for key, value in list(d.items()):
            if value is original:
                d[key] = replacement


def install_classmethod(klass, name, function):
    """Replace klass.name with a classmethod calling function(*args) without the class (recording no-ops)."""
    setattr(klass, name, classmethod(lambda cls, *args, **kwargs: function(*args, **kwargs)))


def wrap_model_instance(service, ports, counters):
    """service.model_instance gets a copy of the config with its api_base rewritten (rewrite_model_config)."""
    original = service.__dict__["model_instance"].__func__
    service.model_instance = classmethod(
        lambda cls, model_config, *a, **k: original(cls, rewrite_model_config(model_config, ports, counters), *a, **k))


def install_adapters(counters, secrets, ports, importer=None):
    """Every replaced crossing, in this order (the order is load-bearing):
      1. the secrets and init_command into common.config_utils.CONFIGS (before common.settings is first imported)
      2. peewee: StatementGuard on Database.execute_sql, the read-only check on MySQLDatabase._connect
      3. minio: Minio._url_open admits GET/HEAD only
      4. InertRedis as rag.utils.redis_conn.REDIS_CONN (its import loads common.settings, not init_settings)
      5. `import api.apps` (settings.init_settings(): DB, storage, the Qdrant client), then InertRedis rebound
      6. GuardedStorage rebound over settings.STORAGE_IMPL
      7. usage recorder, Langfuse None, the model_instance rewrite
    `secrets` is emptied. Returns {"app", "settings", "real_storage", "db_models"}."""
    importer = importer or importlib.import_module
    config_utils = importer("common.config_utils")
    mysql_conf = config_utils.CONFIGS["mysql"]
    mysql_conf["password"] = secrets.pop("mysql_password")
    mysql_conf["init_command"] = READ_ONLY_INIT
    minio_conf = config_utils.CONFIGS["minio"]
    minio_conf["user"], minio_conf["password"] = secrets.pop("minio_user"), secrets.pop("minio_password")
    secrets.clear()

    peewee = importer("peewee")
    guard = StatementGuard(counters)
    peewee.Database.execute_sql = guard.wrap_execute_sql(peewee.Database.execute_sql)
    peewee.MySQLDatabase._connect = read_only_connect(peewee.MySQLDatabase._connect, counters)
    minio = importer("minio")
    minio.Minio._url_open = guard_url_open(minio.Minio._url_open, counters)
    redis_conn = importer("rag.utils.redis_conn")
    real_redis, inert = redis_conn.REDIS_CONN, InertRedis(counters)
    redis_conn.REDIS_CONN = inert

    apps = importer("api.apps")
    rebind(real_redis, inert, skip=(sys.modules[__name__],))
    settings = importer("common.settings")
    real_storage = settings.STORAGE_IMPL
    storage = GuardedStorage(real_storage, counters)
    rebind(real_storage, storage, skip=(sys.modules[__name__],))
    settings.STORAGE_IMPL = storage

    tenant_llm_service = importer("api.db.services.tenant_llm_service").TenantLLMService
    langfuse_service = importer("api.db.services.langfuse_service").TenantLangfuseService
    install_classmethod(tenant_llm_service, "increase_usage_by_id", UsageRecorder(counters))
    install_classmethod(langfuse_service, "filter_by_tenant", langfuse_none(counters))
    wrap_model_instance(tenant_llm_service, {"embed": ports["embed"], "rerank": ports["rerank"]}, counters)
    return {"app": apps.app, "settings": settings, "real_storage": real_storage,
            "db_models": importer("api.db.db_models")}


def load_owner(db_models, tenant):
    """(user, membership): the tenant's `user` row and its own user_tenant row; user is None unless the role is owner."""
    user_model, member_model = db_models.User, db_models.UserTenant
    user = user_model.get_or_none(user_model.id == tenant)
    membership = member_model.get_or_none((member_model.user_id == tenant) & (member_model.tenant_id == tenant))
    if user is None or membership is None or membership.role != "owner":
        return None, membership
    return user, membership


def install_owner_fixture(app, g, user):
    """An app before_request hook that sets g.user (the vendored _load_user returns g.user first)."""
    @app.before_request
    async def q1e_owner_fixture():
        g.user = user
    return q1e_owner_fixture


def env_conflicts(env, environ):
    """Mirrored env names the harness refuses: any name the isolation already set (it would override isolation)."""
    return sorted(name for name in env if name in environ or name == "RAGFLOW_CONFIG")


# ------------------------------------------------------------------------------------------------ process
SEED_PROBE_TEXT = "q1e-seed-probe"


def emit(stream, doc):
    stream.write(json.dumps(doc, sort_keys=True, ensure_ascii=False, default=str) + "\n")
    stream.flush()


def isolate(allowed_ports):
    """canonical_bootstrap query-mode isolation (the audit hook) plus the socket and process guards; returns
    (counters, the process guard's record of the admitted programs, resolved under the isolation's PATH)."""
    sys.path.insert(0, SIDECAR)
    import canonical_bootstrap as cb
    cb.isolate("query")
    for port in allowed_ports:
        cb.allow_endpoint(LOOPBACK, port)
    counters = Counters()
    SocketGuard(allowed_ports, counters, socket.getaddrinfo, socket.socket.connect, socket.socket.connect_ex).install()
    import _imp
    import _posixsubprocess
    import multiprocessing.util as mp_util
    import subprocess
    guard = ProcessGuard(counters, cb._program)
    guard.install(sys.addaudithook, mp_util, _posixsubprocess, _imp, subprocess.Popen)
    return counters, guard.record()


def _probe(attempt):
    try:
        attempt()
        return "CONNECTED"
    except GuardRefused as err:
        return "refused by guard: %s" % err
    except Exception as err:  # the audit hook or the OS: not the guard's refusal
        return "other: %s: %s" % (type(err).__name__, err)


def _fork_probe():
    pid = os.fork()
    if pid == 0:
        os._exit(0)
    os.waitpid(pid, 0)


def _planted_uname_probe(subprocess, plant):
    """`uname -p` with a planted `uname` symlink (to /bin/echo) first on os.environ's PATH: the Popen is admitted (no
    env, no cwd), so it is the fork_exec wrapper that must refuse the executable list."""
    os.makedirs(plant, exist_ok=True)
    link = os.path.join(plant, "uname")
    if not os.path.lexists(link):
        os.symlink("/bin/echo", link)
    saved = os.environ.get("PATH", "")
    os.environ["PATH"] = plant + os.pathsep + saved
    try:
        subprocess.run(["uname", "-p"], stdout=subprocess.DEVNULL, check=False)
    finally:
        os.environ["PATH"] = saved


def _fork_exec_args(argv, candidates, preexec_fn=None):
    """A full fork_exec argument tuple in this runtime's layout (FORK_EXEC_LAYOUT; 3.13 when unknown): no cwd, no
    env, the child's stdin, stdout and stderr on /dev/null (fd 1 is the protocol stream in --probe-sockets mode), a
    fresh error pipe. Returns (args, fds to close)."""
    count, _ = FORK_EXEC_LAYOUT.get(tuple(sys.version_info[:2]), (23, 21))
    null = os.open(os.devnull, os.O_RDWR)
    err_r, err_w = os.pipe()
    head = (argv, candidates, True, (err_w,), None, None, null, -1, -1, null, -1, null, err_r, err_w, True, False)
    ids = (None, None, None, -1)                      # gid, gids, uid, umask
    if count == 23:                                   # process_group before the ids, allow_vfork last
        return head + (-1,) + ids + (preexec_fn, False), (null, err_r, err_w)
    return head + ids + (preexec_fn,), (null, err_r, err_w)


def _direct_fork_exec(fork_exec, preexec_fn=None):
    """A direct fork_exec of `uname -p` from the resolved candidates, full layout; reaps any child it creates."""
    import shutil
    found = shutil.which("uname") or "/usr/bin/uname"
    args, fds = _fork_exec_args([b"uname", b"-p"], [os.fsencode(found)], preexec_fn)
    try:
        pid = fork_exec(*args)
        os.waitpid(pid, 0)
    finally:
        for fd in fds:
            os.close(fd)


def _leftover_token_probe(subprocess, posixsubprocess):
    """A Popen admitted by the audit hook that fails after its audit event (a bad pass_fds), then a direct fork_exec
    on the same thread: the failed Popen must leave no token for it."""
    try:
        subprocess.Popen(["uname", "-p"], pass_fds=("x",), stdout=subprocess.DEVNULL)
    except (TypeError, ValueError):
        pass
    _direct_fork_exec(posixsubprocess.fork_exec)


def _reimport_probe(how):
    """A fresh _posixsubprocess (or _imp) module instance: it would carry the original fork_exec (create_builtin).
    sys.modules is restored whatever happens."""
    import importlib.util
    name = "_imp" if how == "imp_spec" else "_posixsubprocess"
    saved = sys.modules.get(name)
    try:
        if how == "import_module":
            del sys.modules[name]
            fresh = importlib.import_module(name)
        elif how == "dunder":
            del sys.modules[name]
            fresh = __import__(name)
        else:
            fresh = importlib.util.module_from_spec(importlib.util.find_spec(name))
        if name == "_imp":
            fresh = fresh.create_builtin(importlib.util.find_spec("_posixsubprocess"))
        _direct_fork_exec(fresh.fork_exec)
    finally:
        sys.modules[name] = saved


def probe_routes(subprocess, mp_util, posixsubprocess, plant="/tmp/q1e-probe-path"):
    """(name, attempt) per process-creation route the negative probes try; each must be refused by the guard."""
    direct = (["uname", "-p"], [b"/usr/bin/uname"], True, (), None, None)
    return (("subprocess", lambda: subprocess.run(["/bin/true"], check=False)),
            ("fork", _fork_probe),
            ("posix_spawn", lambda: os.waitpid(os.posix_spawn("/bin/true", ["true"], {}), 0)),
            ("mp_spawn", lambda: mp_util.spawnv_passfds("/bin/true", ["true"], [])),
            ("fork_exec_direct", lambda: posixsubprocess.fork_exec(*direct)),
            ("fork_exec_alias", lambda: getattr(subprocess, "_fork_exec")(*direct)),
            ("uname_env", lambda: subprocess.run(["uname", "-p"], env={"PATH": "/tmp"}, stdout=subprocess.DEVNULL)),
            ("uname_executable", lambda: subprocess.run(["uname", "-p"], executable="/bin/echo",
                                                        stdout=subprocess.DEVNULL)),
            ("uname_planted", lambda: _planted_uname_probe(subprocess, plant)),
            ("uname_preexec_fn", lambda: subprocess.run(["uname", "-p"], preexec_fn=lambda: None,
                                                        stdout=subprocess.DEVNULL)),
            ("leftover_token", lambda: _leftover_token_probe(subprocess, posixsubprocess)),
            ("reimport_import_module", lambda: _reimport_probe("import_module")),
            ("reimport_dunder", lambda: _reimport_probe("dunder")),
            ("reimport_spec", lambda: _reimport_probe("spec")),
            ("reimport_imp_spec", lambda: _reimport_probe("imp_spec")))


def probe_sockets(allowed_ports, out):
    """The negative probes through the same guards: one resolve-and-connect per named denial, and one attempt per
    process-creation route (probe_routes)."""
    counters, guard_record = isolate(allowed_ports)
    results = {}
    for port in sorted(NAMED_DENIALS):
        results["%d/resolve" % port] = _probe(lambda: socket.create_connection((LOOPBACK, port), timeout=2).close())
        results["%d/connect" % port] = _probe(lambda: socket.socket(socket.AF_INET, socket.SOCK_STREAM).connect(
            (LOOPBACK, port)))
    import _posixsubprocess
    import subprocess
    import multiprocessing.util as mp_util
    for name, attempt in probe_routes(subprocess, mp_util, _posixsubprocess):
        results["process/%s" % name] = _probe(attempt).replace("CONNECTED", "CREATED")
    emit(out, {"probe_sockets": results, "counters": counters.snapshot()["counts"],
               "log": counters.logs_since({}).get("socket", []),
               "process_log": counters.logs_since({}).get("process", []), "processes": process_inventory(),
               "process_guard": guard_record})
    ok = all(v.startswith("refused by guard") for v in results.values())
    return 0 if ok else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    real_stdout = sys.stdout
    sys.stdout = sys.stderr            # anything the vendored code prints stays out of the protocol
    if argv[:1] == ["--probe-sockets"]:
        return probe_sockets(json.loads(argv[1]), real_stdout)
    failures = vendored_assertion_failures(os.path.join(SIDECAR, "vendor"))
    if failures:
        emit(real_stdout, {"ready": False, "error": "vendored assertions", "failures": failures})
        return 2
    boot = json.loads(sys.stdin.readline())
    secrets = boot.pop("secrets")
    ports = boot["ports"]
    allowed = [ports["ro"], ports["mysql"], ports["minio"], ports["embed"], ports["rerank"]]
    counters, guard_record = isolate(allowed)
    env = boot.get("env") or {}
    conflicts = env_conflicts(env, os.environ)
    if conflicts:
        emit(real_stdout, {"ready": False, "error": "mirrored env names the isolation sets", "names": conflicts})
        return 2

    conf_dir = "/tmp/q1e-prod-conf"
    os.makedirs(conf_dir, exist_ok=True)
    with open(os.path.join(conf_dir, "service_conf.yaml"), "w", encoding="utf-8") as stream:
        stream.write(boot["conf"])     # secret-free (the driver dropped every secret key and the MinIO user)
    for name, value in env.items():
        os.environ[name] = value
    os.environ["RAGFLOW_CONFIG"] = os.path.join(conf_dir, "service_conf.yaml")
    os.environ["DOC_ENGINE"] = "qdrant"

    from lab_imports import activate
    activate(resource_base="/lab-assets")
    started = time.monotonic()
    installed = install_adapters(counters, secrets, ports)
    del secrets
    settings, real_storage, app = installed["settings"], installed["real_storage"], installed["app"]

    tenant = boot["tenant"]
    user, membership = load_owner(installed["db_models"], tenant)
    if user is None:
        emit(real_stdout, {"ready": False, "error": "tenant owner not found", "counters": counters.snapshot()})
        return 2
    from quart import g
    install_owner_fixture(app, g, user)

    import asyncio
    from importlib.metadata import version
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    client = app.test_client()
    emit(real_stdout, {"ready": True, "startup_seconds": round(time.monotonic() - started, 3),
                       "counters": counters.snapshot()["counts"], "auth": {"user": user.id, "role": membership.role},
                       "env": sorted(env), "python": sys.version.split()[0],
                       "qdrant_client": version("qdrant-client"), "peewee": version("peewee"),
                       "qdrant_url": settings.docStoreConn.url, "storage": type(real_storage).__name__,
                       "assertions": len(VENDORED_ASSERTIONS), "processes": process_inventory(),
                       "process_guard": guard_record,
                       # F-Q-20 (plan v3 §2.3, V2-8): the hash secret this process runs under, observable without the
                       # environment (isolation clears it); a recomputation child must reproduce it
                       "seed_probe": hash(SEED_PROBE_TEXT)})

    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        op = request.get("op")
        if op == "quit":
            break
        if op == "stats":
            emit(real_stdout, {"stats": counters.snapshot()["counts"], "logs": counters.logs_since({}),
                               "processes": process_inventory(), "process_guard": guard_record})
            continue
        if op != "retrieve":
            emit(real_stdout, {"error": "unknown op %r" % op})
            continue
        before = counters.snapshot()
        raw = json.dumps(request["payload"]).encode("utf-8")
        t0 = time.monotonic()
        try:
            response = loop.run_until_complete(client.open("/api/v1/retrieval", method="POST", data=raw,
                                                           headers={"Content-Type": "application/json"}))
            payload = loop.run_until_complete(response.get_data())
            try:
                body = json.loads(payload)
            except ValueError:
                body = {"_non_json": payload.decode("utf-8", "replace")[:2000]}
            result = {"http": response.status_code, "body": body}
        except Exception as err:
            result = {"http": None, "error": "%s: %s" % (type(err).__name__, err)}
        after = counters.snapshot()
        result.update({"case": request.get("case"), "seconds": round(time.monotonic() - t0, 3),
                       "adapters": delta(before["counts"], after["counts"]),
                       "adapter_logs": counters.logs_since(before["log_sizes"])})
        emit(real_stdout, result)
    return 0


if __name__ == "__main__":
    code = main()
    sys.stderr.flush()
    os._exit(code)
