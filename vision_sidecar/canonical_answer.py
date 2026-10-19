"""Answer mode (fork-answer.v1), first slice: the loader and the turn runner.

Design: docs/develop/audits/vision_critical_path_20261018/w0_design_v3.md §2.1-2.3 (mode, database access, loader
steps 1-9), §3.3 (what the worker runs: a reviewed copy of the fork route `session_completion`), §7 (RC-21).
The worker runs the fork's chat code the way production runs it: it reads the lab MySQL through the fork's ORM as
the SELECT-only user, every fork model narrowed to the lab columns whose value is the fork's; dataset rows come
from the caller, document metadata and store reads through the gateway. Frames and transport are W2b; the W2a
step-0 driver (harness/w2a_step0.py) calls `AnswerWorker` and `run_turn` in-process.
"""
import asyncio
from copy import deepcopy
import hashlib
import importlib
import importlib.util
import inspect
import json
import logging
import math
import os
from pathlib import Path
import sys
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
SCHEMA_SQL = "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = %s"
# The answer path's modules besides the retrieval core (w0_design_v3.md §2.3 step 6).
ANSWER_MODULES = (("dialog_service", "api.db.services.dialog_service"),
                  ("conversation_service", "api.db.services.conversation_service"),
                  ("vision_pipeline", "api.db.services.vision_pipeline"),
                  ("user_service", "api.db.services.user_service"))
GENERATION_PARAMS = "api/apps/restful_apis/_generation_params.py"
# Model types that may use a cloud endpoint (https); every other model is a lab-local http endpoint (§2.3 step 8).
HTTPS_MODEL_TYPES = ("chat", "image2text")
# RC-21 (§7): the fork's own fallback WARNINGs in Dealer._rerank_candidates_post_fusion.
RERANK_FUNCTION = "_rerank_candidates_post_fusion"
RERANK_FALLBACKS = {
    "Post-fusion multimodal rerank failed (%s); falling back to RRF order. "
    "Downstream mode selection may differ from rerank-success runs because "
    "RRF top-N ordering is not cross-encoder calibrated. Fix the rerank "
    "endpoint to restore consistent mode selection.": "multimodal",
    "Post-fusion cross-encoder rerank failed (%s); falling back to RRF order.": "cross_encoder",
}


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


def fork_models(db_models):
    """Every concrete fork model (a DataBaseModel subclass defined in db_models)."""
    base = db_models.DataBaseModel
    return sorted((value for value in vars(db_models).values()
                   if isinstance(value, type) and issubclass(value, base) and value is not base),
                  key=lambda model: model._meta.table_name)


def narrow_models(models, lab_columns):
    """Mask, per fork model, its absent columns and the relocated ones. Returns {table: [masked columns]}.

    `lab_columns` maps table -> set of columns. A fork table the lab lacks, or a relocated entry that names no fork
    field, fails start-up with BoundaryError("schema_unclassified")."""
    by_table = {model._meta.table_name: model for model in models}
    for table, column in RELOCATED_COLUMNS:
        model = by_table.get(table)
        if model is None or column not in {field.column_name for field in model._meta.sorted_fields}:
            raise BoundaryError("schema_unclassified")
    if any(table not in lab_columns for table in by_table):
        raise BoundaryError("schema_unclassified")
    masked = {}
    for table, model in by_table.items():
        relocated = {column for name, column in RELOCATED_COLUMNS if name == table}
        columns = {field.column_name: field for field in model._meta.sorted_fields}
        hidden = sorted((set(columns) - lab_columns[table]) | relocated)
        for column in hidden:
            field = columns[column]
            model._meta.remove_field(field.name)
            setattr(model, field.name, MaskedColumn(table, column))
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


# ---------------------------------------------------------------- RC-21 recorder (§7)
class RerankFallbackRecorder(logging.Handler):
    """The fork's own post-fusion rerank fallback WARNING records, reset per request."""

    def __init__(self, search_file):
        super().__init__(logging.WARNING)
        self.search_file = str(search_file)
        self.records: list[dict] = []

    def emit(self, record):
        if record.pathname != self.search_file or record.funcName != RERANK_FUNCTION:
            return
        kind = RERANK_FALLBACKS.get(record.msg) if isinstance(record.msg, str) else None
        if kind is None:
            return
        args = record.args if isinstance(record.args, tuple) else (record.args,)
        self.records.append({"kind": kind, "error": str(args[0]) if args else ""})

    def reset(self):
        self.records = []

    def take(self):
        out, self.records = self.records, []
        return out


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
    recorder = RerankFallbackRecorder((VENDOR / "rag/nlp/search.py").resolve())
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
    """Reviewed copy of chat_api.py:422-430 (the route module cannot be imported: api.apps)."""
    for name in names:
        if name not in req:
            continue
        value = req.pop(name)
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)
    return default


def _sanitize_json_floats(obj):
    """Reviewed copy of chat_api.py:65-94: NaN/Infinity become None."""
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


class TurnError(Exception):
    """An exception of the route copy, with its phase (§3.4): "setup" before the first async_chat / rag_agent
    iteration, "generate" after. `persist` is the shadow state the fork's stream `finally` would save."""

    def __init__(self, phase, error, persist):
        super().__init__(phase)
        self.phase = phase
        self.error = error
        self.persist = persist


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


async def run_turn(modules, turn, emit):
    """One turn: the lines of session_completion (chat_api.py:1597-1815) §3.3 lists, in the fork's order; its digest
    is pinned (test_canonical_answer.RouteCopyDriftTests).

    `turn` = {"chat_id", "session_id", "message_id", "conversation", "request"}; `conversation.message` already
    ends with the question Go stored. `emit(data)` receives each stream payload's `data`. Returns
    {"data": <non-stream answer | None>, "persist": …, "rerank_fallback": [...]}; raises TurnError."""
    dialog_service = modules["dialog_service"]
    structure_answer = modules["conversation_service"].structure_answer
    generation = modules["generation_params"]
    from common.misc_utils import thread_pool_exec
    recorder = modules["rerank_fallback"]
    recorder.reset()
    req = deepcopy(turn["request"])
    if not isinstance(req, dict):
        raise BoundaryError("request")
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
            raise LookupError("Chat not found!")
        # store, not pass_all (chat_api.py:1648-1657), on the stored history that already holds the question.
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
    return loop.run_until_complete(run_turn(modules, turn, emit))
