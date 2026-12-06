"""Answer mode (fork-answer.v1): the fork's chat turn in a long-lived worker.

Design: docs/develop/audits/vision_critical_path_20261018/w0_design_v3.md §2.1-2.3 (mode, database access, loader
steps 1-9), §3.3 (what the worker runs: a reviewed copy of the fork route `session_completion`), §7 (RC-21); frames,
transport, drain and retirement: w2b_design.md §3-§4 (ANSWER.md). The worker runs the fork's chat code the way
production runs it: it reads the lab MySQL through the fork's ORM as the SELECT-only user, every fork model narrowed
to the lab columns whose value is the fork's; dataset rows come from the caller, document metadata and store reads
through the gateway. The W2a step-0 driver (harness/w2a_step0.py) calls `AnswerWorker` and `run_turn` in-process.
"""
import asyncio
from contextlib import contextmanager, nullcontext
from copy import deepcopy
import gc
import hashlib
import importlib
import importlib.util
import inspect
import json
import logging
import math
import os
from pathlib import Path
import re
import resource
import sys
import threading
import time
from types import SimpleNamespace
from typing import Any

from canonical import BoundaryError, SideEffectDenied, fields, identifier
import canonical_index as ci
import canonical_query as cq

PROTOCOL = "fork-answer.v1"
DATABASE_FIELDS = ("host", "port", "name", "user", "max_connections")
# The lab keeps these fork columns in another table (internal/entity/fork_profile.go): the lab column holds Go's
# upstream value, so the fork model must never read it (w0_design_v3.md §0.1).
RELOCATED_COLUMNS = (("knowledgebase", "parser_config"), ("document", "parser_config"))
# Fork tables upstream Go dropped from the shared schema (v1.0.0-rc2 `dropModelGroupTables`, D14). No fork module
# outside their own services reads them; every column of their models is masked (column access raises
# SideEffectDenied; a whole-model query that names no column reaches the database and fails there).
DROPPED_TABLES = ("tenant_model_group", "tenant_model_group_mapping")
SCHEMA_SQL = "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = %s"
# The answer path's modules besides the retrieval core (w0_design_v3.md §2.3 step 6).
ANSWER_MODULES = (("dialog_service", "api.db.services.dialog_service"),
                  ("conversation_service", "api.db.services.conversation_service"),
                  ("vision_pipeline", "api.db.services.vision_pipeline"),
                  ("user_service", "api.db.services.user_service"))
GENERATION_PARAMS = "api/apps/restful_apis/_generation_params.py"
# Model types that may use a cloud endpoint (https); every other model is a lab-local http endpoint (§2.3 step 8).
# "vision" is a chat model row with the vision bit, which the answer path resolves as LLMType.VISION (P-XLANG U1b).
HTTPS_MODEL_TYPES = ("chat", "image2text", "vision")
START_FIELDS = ("type", "gateway_url", "allow", "settings", "database")
ANSWER_FIELDS = ("type", "request_id", "token", "chat_id", "session_id", "message_id", "tenant_ids", "kbs",
                 "conversation", "request", "tenant_defaults", "dialog_columns")
# The dialog columns Go's refusals read (forkRoute, forkRefusals). Go sends their text from the read it checked
# (`dialog_columns`); run_turn sets them on the dialog it loads, decoded as the fork's model decodes a row.
DIALOG_COLUMNS = ("prompt_config", "llm_setting", "meta_data_filter", "kb_ids")
# The fork Tenant model's default-model columns (db_models.py Tenant) that upstream Go v1.0.0-rc3 moved from the tenant
# row to the tenant's owner user_tenant row (migrateTenantDefaultModels, D15 option A). Go sends the dialog tenant's
# owner-row values in the answer frame (`tenant_defaults`); TenantDefaultColumn answers them for that tenant only.
TENANT_DEFAULT_COLUMNS = ("llm_id", "tenant_llm_id", "embd_id", "tenant_embd_id", "asr_id", "tenant_asr_id",
                          "img2txt_id", "tenant_img2txt_id", "rerank_id", "tenant_rerank_id", "tts_id",
                          "tenant_tts_id", "ocr_id", "tenant_ocr_id")
TENANT_DEFAULTS_FIELDS = ("tenant_id", "values")
# The narrowing's code (MaskedColumn): Go names the column from the boundary frame's detail.
SCHEMA_DIVERGENT = re.compile(r"schema_divergent:([a-z_]+\.[a-z_]+)")
# fork-answer.v1 event frames: the inbound frame limit; terminal frames: canonical.MAX_OUTPUT (encode_frame).
MAX_EVENT = cq.MAX_FRAME


# ---------------------------------------------------------------- start
def read_database(database):
    """The start frame's database object (§2.2): where the SELECT-only user connects. No password travels."""
    fields(database, DATABASE_FIELDS)
    if not isinstance(database["host"], str) or not cq.HOST.fullmatch(database["host"]):
        raise BoundaryError("database")
    if type(database["port"]) is not int or not 1 <= database["port"] <= 65535:
        raise BoundaryError("database")
    for key in ("name", "user"):
        identifier(database[key])
    if type(database["max_connections"]) is not int or not 1 <= database["max_connections"] <= 64:
        raise BoundaryError("database")
    return dict(database)


def read_answer_start(frame):
    """The start frame's shape (w2b_design.md §4.1): the four raw keys, which AnswerWorker validates itself."""
    fields(frame, START_FIELDS)
    if frame["type"] != "start":
        raise BoundaryError("start_frame")
    return {key: frame[key] for key in START_FIELDS if key != "type"}


def read_database_password():
    """The SELECT-only user's password, read once before ready (canonical_bootstrap.ANSWER_READS)."""
    from canonical_bootstrap import ANSWER_DB_PASSWORD
    password = ci._secret(str(ANSWER_DB_PASSWORD), "database_password")
    if not password:
        raise BoundaryError("database_password")
    return password


def symbol_map_provenance():
    """The operator symbol maps isolate("answer") admitted: name and sha256 (D13 observable)."""
    from canonical_bootstrap import SYMBOL_MAPS
    import canonical_bootstrap as bootstrap
    out = []
    for path in sorted(p for p in bootstrap._MODE_READS if p.parent == SYMBOL_MAPS.resolve()):
        with open(path, "rb") as stream:
            out.append({"name": path.name, "sha256": hashlib.sha256(stream.read()).hexdigest()})
    return out


# ---------------------------------------------------------------- narrowing (§2.3 step 4)
class MaskedColumn:
    """A fork model field whose lab column is absent or holds another value. A data descriptor (get and set), so
    class access (query filters, hasattr), instance reads, constructor kwargs and assignments all raise."""

    def __init__(self, table, column):
        self.code = "schema_divergent:%s.%s" % (table, column)

    def __get__(self, instance, owner=None):
        raise SideEffectDenied(self.code)

    def __set__(self, instance, value):
        raise SideEffectDenied(self.code)


class TenantDefaultColumn(MaskedColumn):
    """A masked tenant default-model column (TENANT_DEFAULT_COLUMNS) answered from the turn's `tenant_defaults`: an
    instance read of the row whose id is the turn's tenant returns its value (an absent value is NULL, as a tenant
    without that default). Class access, any other row, a read outside a turn and every write raise as a
    MaskedColumn does."""

    def __init__(self, table, column):
        super().__init__(table, column)
        self.column = column

    def __get__(self, instance, owner=None):
        current = _TURN_TENANT_DEFAULTS
        if instance is None or current is None or instance.__data__.get("id") != current["tenant_id"]:
            raise SideEffectDenied(self.code)
        return current["values"].get(self.column)


# The current turn's tenant_defaults (one turn at a time per worker); None outside a turn.
_TURN_TENANT_DEFAULTS = None


@contextmanager
def turn_tenant_defaults(defaults):
    """The turn's tenant_defaults for TenantDefaultColumn, cleared when the turn (and its drain) ends."""
    global _TURN_TENANT_DEFAULTS
    _TURN_TENANT_DEFAULTS = defaults
    try:
        yield
    finally:
        _TURN_TENANT_DEFAULTS = None


def fork_models(db_models):
    """Every concrete fork model (a DataBaseModel subclass defined in db_models)."""
    base = db_models.DataBaseModel
    return sorted((value for value in vars(db_models).values()
                   if isinstance(value, type) and issubclass(value, base) and value is not base),
                  key=lambda model: model._meta.table_name)


def narrow_models(models, lab_columns):
    """Mask, per fork model, its absent columns and the relocated ones. Returns {table: [masked columns]}.

    `lab_columns` maps table -> set of columns. A fork table the lab lacks (other than a DROPPED_TABLES one), a
    relocated entry that names no fork field, or a dropped entry that names no fork model, fails start-up with
    BoundaryError("schema_unclassified"). A DROPPED_TABLES model is masked whole."""
    by_table = {model._meta.table_name: model for model in models}
    for table, column in RELOCATED_COLUMNS:
        model = by_table.get(table)
        if model is None or column not in {field.column_name for field in model._meta.sorted_fields}:
            raise BoundaryError("schema_unclassified")
    if any(table not in by_table for table in DROPPED_TABLES):
        raise BoundaryError("schema_unclassified")
    if any(table not in lab_columns and table not in DROPPED_TABLES for table in by_table):
        raise BoundaryError("schema_unclassified")
    masked = {}
    for table, model in by_table.items():
        relocated = {column for name, column in RELOCATED_COLUMNS if name == table}
        columns = {field.column_name: field for field in model._meta.sorted_fields}
        present = set() if table in DROPPED_TABLES else lab_columns[table]
        hidden = sorted((set(columns) - present) | relocated)
        for column in hidden:
            field = columns[column]
            model._meta.remove_field(field.name)
            masked_type = TenantDefaultColumn if table == "tenant" and column in TENANT_DEFAULT_COLUMNS else MaskedColumn
            setattr(model, field.name, masked_type(table, column))
        if hidden:
            masked[table] = hidden
    return masked


def lab_schema(db, name):
    """information_schema.columns of the lab database: table -> set of columns."""
    out: dict[str, set[str]] = {}
    for table, column in db.execute_sql(SCHEMA_SQL, (name,)).fetchall():
        out.setdefault(table, set()).add(column)
    return out


# ---------------------------------------------------------------- endpoint check (§2.3 step 8)
def model_endpoint(config, allow):
    """The resolved config's host:port when its scheme fits the model type and the pair is allowed; else
    SideEffectDenied("model_endpoint"), which no fork `except Exception` swallows (unlike BoundaryError)."""
    model_type = config.get("model_type") if isinstance(config, dict) else None
    model_type = getattr(model_type, "value", model_type)
    schemes = ("http", "https") if model_type in HTTPS_MODEL_TYPES else ("http",)
    try:
        pair = ci._model_endpoint(config, schemes)
    except (BoundaryError, KeyError, TypeError, ValueError):
        raise SideEffectDenied("model_endpoint") from None
    if pair not in allow:
        raise SideEffectDenied("model_endpoint")
    return pair


def stub_rewrite(base_url, stub_url, key="w2a-step0-stub"):
    """Step 0 only (w2a_design.md "Step 0 harness" item 2): a config whose api_base is `base_url` (the TCM chat
    instance's) gets the loopback stub as api_base and a dummy key; every other field stays the resolved one."""
    def rewrite(config):
        if not isinstance(config, dict) or config.get("api_base") != base_url:
            return config
        out = {name: value for name, value in config.items() if name != "api_key_payload"}
        out.update(api_base=stub_url, api_key=key)
        return out
    return rewrite


def install_endpoint_check(tenant_llm_service, allow, rewrite=None):
    """Every model construction (LLMBundle → LLM4Tenant → TenantLLMService.model_instance, and its direct callers)
    passes the check; `rewrite` (step 0 only) runs first, so the check sees the rewritten config."""
    original = inspect.getattr_static(tenant_llm_service, "model_instance").__func__

    def checked(cls, model_config, *args, **kwargs):
        config = rewrite(model_config) if rewrite is not None else model_config
        model_endpoint(config, allow)
        return original(cls, config, *args, **kwargs)

    tenant_llm_service.model_instance = classmethod(checked)


# ---------------------------------------------------------------- loader (§2.3)
def _origin(module, vendor):
    if not module.__file__ or not Path(module.__file__).resolve().is_relative_to(vendor):
        raise BoundaryError("executor_origin")
    return module


def load_answer_modules(database, password, allow, rewrite=None, sql_observer=None):
    """Loader steps 1-9 in order. Returns the modules, the masked set and the provenance.

    `sql_observer(sql, params)` (step-0 recorder) sees every statement the worker's ORM runs, from the schema
    SELECT on; it records, it never denies."""
    from lab_imports import activate, BASE, VENDOR
    from canonical_bootstrap import QUERY_MODULES
    # 1. contained imports; common.settings only.
    activate(resource_base="/lab-assets")
    manifest_bytes = (BASE / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    os.chdir(VENDOR)
    sys.argv = ["canonical"]
    if "api.db.db_models" in sys.modules:
        raise BoundaryError("loader_order")
    settings: Any = _origin(importlib.import_module("common.settings"), VENDOR)
    # 2. the database the pool connects to (db_models builds the pool from it at import).
    settings.DATABASE_TYPE = "mysql"
    settings.DATABASE = {"name": database["name"], "user": database["user"], "password": password,
                         "host": database["host"], "port": database["port"],
                         "max_connections": database["max_connections"]}
    expected_database = dict(settings.DATABASE)
    # 3. the model catalogue, as init_settings reads it (common/settings.py:352-357), never init_settings().
    from common.file_utils import get_project_base_directory
    with open(os.path.join(get_project_base_directory(), "conf", "llm_factories.json"), "r") as stream:
        settings.FACTORY_LLM_INFOS = json.load(stream)["factory_llm_infos"]
    # 4. the pool, its identity, then the schema check and the narrowing.
    db_models: Any = _origin(importlib.import_module("api.db.db_models"), VENDOR)
    db = db_models.DB
    if db.database != database["name"] or db.connect_params.get("host") != database["host"] \
            or db.connect_params.get("user") != database["user"] or db.connect_params.get("port") != database["port"]:
        raise BoundaryError("database_identity")
    if sql_observer is not None:
        execute = db.execute_sql

        def observed(sql, params=None, *args, **kwargs):
            sql_observer(sql, params)
            return execute(sql, params, *args, **kwargs)
        db.execute_sql = observed
    masked = narrow_models(fork_models(db_models), lab_schema(db, database["name"]))
    # 6. the retrieval core and the answer path, with origin checks; the route helpers by file path.
    modules: dict[str, Any] = {"db_models": db_models}
    for key, name in QUERY_MODULES + ANSWER_MODULES:
        modules[key] = _origin(importlib.import_module(name), VENDOR)
    spec = importlib.util.spec_from_file_location("canonical_answer_generation_params", VENDOR / GENERATION_PARAMS)
    if spec is None or spec.loader is None:
        raise BoundaryError("executor_origin")
    generation = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generation)
    modules["generation_params"] = generation
    if any(name == "api.apps" or name.startswith("api.apps.") for name in sys.modules):
        raise BoundaryError("api_apps_imported")
    if settings.DATABASE != expected_database:
        raise BoundaryError("database_identity")
    # 8. the endpoint check on every model construction.
    install_endpoint_check(modules["tenant_llm_service"].TenantLLMService, allow, rewrite)
    # 9. RC-21.
    recorder = cq.RerankFallbackRecorder((VENDOR / "rag/nlp/search.py").resolve())
    logging.getLogger().addHandler(recorder)
    modules["rerank_fallback"] = recorder
    modules["masked"] = masked
    modules["provenance"] = dict(fork_commit=manifest["source_head"],
                                 manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
                                 symbol_maps=symbol_map_provenance())
    return modules


class AnswerWorker:
    """One answer worker: the loaded fork, its adapters (step 7) and the gateway-routed store connection."""

    def __init__(self, start, rewrite=None, sql_observer=None):
        """`start` = {"gateway_url", "allow", "settings", "database"}: the query start frame's fields plus
        `database` (§3.1). The database endpoint must be admitted (canonical_bootstrap.allow_database)."""
        fields(start, ("gateway_url", "allow", "settings", "database"))
        database = read_database(start["database"])
        query_start = cq.read_start({"type": "start", "gateway_url": start["gateway_url"], "allow": start["allow"],
                                     "settings": start["settings"]})
        self.allow = set(query_start["allow"])
        password = read_database_password()
        self.modules = load_answer_modules(database, password, self.allow, rewrite, sql_observer)
        # 7. adapters: kb rows from the caller; everything else on the narrowed ORM or the gateway.
        transport = cq.make_transport()
        conn = ci.qdrant_connection(query_start["gateway_url"], transport=transport)
        reads = cq.GatewayReads(query_start["gateway_url"], transport)
        cq.install_kb_adapters(self.modules["knowledgebase_service"].KnowledgebaseService)
        cq.configure(self.modules["settings"], self.modules["search"], conn, cq.ObjectReader(reads),
                     query_start["qdrant"])
        # DocMetadataService.get_document_metadata_or_raise reads settings.docStoreConn (S26, S27 through the gateway).
        self.modules["settings"].docStoreConn = conn
        if self.modules["redis_conn"].REDIS_CONN.is_alive():
            raise BoundaryError("redis_reachable")

    def handle(self, frame, loop, out_fd, err_fd):
        """One answer frame -> its events and exactly one terminal frame (w2b_design.md §4.2-§4.4). A frame that is
        not an answer with a valid request_id is a protocol error (BoundaryError to main: fatal, exit 1). A retiring
        turn ends the process with exit 0 after its terminal frame."""
        if frame.get("type") != "answer":
            raise BoundaryError("frame_type")
        identifier(frame.get("request_id"))
        frames = Frames(frame["request_id"], out_fd, err_fd)
        try:
            turn, binding = read_answer(frame)
        except BoundaryError as error:
            frames.terminal("boundary", _boundary_values(error), False)
            return
        except Exception:
            frames.terminal("boundary", {"code": "request_invalid"}, False)
            return
        # run_turn resets the recorder at its start; the records are taken after the drain.
        recorder = self.modules["rerank_fallback"]
        stream = stream_mode(turn["request"])
        fallback = []
        with binding, turn_tenant_defaults(turn["tenant_defaults"]), TurnTasks(loop) as tasks:
            turn_task = loop.create_task(run_turn(self.modules, turn, frames.event, frames.reporting))
            try:
                result = loop.run_until_complete(turn_task)
            except TurnError as error:
                if error.phase == "generate" and stream:
                    values = {"phase": "generate", "data": stream_error_body(error.error), "http_status": None,
                              "persist": error.persist}
                else:
                    body, status = error_body(error.error)
                    values = {"phase": error.phase, "data": body, "http_status": status, "persist": None}
                kind, retire = "error", error.phase == "generate"
            except SetupAnswer as error:
                kind, values, retire = "error", {"phase": "setup", "data": error.body, "http_status": 200,
                                                 "persist": None}, False
            except BoundaryError as error:
                # Only run_turn's own checks before its first await raise it bare (inside, the route wraps every
                # Exception in TurnError).
                kind, values, retire = "boundary", _boundary_values(error), False
            except Exception as error:
                # run_turn's lines before its `try` (pop_generation_config, ...): the route lets them escape
                # (chat_api.py:1722, before the try at :1724) and the app's errorhandler answers them with
                # server_error_response (api/apps/__init__.py:70); nothing ran yet.
                body, status = error_body(error)
                kind, values, retire = "error", {"phase": "setup", "data": body, "http_status": status,
                                                 "persist": None}, False
            except cq.GatewayRefused:
                kind, values, retire = "refused", {}, True
            except (KeyboardInterrupt, SystemExit):
                raise
            except BaseException as error:
                # SideEffectDenied from the route or a failed event encode; any other BaseException the fork raises.
                kind, values, retire = "boundary", _boundary_values(error), True
            else:
                kind, values, retire = "final", {"data": result["data"], "persist": result["persist"]}, False
                fallback = result["rerank_fallback"]
            if kind in ("final", "error"):
                values["rerank_fallback"] = fallback + recorder.take()
            if not retire:
                # inv-199a: the values as of now, which Go answers from when the drain outlives its bound; the
                # drain's own fallback records join the terminal only.
                frames.draining(kind, values)
                tasks.begin_drain()
                drain(loop)
                retire = tasks.unclean(turn_task)
                if kind in ("final", "error"):
                    values["rerank_fallback"] = values["rerank_fallback"] + recorder.take()
        code = frames.terminal(kind, values, retire)
        if retire:
            try:
                os.write(err_fd, ("canonical-answer: retired %s\n" % code).encode())
            except OSError:
                pass
            # No interpreter shutdown: concurrent.futures would join a sibling thread still inside a gateway call.
            os._exit(0)


# ---------------------------------------------------------------- the request binding
class AnswerBinding(cq.Binding):
    """The turn being served, as canonical_query.current() returns it to the shared adapters (no model frame)."""

    def __init__(self, token, tenant_ids, kbs):
        # Not the query frame's constructor: an answer turn carries no models.
        self.token = token
        self.tenant_ids = list(tenant_ids)
        self.models = None
        self.rows = {kb["id"]: cq.KbRow(kb) for kb in kbs}


class bound:
    """Bind one turn's token and kb rows around its run (canonical_query.current())."""

    def __init__(self, token, tenant_ids, kbs):
        if not isinstance(token, str) or not cq.TOKEN.fullmatch(token):
            raise BoundaryError("token")
        tenants = list(tenant_ids)
        if not tenants or tenants != sorted(set(tenants)):
            raise BoundaryError("tenant_ids")
        cq.read_kbs(kbs, tenants)
        self.binding = AnswerBinding(token, tenants, kbs)

    def __enter__(self):
        if cq._BOUND["current"] is not None:
            raise SideEffectDenied("answer_rebound")
        cq._BOUND["current"] = self.binding
        return self.binding

    def __exit__(self, *exc):
        cq._BOUND["current"] = None
        return False


# ---------------------------------------------------------------- the route copy (§3.3)
def _get_bool_request_flag(req, *names, default=False):
    """Reviewed copy of chat_api.py:476-484 (the route module cannot be imported: api.apps)."""
    for name in names:
        if name not in req:
            continue
        value = req.pop(name)
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    return default


def _sanitize_json_floats(obj):
    """Reviewed copy of chat_api.py:68-97: NaN/Infinity become None."""
    try:
        if math.isnan(obj) or math.isinf(obj):
            return None
    except TypeError:
        pass
    if isinstance(obj, dict):
        return {k: _sanitize_json_floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json_floats(v) for v in obj]
    if isinstance(obj, tuple):
        return tuple(_sanitize_json_floats(v) for v in obj)
    return obj


def _sse_keepalive_interval():
    """chat_api.py:110 (_SSE_KEEPALIVE_INTERVAL_SECONDS), read when a turn needs it: the route reads it at import,
    the worker after isolate() has set its environment."""
    return float(os.environ.get("SSE_KEEPALIVE_INTERVAL_SECONDS", "15"))


def _default_sse_idle_timeout(llm_setting=None):
    """Reviewed copy of chat_api.py:111-141: the longest a live stream producer may stay silent, one unit of
    silent work (a provider attempt or a grounding request) plus one keepalive interval; 0 when the dialog's
    grounding timeout is unbounded."""
    from rag.utils.vision_rag import vision_grounding_request_timeout_seconds

    grounding_timeout = vision_grounding_request_timeout_seconds(llm_setting)
    if grounding_timeout is None:
        return 0.0
    try:
        chat_timeout = float(os.environ.get("LLM_TIMEOUT_SECONDS", "600") or 600)
    except ValueError:
        chat_timeout = 600.0
    return max(chat_timeout, grounding_timeout) + _sse_keepalive_interval()


def _sse_idle_timeout_for(llm_setting):
    """Reviewed copy of chat_api.py:144-148: the operator override wins."""
    if os.environ.get("SSE_IDLE_TIMEOUT_SECONDS"):
        return float(os.environ["SSE_IDLE_TIMEOUT_SECONDS"])
    return _default_sse_idle_timeout(llm_setting)


# chat_api.py:160 (_LIVENESS_REPORT_MIN_INTERVAL_SECONDS): an `alive` frame at most this often.
ALIVE_MIN_INTERVAL = 1.0


class TurnError(Exception):
    """An exception of the route copy, with its phase (§3.4): "setup" before the first async_chat / rag_agent
    iteration, "generate" after. `persist` is the shadow state the fork's stream `finally` would save."""

    def __init__(self, phase, error, persist):
        super().__init__(phase)
        self.phase = phase
        self.error = error
        self.persist = persist


class SetupAnswer(Exception):
    """The route's own answer during setup without an exception: `body` is what it returns (chat_api.py:1737-1738,
    "Chat not found!" through get_data_error_result), HTTP 200."""

    def __init__(self, body):
        super().__init__(body.get("message"))
        self.body = body


def shadow_conversation(conversation):
    """The stored session as Go sends it (§3.2), as the route's `conv`; never the narrowed ORM row."""
    fields(conversation, ("id", "dialog_id", "name", "user_id", "message", "reference"))
    if not isinstance(conversation["message"], list) or not isinstance(conversation["reference"], list):
        raise BoundaryError("conversation")
    return SimpleNamespace(id=conversation["id"], dialog_id=conversation["dialog_id"], name=conversation["name"],
                           user_id=conversation["user_id"], message=deepcopy(conversation["message"]),
                           reference=deepcopy(conversation["reference"]))


def persist_of(conv):
    """The assistant message and the reference the fork would save, or None without an assistant message."""
    if not conv.message or conv.message[-1].get("role") != "assistant":
        return None
    return {"message": deepcopy(conv.message[-1]), "reference": deepcopy(conv.reference[-1]) if conv.reference else None}


async def run_turn(modules, turn, emit, reporting=None):
    """One turn: the lines of session_completion (chat_api.py:1698-1926) §3.3 lists, in the fork's order; its digest
    is pinned (test_canonical_answer.RouteCopyDriftTests).

    `turn` = {"chat_id", "session_id", "message_id", "conversation", "request", "dialog_columns"};
    `conversation.message` already ends with the question Go stored; `dialog_columns` replaces those columns of the
    loaded dialog (apply_dialog_columns). `emit(data)` receives each stream payload's `data`; `reporting(llm_setting)`,
    when given, is the context a stream turn's generation runs in (Frames.reporting). Returns
    {"data": <non-stream answer | None>, "persist": …, "rerank_fallback": [...]}; raises TurnError, SetupAnswer (the
    route's "Chat not found!" answer) and, before its first await, BoundaryError for the shapes Go refuses."""
    dialog_service = modules["dialog_service"]
    structure_answer = modules["conversation_service"].structure_answer
    generation = modules["generation_params"]
    from common.misc_utils import thread_pool_exec
    recorder = modules["rerank_fallback"]
    recorder.reset()
    req = deepcopy(turn["request"])
    if not isinstance(req, dict):
        raise BoundaryError("request")
    # RC-258 (invariant 260): the route refuses a client's tools first; Go refuses the same keys (chat_fork.go).
    from api.utils.chat_request_refusals import refused_client_chat_keys
    if refused_client_chat_keys(req):
        raise BoundaryError("client_tools")
    pass_all = _get_bool_request_flag(req, "pass_all_history_messages", "pass_all_history", default=False)
    store = _get_bool_request_flag(req, "store_history_messages", "store_history", default=True)
    # Go refuses both shapes before any write (§6); the worker never serves them.
    if pass_all:
        raise BoundaryError("pass_all_history")
    if not store:
        raise BoundaryError("no_store_history")
    message_id = turn["message_id"]
    chat_id = turn["chat_id"]
    session_id = turn["session_id"]
    req.pop("chat_id", "")
    if not req.pop("session_id", ""):
        req.pop("conversation_id", "")
    if req.pop("llm_id", ""):
        raise BoundaryError("chat_model_override")
    chat_model_config = generation.pop_generation_config(req)
    conv = shadow_conversation(turn["conversation"])
    if conv.id != session_id or conv.dialog_id != chat_id:
        raise BoundaryError("conversation")
    try:
        found: Any = await thread_pool_exec(dialog_service.DialogService.get_by_id, chat_id)
        e, dia = found
        if not e:
            raise SetupAnswer(get_data_error_result(message="Chat not found!"))
        # Lab line (RC-250): the columns Go's refusals read are the ones it checked, from the frame.
        apply_dialog_columns(modules["db_models"].Dialog, dia, turn["dialog_columns"])
        # store, not pass_all (chat_api.py:1749-1762), on the stored history that already holds the question.
        msg = []
        for m in conv.message:
            if m["role"] == "system":
                continue
            if m["role"] == "assistant" and not msg:
                continue
            msg.append(m)
        req.pop("messages", None)
        req.pop("question", None)
        conv.reference = [r for r in conv.reference if r]
        prev_reference = conv.reference[-1] if conv.reference else None
        conv.reference.append({"chunks": [], "doc_aggs": []})
        if "prior_reference" not in req and prev_reference:
            req["prior_reference"] = prev_reference
        if not dia.llm_id:
            logging.info("empty chat_model_id in req, use default chat model.")
            _, tenant_info = modules["user_service"].TenantService.get_by_id(dia.tenant_id)
            if not tenant_info or not tenant_info.llm_id:
                raise LookupError("No default chat model for tenant.")
            dia.llm_id = tenant_info.llm_id
        generation.merge_generation_config(dia, chat_model_config)
        legacy = _get_bool_request_flag(req, "legacy", default=False)
        stream_mode = req.pop("stream", True)
    except SetupAnswer:
        raise
    except Exception as error:
        raise TurnError("setup", error, None) from error

    def format_answer(ans):
        formatted = structure_answer(conv, ans, message_id, session_id)
        if chat_id:
            formatted["chat_id"] = chat_id
        return formatted

    def out(chunk):
        payload: Any = _sanitize_json_floats({"code": 0, "message": "", "data": chunk})
        emit(payload["data"])

    if stream_mode:
        # Lab lines (inv-199a): the fork's stream producer runs under the dialog's silence bound and reports
        # liveness (chat_api.py:1878, :1909); `reporting` writes the bound frame and installs the turn's reporter.
        with reporting(dia.llm_setting) if reporting is not None else nullcontext():
            try:
                if legacy:
                    legacy_answer = ""
                    final_answer = None
                    async for ans in dialog_service.async_chat(dia, msg, True, session_id=session_id, **req):
                        ans = format_answer(ans)
                        if ans.get("final"):
                            final_answer = ans
                            continue
                        if ans.get("start_to_think"):
                            legacy_answer += "<think>"
                            legacy_chunk = {**ans, "answer": legacy_answer}
                            legacy_chunk.pop("start_to_think", None)
                            legacy_chunk.pop("end_to_think", None)
                            out(legacy_chunk)
                            continue
                        if ans.get("end_to_think"):
                            legacy_answer += "</think>"
                            legacy_chunk = {**ans, "answer": legacy_answer}
                            legacy_chunk.pop("start_to_think", None)
                            legacy_chunk.pop("end_to_think", None)
                            out(legacy_chunk)
                            continue
                        delta = ans.get("answer") or ""
                        if not delta:
                            continue
                        legacy_answer += delta
                        legacy_chunk = {**ans, "answer": legacy_answer}
                        legacy_chunk.pop("start_to_think", None)
                        legacy_chunk.pop("end_to_think", None)
                        out(legacy_chunk)
                    if final_answer is not None:
                        visible = dialog_service._extract_visible_answer(final_answer.get("answer") or legacy_answer)
                        final_chunk = {**final_answer, "answer": visible}
                        final_chunk.pop("start_to_think", None)
                        final_chunk.pop("end_to_think", None)
                        out(final_chunk)
                else:
                    async for ans in dialog_service.async_chat(dia, msg, True, session_id=session_id, **req):
                        if ans.get("final"):
                            ans["answer"] = dialog_service._extract_visible_answer(ans.get("answer", ""))
                        out(format_answer(ans))
            except Exception as error:
                raise TurnError("generate", error, persist_of(conv)) from error
        return {"data": None, "persist": persist_of(conv), "rerank_fallback": recorder.take()}
    answer = None
    try:
        async for ans in dialog_service.rag_agent(dia, msg, False, session_id=session_id, **req):
            answer = format_answer(ans)
            break
    except Exception as error:
        raise TurnError("generate", error, None) from error
    return {"data": _sanitize_json_floats(answer), "persist": persist_of(conv) if answer is not None else None,
            "rerank_fallback": recorder.take()}


def run_turn_sync(modules, turn, emit, loop=None):
    """run_turn on the worker's event loop (one turn at a time)."""
    loop = loop or asyncio.new_event_loop()
    with turn_tenant_defaults(turn.get("tenant_defaults")):
        return loop.run_until_complete(run_turn(modules, turn, emit))


# ---------------------------------------------------------------- the route's error bodies (w2b_design.md §4.5)
# RetCode values (common/constants.py:45-58), as plain ints: the body travels as JSON.
RET_EXCEPTION_ERROR = 100
RET_DATA_ERROR = 102
RET_UNAUTHORIZED = 401


def get_json_result(code=0, message="success", data=None):
    """Reviewed copy of api/utils/api_utils.py:255-257 (the body; _safe_jsonify is plain jsonify, :57-60)."""
    return {"code": code, "message": message, "data": data}


def get_error_data_result(message="Sorry! Data missing!", code=RET_DATA_ERROR):
    """Reviewed copy of api/utils/api_utils.py:410-421: no `data` key."""
    result_dict = {"code": code, "message": message}
    response = {}
    for key, value in result_dict.items():
        if value is None and key != "code":
            continue
        response[key] = value
    return response


def get_data_error_result(code=RET_DATA_ERROR, message="Sorry! Data missing!"):
    """Reviewed copy of api/utils/api_utils.py:123-135 (its log line dropped: the worker's logs go nowhere)."""
    result_dict = {"code": code, "message": message}
    response = {}
    for key, value in result_dict.items():
        if value is None and key != "code":
            continue
        response[key] = value
    return response


def _rendered(render, error):
    """str(e) / repr(e), or "<unrepresentable>" when it raises (as canonical_query.error_frame)."""
    try:
        return render(error)
    except Exception:
        return "<unrepresentable>"


def error_body(e):
    """Reviewed copy of api/utils/api_utils.py:138-155 (server_error_response): (body, HTTP status). Only a
    structured 401 is a session failure (inv-177): a message naming 401 or unauthorized, such as a model provider's
    credential error, answers code 100. Every branch but 401 answers HTTP 200."""
    if getattr(e, "code", None) == 401:
        return get_json_result(code=RET_UNAUTHORIZED, message="Unauthorized"), RET_UNAUTHORIZED

    if _rendered(repr, e).find("index_not_found_exception") >= 0:
        body = get_json_result(code=RET_EXCEPTION_ERROR, message="No chunk found, please upload file and parse it.")
        return body, 200

    if "not_found" in _rendered(str, e):
        return get_error_data_result(message="No chunk found! Check the chunk status please!"), 200

    return get_json_result(code=RET_EXCEPTION_ERROR, message=_rendered(repr, e)), 200


def stream_error_body(e):
    """The stream generator's error payload (chat_api.py:1888-1892)."""
    text = _rendered(str, e)
    return {"code": 500, "message": text, "data": {"answer": "**ERROR**: " + text, "reference": []}}


def answer_boundary(error):
    """(code, detail): `schema_divergent:<table>.<column>` names its column in `detail`; every other code has none."""
    match = SCHEMA_DIVERGENT.fullmatch(_rendered(str, error))
    if match:
        return "schema_divergent", match.group(1)
    return cq.boundary_code(error), None


# ---------------------------------------------------------------- answer frames (w2b_design.md §4.2-§4.4)
def read_answer(frame):
    """Validate an answer frame's request (the caller has checked `type` and `request_id`). Returns the turn and its
    binding; a BoundaryError names what is wrong."""
    fields(frame, ANSWER_FIELDS)
    for key in ("chat_id", "session_id", "message_id"):
        identifier(frame[key])
    tenants = frame["tenant_ids"]
    if not isinstance(tenants, list) or not tenants:
        raise BoundaryError("tenant_ids")
    for tenant in tenants:
        identifier(tenant)
    binding = bound(frame["token"], tenants, frame["kbs"])
    conversation = shadow_conversation(frame["conversation"])
    if conversation.id != frame["session_id"] or conversation.dialog_id != frame["chat_id"]:
        raise BoundaryError("conversation")
    if not isinstance(frame["request"], dict):
        raise BoundaryError("request")
    turn = {key: frame[key] for key in ("chat_id", "session_id", "message_id", "conversation", "request")}
    turn["tenant_defaults"] = read_tenant_defaults(frame["tenant_defaults"])
    turn["dialog_columns"] = read_dialog_columns(frame["dialog_columns"])
    return turn, binding


def read_dialog_columns(columns):
    """The answer frame's `dialog_columns`: the text of each of DIALOG_COLUMNS as Go's dialog read returned it, a
    string or null (SQL NULL)."""
    fields(columns, DIALOG_COLUMNS)
    if any(value is not None and not isinstance(value, str) for value in columns.values()):
        raise BoundaryError("dialog_columns")
    return dict(columns)


def apply_dialog_columns(dialog_model, dia, columns):
    """Set each of DIALOG_COLUMNS on `dia` to its frame text decoded by the column's own field, as a row read
    decodes it (JSONField.python_value: empty or null gives the field's default value)."""
    for name in DIALOG_COLUMNS:
        setattr(dia, name, dialog_model._meta.fields[name].python_value(columns[name]))


def read_tenant_defaults(defaults):
    """The answer frame's `tenant_defaults`: the dialog tenant's id and its default-model values, each a string or
    null, keyed by TENANT_DEFAULT_COLUMNS (absent = null)."""
    fields(defaults, TENANT_DEFAULTS_FIELDS)
    identifier(defaults["tenant_id"])
    values = defaults["values"]
    if not isinstance(values, dict) or any(key not in TENANT_DEFAULT_COLUMNS for key in values) \
            or any(value is not None and not isinstance(value, str) for value in values.values()):
        raise BoundaryError("tenant_defaults")
    return {"tenant_id": defaults["tenant_id"], "values": dict(values)}


def stream_mode(request):
    """Whether the route streams: run_turn's `req.pop("stream", True)`, read by truth value."""
    return bool(request.get("stream", True))


class Frames:
    """One request's frame stream: seq counts written frames only; a failed write ends the worker (exit 1).

    A stream turn's reporter writes `alive` from the loop or a worker thread (inv-199a), so one lock covers the
    closed check, the throttle, the seq, the encode and the write of every frame. `closed` is set when `draining`
    or the terminal is written: a later report (a sibling or a thread that outlived the turn) writes nothing."""

    def __init__(self, request_id, out_fd, err_fd, clock=time.monotonic):
        self.request_id = request_id
        self.out_fd = out_fd
        self.err_fd = err_fd
        self.seq = 0
        self.lock = threading.Lock()
        self.closed = False
        self.clock = clock
        self.last_alive = float("-inf")

    def frame(self, frame_type, **values):
        return dict({"type": frame_type, "request_id": self.request_id, "seq": self.seq + 1}, **values)

    @contextmanager
    def reporting(self, llm_setting):
        """A stream turn's generation (the fork's detached producer): the `bound` frame with the dialog's silence
        bound, then this turn's liveness reporter around the generation."""
        from common.liveness import liveness_reporter
        idle = _sse_idle_timeout_for(llm_setting)
        # The fork's relay cuts only when 0 < idle_timeout <= silence: a negative, NaN or infinite bound never cuts.
        if not math.isfinite(idle) or idle < 0:
            idle = 0.0
        with self.lock:
            self.write(cq.encode_frame(self.frame("bound", idle_timeout=idle,
                                                  keepalive_interval=_sse_keepalive_interval())))
        with liveness_reporter(self.alive):
            yield

    def alive(self):
        """The turn's liveness reporter (common/liveness.py): an `alive` frame at most once per
        ALIVE_MIN_INTERVAL seconds. A report that finds the lock held is dropped: the holder is writing a frame
        itself, or is this thread (a finalizer that reports while a write is in progress)."""
        if not self.lock.acquire(blocking=False):
            return
        try:
            now = self.clock()
            if self.closed or now - self.last_alive < ALIVE_MIN_INTERVAL:
                return
            self.last_alive = now
            self.write(cq.encode_frame(self.frame("alive")))
        finally:
            self.lock.release()

    def draining(self, kind, values):
        """Before a non-retiring turn's drain: the terminal's kind and values as of now. A frame that does not
        encode becomes kind `boundary` with the encode code, as `terminal` downgrades. No report follows it."""
        with self.lock:
            self.closed = True
            try:
                blob = cq.encode_frame(self.frame("draining", kind=kind, **values))
            except BoundaryError as error:
                blob = cq.encode_frame(self.frame("draining", kind="boundary", code=cq.boundary_code(error)))
            self.write(blob)

    def write(self, blob):
        """Write one encoded frame; the caller holds the lock."""
        try:
            cq.write_frame(self.out_fd, blob)
        except OSError:
            # The parent is gone or the stream is broken, possibly mid-frame: no fatal frame can follow.
            try:
                os.write(self.err_fd, b"canonical-answer: frame_write\n")
            except OSError:
                pass
            os._exit(1)
        self.seq += 1

    def event(self, data):
        """run_turn's `emit`: one event frame now. A payload that does not encode, or is over the event limit,
        raises SideEffectDenied (a BaseException: no fork handler and no run_turn handler turns it into an answer)."""
        with self.lock:
            try:
                blob = cq.encode_frame(self.frame("event", data=data))
                if len(blob) - 4 > MAX_EVENT:
                    raise BoundaryError("output_limit")
            except BoundaryError as error:
                raise SideEffectDenied(cq.boundary_code(error)) from None
            self.write(blob)

    def terminal(self, kind, values, retire):
        """Write the one terminal frame; a frame that does not encode becomes `boundary` with the encode code,
        keeping the retire decision. Returns the code of the frame written."""
        with self.lock:
            self.closed = True
            try:
                blob = cq.encode_frame(self.frame(kind, **values, retire=retire))
                code = values.get("code", kind)
            except BoundaryError as error:
                code = cq.boundary_code(error)
                blob = cq.encode_frame(self.frame("boundary", code=code, retire=retire))
            self.write(blob)
            return code


def _boundary_values(error):
    code, detail = answer_boundary(error)
    return {"code": code} if detail is None else {"code": code, "detail": detail}


class TurnTasks:
    """Every task created on the loop while one turn runs (the loop's task factory, restored on exit): the turn's
    siblings, tasks they spawn, and the `aclose` tasks the async generator finalizer creates (loop.create_task)."""

    def __init__(self, loop):
        self.loop = loop
        self.tasks: list[asyncio.Task] = []
        self.previous = None
        self.drained: set[asyncio.Task] = set()
        self.drain_index: int | None = None

    def __enter__(self):
        self.previous = self.loop.get_task_factory()
        previous = self.previous

        def factory(loop, coro, **kwargs):
            task = previous(loop, coro, **kwargs) if previous is not None else asyncio.Task(coro, loop=loop, **kwargs)
            self.tasks.append(task)
            return task
        self.loop.set_task_factory(factory)
        return self

    def __exit__(self, *exc):
        self.loop.set_task_factory(self.previous)
        return False

    def begin_drain(self):
        """The turn has returned: every task still pending now, and every task created from now on (the finalizer's
        `aclose` tasks, tasks spawned while draining), is a drained task."""
        self.drained = {task for task in asyncio.all_tasks(self.loop) if not task.done()}
        self.drain_index = len(self.tasks)

    def unclean(self, turn):
        """Whether the turn retires after its drain (w2b_design.md §4.4): a task other than `turn` that ended in a
        BaseException that is not an Exception (a boundary crossed: SideEffectDenied, GatewayRefused, ...) whenever
        it ended, or a drained task that ended in any exception other than CancelledError. A child whose ordinary
        exception ended before the turn returned was the route's to await and handle. Reading exception() marks
        every outcome retrieved."""
        drained = self.drained | set(self.tasks[self.drain_index:] if self.drain_index is not None else ())
        unclean = False
        for task in set(self.tasks) | drained:
            if task is turn or not task.done() or task.cancelled():
                continue
            error = task.exception()
            if error is None or isinstance(error, asyncio.CancelledError):
                continue
            if not isinstance(error, Exception) or task in drained:
                unclean = True
        return unclean


def drain(loop):
    """Await every task left on the loop (the turn's siblings, tasks they spawn, a closed async generator's
    `aclose`), repeating until none remain. Outcomes are judged from TurnTasks."""
    # Async generators kept alive by reference cycles are finalized now, inside this turn's binding.
    gc.collect()
    while True:
        # The async generator finalizer schedules `create_task(agen.aclose())` with call_soon: one loop pass first.
        loop.run_until_complete(asyncio.sleep(0))
        pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
        if not pending:
            return
        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))


def _rss_bytes():
    for line in open("/proc/self/status", encoding="ascii"):
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) * 1024
    return 0


def main():
    from canonical import failure_code
    out_fd = os.dup(1)
    err_fd = os.dup(2)
    try:
        # Fork and native logs never reach the frame stream.
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), 1)
            os.dup2(sink.fileno(), 2)
        from canonical_bootstrap import allow_database, allow_endpoint, arm_input_deadline, executed, isolate
        # The start frame is read under the input deadline; isolate("answer") cancels it.
        arm_input_deadline()
        frame = cq.read_frame(0)
        if frame is None:
            raise BoundaryError("start_frame")
        start = read_answer_start(frame)
        database = read_database(start["database"])
        # Validated here for the endpoints to admit; AnswerWorker validates the raw keys again.
        allow = cq.read_start({"type": "start", "gateway_url": start["gateway_url"], "allow": start["allow"],
                               "settings": start["settings"]})["allow"]
        isolate("answer")
        for host, port in allow:
            allow_endpoint(host, port)
        allow_database(database["host"], database["port"])
        began = time.monotonic()
        worker = AnswerWorker(start)
        import_seconds = time.monotonic() - began
        rss = _rss_bytes()
        max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        cq.write_frame(out_fd, cq.encode_frame({
            "type": "ready", "protocol": PROTOCOL, "import_seconds": round(import_seconds, 3), "rss_bytes": rss,
            "max_rss_bytes": max_rss, "provenance": worker.modules["provenance"], "masked": worker.modules["masked"],
            "executed": executed()}))
        os.write(err_fd, ("canonical-answer: ready import_seconds=%.2f rss_mib=%d max_rss_mib=%d\n"
                          % (import_seconds, rss >> 20, max_rss >> 20)).encode())
        loop = asyncio.new_event_loop()
        while True:
            frame = cq.read_frame(0)
            if frame is None:
                return 0
            worker.handle(frame, loop, out_fd, err_fd)
    except SystemExit:
        raise
    except BaseException as error:
        # Never echo exception text: a fixed code, on the frame stream and on stderr.
        code = failure_code(error)
        try:
            cq.write_frame(out_fd, cq.encode_frame({"type": "fatal", "code": code}))
        except OSError:
            pass
        os.write(err_fd, ("canonical-answer: " + code + "\n").encode())
        return 1
    finally:
        os.close(out_fd)
        os.close(err_fd)


if __name__ == "__main__":
    sys.modules["canonical_answer"] = sys.modules[__name__]
    raise SystemExit(main())
