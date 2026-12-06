"""Visual-graph mode `fork-vg.v1`: the fork's `TaskHandler._run_visual_graph` → `run_visual_graph_for_kb`,
unmodified, for one dataset, with its side effects replaced at the boundaries index mode already uses (design
`p5/vg_followup_design.md` V3, V8; unit plan D-e, U9). Durable mutations belong to the Go gateway; the fork's
build lease is answered from Go's lease context over the `vg-lease/*` routes."""
import copy
import json
import logging
import threading
from types import SimpleNamespace
from urllib.parse import urlsplit

import canonical_index as ci
from canonical import (MAX_INPUT, MAX_OUTPUT, BoundaryError, Closed, SideEffectDenied, _constant, _pairs, deny, fields,
                       finite_tree, generation_fields, identifier)

SCHEMA = "fork-vg.v1"
PROFILE = "fork-python-v1"
REQUEST_FIELDS = ("schema", "request_id", "scope", "profile", "task", "collection", "model_config",
                  "vision_model_config", "gateway_url", "settings")
# The TaskContext the fork's handler reads: the build row's id, the dataset, the language its tokenizer uses, and
# the dataset's parser_config, which `KnowledgebaseService.get_by_id` answers (task_handler.py:639-641).
TASK_FIELDS = ("id", "tenant_id", "kb_id", "task_type", "language", "kb_parser_config")
TASK_TYPE = "visual_graph"
STATUSES = ("ok", "error")
RESULT_FIELDS = {"schema", "status", "rows_by_family", "lease_lost", "image_encodes"}
MAX_ERROR = 4096
# The lease client's timeout (design R2-4): Go's IndexBudget (3 h 1 min, internal/ingestion/forkrun/sidecar.go:43)
# plus 5 min. `acquire` waits for the tenant CollectionLock inside the request (D-e).
LEASE_TIMEOUT = 3 * 60 * 60 + 60 + 5 * 60
ACQUIRE_REFUSALS = ("contended", "settings")

log = logging.getLogger("ragflow.canonical_vg")


def build_lock_key(kb_id):
    """The fork's build-lease key (rag/visual_graph.py:1778)."""
    return f"visual_graph_build:{kb_id}"


def _non_negative_int(config, key):
    """The fork's own parse of a `visual_graph_*` count (task_handler.py:644-651): max(0, int(v or 0)), 0 when
    unparsable."""
    try:
        return max(0, int(config.get(key, 0) or 0))
    except (TypeError, ValueError):
        return 0


def vision_needed(parser_config):
    """The handler's branch (task_handler.py:652): alignment or the 6b text-vision budget needs the dataset's vision
    retrieval model."""
    return _non_negative_int(parser_config, "visual_graph_align_k") > 0 \
        or _non_negative_int(parser_config, "visual_graph_text_vision_budget") > 0


def point_family(row):
    """The family of one visual-graph row: `entity:<entity_type_kwd>` or `relation:<important_kwd[0]>` (the fork's
    `relation_row_kind` reads the type from `important_kwd` first). The golden file and `rows_by_family` share it."""
    kind = str(row.get("knowledge_graph_kwd") or "")
    if kind == "entity":
        return "entity:" + str(row.get("entity_type_kwd") or "")
    keywords = row.get("important_kwd")
    rel_type = str(keywords[0]) if isinstance(keywords, list) and keywords else ""
    return kind + ":" + rel_type


# --------------------------------------------------------------------------------------------------
# Request
# --------------------------------------------------------------------------------------------------

def read_vg_request(blob):
    """The visual-graph request, validated at the boundary (every field required, strict)."""
    if len(blob) > MAX_INPUT:
        raise BoundaryError("input_limit")
    try:
        request = json.loads(blob.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise BoundaryError("invalid_json") from error
    finite_tree(request)
    fields(request, REQUEST_FIELDS)
    if request["schema"] != SCHEMA or request["profile"] != PROFILE:
        raise BoundaryError("schema_profile")
    identifier(request["request_id"])
    # vision_generation: the build's ProfileSnapshot read; the build reads that generation's vision collection.
    generation_fields(request["scope"], ("tenant_id", "kb_id", "vision_generation"))
    for key in ("tenant_id", "kb_id"):
        identifier(request["scope"][key])
    scope, task = request["scope"], request["task"]
    fields(task, TASK_FIELDS)
    if any(task[k] != scope[k] for k in ("tenant_id", "kb_id")) or task["task_type"] != TASK_TYPE:
        raise BoundaryError("task_scope")
    identifier(task["id"])
    if not isinstance(task["language"], str) or not task["language"] or len(task["language"]) > 64:
        raise BoundaryError("task_language")
    if not isinstance(task["kb_parser_config"], dict):
        raise BoundaryError("task_config")
    if request["collection"] != f"ragflow_{scope['tenant_id']}":
        raise BoundaryError("collection")
    model = request["model_config"]
    if not isinstance(model, dict) or not ci.MODEL_FIELDS <= set(model) or set(model) - ci.MODEL_FIELDS - ci.MODEL_OPTIONAL:
        raise BoundaryError("model_config")
    ci._model_endpoint(model)
    gateway = urlsplit(request["gateway_url"])
    if gateway.scheme != "http" or not gateway.hostname or gateway.path not in ("", "/"):
        raise BoundaryError("gateway_url")
    from canonical_bootstrap import read_settings
    read_settings(request["settings"])
    _read_vision_slot(request)
    return request


def _read_vision_slot(request):
    """The vision slot is present exactly when the handler resolves a vision model, and its ref is the one the
    handler resolves by name first (task_handler.py:665-667); the legacy id fallback is refused, as in index mode."""
    config = request["task"]["kb_parser_config"]
    vision = request["vision_model_config"]
    if vision_needed(config) != (vision is not None):
        raise BoundaryError("vision_inputs")
    if vision is None:
        return
    ci.read_vision_model_config(vision)
    ref = config.get("vision_retrieval_id")
    if not ref:
        raise BoundaryError("vision_legacy_model" if config.get("tenant_vision_retrieval_id") else "vision_model_ref")
    if ref != vision["ref"]:
        raise BoundaryError("vision_model_ref")


# --------------------------------------------------------------------------------------------------
# Gateway and the build-lease stand-in
# --------------------------------------------------------------------------------------------------

class VGGateway(ci.Gateway):
    """Index mode's gateway client (its 60 s client for the migration-state routes) plus the `vg-lease/*` routes on
    their own client (LEASE_TIMEOUT). A 409 on a lease route is a signal the fork handles; any other status but 200
    is Go's refusal and ends the process."""

    def __init__(self, base):
        import httpx
        super().__init__(base)
        self.lease_client = httpx.Client(timeout=LEASE_TIMEOUT)

    def _lease(self, method, route):
        response = self.lease_client.request(method, self.base + "/vg-lease/" + route)
        if response.status_code not in (200, 409):
            raise SideEffectDenied("gateway_refused")
        try:
            body = response.json()
        except ValueError as error:
            raise SideEffectDenied("gateway_refused") from error
        if not isinstance(body, dict):
            raise SideEffectDenied("gateway_refused")
        return response.status_code, body

    def lease_acquire(self):
        """POST vg-lease/acquire: True on 200 {"acquired": true}; False on 409 {"reason": contended|settings}."""
        status, body = self._lease("POST", "acquire")
        if status == 200 and body.get("acquired") is True:
            return True, None
        if status == 409 and body.get("reason") in ACQUIRE_REFUSALS:
            return False, body["reason"]
        raise SideEffectDenied("gateway_refused")

    def lease_extend(self):
        """POST vg-lease/extend: True while the KB lease and the CollectionLock hold are alive, False on 409."""
        status, _body = self._lease("POST", "extend")
        return status == 200

    def lease_owned(self):
        """GET vg-lease/owned: 200 {"owned": bool}."""
        status, body = self._lease("GET", "owned")
        if status != 200 or type(body.get("owned")) is not bool:
            raise SideEffectDenied("gateway_refused")
        return body["owned"]

    def lease_release(self):
        """POST vg-lease/release: 200, idempotent."""
        status, _body = self._lease("POST", "release")
        if status != 200:
            raise SideEffectDenied("gateway_refused")


class LeaseLost(Exception):
    """valkey's LockNotOwnedError for the stand-in: an ordinary exception, which the fork's renewer catches
    (rag/visual_graph.py:1797-1803) and its next ownership check turns into the fork's own abort."""


class _LeaseLock:
    """The `.lock` the fork calls: extend(ttl, replace_ttl=True) and owned()."""

    def __init__(self, lease):
        self._lease = lease

    def extend(self, additional_time, replace_ttl=False):
        lease = self._lease
        lease.extends += 1
        if lease.lost or not lease.gateway.lease_extend():
            lease.lost = True
            raise LeaseLost("visual_graph build lease lost")
        return True

    def owned(self):
        lease = self._lease
        if lease.lost:
            return False
        owned = lease.gateway.lease_owned()
        if not owned and lease.acquired:
            lease.lost = True
        return owned


class GatewayBuildLease:
    """RedisDistributedLock's surface for the build lease, answered from Go's lease context."""

    def __init__(self, gateway, key, timeout, blocking_timeout):
        self.gateway = gateway
        self.lock_key = key
        self.timeout = timeout
        self.blocking_timeout = blocking_timeout
        self.acquired = False
        self.refusal = None
        self.lost = False
        self.extends = 0
        self.lock = _LeaseLock(self)

    def acquire(self):
        acquired, refusal = self.gateway.lease_acquire()
        self.acquired, self.refusal = acquired, refusal
        return acquired

    def release(self):
        self.gateway.lease_release()


class LeaseHolder:
    """Every build lease the fork constructs during one call (the fork keeps its lock local to `_kb_build_lock`)."""

    def __init__(self):
        self.instances = []

    @property
    def lost(self):
        return any(lease.acquired and lease.lost for lease in self.instances)


def make_build_lease(gateway, request, holder):
    """The replacement for `rag.utils.redis_conn.RedisDistributedLock` (imported by `_kb_build_lock` at call time):
    its constructor signature; only the request's own build key is admitted."""
    expected = build_lock_key(request["scope"]["kb_id"])

    def construct(lock_key, lock_value=None, timeout=10, blocking_timeout=1):
        if lock_key != expected:
            raise SideEffectDenied("lock_scope")
        lease = GatewayBuildLease(gateway, lock_key, timeout, blocking_timeout)
        holder.instances.append(lease)
        return lease

    return construct


# --------------------------------------------------------------------------------------------------
# Adapters (side effects replaced by name; never an algorithm) and observation-only counters
# --------------------------------------------------------------------------------------------------

def dataset_lookup(request):
    """`KnowledgebaseService.get_by_id` for the handler: the request's dataset, with its parser_config."""
    scope = request["scope"]
    config = request["task"]["kb_parser_config"]

    def get_by_id(kb_id):
        if kb_id != scope["kb_id"]:
            raise SideEffectDenied("dataset_scope")
        return True, SimpleNamespace(id=kb_id, tenant_id=scope["tenant_id"], parser_config=copy.deepcopy(config))

    return get_by_id


def generation_lookup(request):
    """`KnowledgebaseService.get_vision_generation` for `_load_vision_points` (rag/visual_graph.py:1924): the
    request's dataset at the scope's vision generation (P-RC267 U4)."""
    scope = request["scope"]

    def get_vision_generation(kb_id):
        if kb_id != scope["kb_id"]:
            raise SideEffectDenied("dataset_scope")
        return scope["vision_generation"]

    return get_vision_generation


def deny_harvest(*args, **kwargs):
    """Grounding-anchor harvest lives in Redis (rag/visual_graph_harvest.py); the lab admits no Redis."""
    raise SideEffectDenied("visual_graph_harvest")


class VGRecorder:
    """The progress callback (ProgressRecorder's bound signature): every (prog, msg) recorded, nothing raised."""

    def __init__(self):
        self.events = []
        self._lock = threading.Lock()

    def progress(self, task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
        with self._lock:
            self.events.append((prog, msg))

    @property
    def failure(self):
        """The last negative progress message, or None."""
        failed = [msg for prog, msg in self.events if prog is not None and prog < 0]
        return str(failed[-1] or "") if failed else None

    @property
    def done(self):
        return bool(self.events) and self.events[-1][0] == 1.0


class RowCounter:
    """Rows the store accepted (an insert with no error list), by family, at the connection's insert boundary."""

    def __init__(self):
        self.by_family = {}
        self._lock = threading.Lock()

    def install(self, conn):
        original = conn.insert

        def insert(documents, *args, **kwargs):
            errors = original(documents, *args, **kwargs)
            if not errors:
                with self._lock:
                    for row in documents:
                        family = point_family(row)
                        self.by_family[family] = self.by_family.get(family, 0) + 1
            return errors

        conn.insert = insert


class ImageEncodes:
    """Images handed to `LLMBundle.encode_visual_pages` (the vision model's image encoder); the build reads stored
    vision vectors and encodes only text into the shared space (`encode_visual_query`), so the acceptance expects 0."""

    def __init__(self):
        self.count = 0
        self._lock = threading.Lock()

    def install(self, llm_bundle):
        original = llm_bundle.encode_visual_pages
        counter = self

        def encode_visual_pages(self, images):
            with counter._lock:
                counter.count += len(images)
            return original(self, images)

        llm_bundle.encode_visual_pages = encode_visual_pages


def install_state_store(gateway, tlm):
    """The text-lexical migration state seams `QdrantConnection.insert`/`delete` read (the fence check), over the
    gateway's `/state/*` routes, as index mode wires them (canonical_index.install_adapters)."""
    tlm.SqlMigrationStateStore._database_records = staticmethod(gateway.state_records)
    tlm.SqlMigrationStateStore._database_insert = staticmethod(
        lambda data: gateway.state_write("POST", data["name"], data))
    tlm.SqlMigrationStateStore._database_update = staticmethod(
        lambda name, data: gateway.state_write("PUT", name, data))
    tlm.SqlMigrationStateStore._database_delete = staticmethod(
        lambda name: gateway._call("DELETE", "/state/" + name))


class VGRun:
    """One call's adapters and counters; the result is read from them after the handler returned."""

    def __init__(self, request, gateway):
        self.request = request
        self.gateway = gateway
        self.holder = LeaseHolder()
        self.recorder = VGRecorder()
        self.rows = RowCounter()
        self.images = ImageEncodes()

    def install(self, modules, settings, search, redis_conn, harvest, tenant_model_service, tenant_llm_service,
                tenant_langfuse_service):
        task_handler = modules["task_handler"]
        install_state_store(self.gateway, modules["text_lexical_migration"])
        ci.install_model_construction(tenant_llm_service, tenant_langfuse_service)
        tenant_llm_service.increase_usage_by_id = staticmethod(deny)
        ci.set_engine_settings(settings, self.request["settings"]["qdrant"])
        settings.STORAGE_IMPL = Closed()
        settings.docStoreConn = ci.qdrant_connection(self.request["gateway_url"])
        # The leftover check after the delete (rag/visual_graph.py:2223) searches through the retriever.
        settings.retriever = search.Dealer(settings.docStoreConn)
        settings.kg_retriever = Closed()
        self.rows.install(settings.docStoreConn)
        task_handler.KnowledgebaseService.get_by_id = staticmethod(dataset_lookup(self.request))
        task_handler.KnowledgebaseService.get_vision_generation = staticmethod(generation_lookup(self.request))
        redis_conn.RedisDistributedLock = make_build_lease(self.gateway, self.request, self.holder)
        redis_conn.REDIS_CONN = Closed()
        harvest.read_harvest = deny_harvest
        harvest.clear_harvest = deny_harvest
        if self.request["vision_model_config"] is not None:
            by_name, by_id = ci.vision_model_lookup(self.request)
        else:
            by_name = by_id = deny
        tenant_model_service.get_vision_model_config_by_name = by_name
        tenant_model_service.get_model_config_by_id = by_id
        self.images.install(modules["llm_service"].LLMBundle)

    def result(self, error=None):
        """status ok exactly when the handler returned after its final progress 1.0 and reported no failure."""
        failure = error if error is not None else self.recorder.failure
        if failure is None and not self.recorder.done:
            failure = "visual_graph: the handler returned without completing"
        outcome = {"status": "ok" if failure is None else "error", "rows_by_family": dict(self.rows.by_family),
                   "lease_lost": self.holder.lost, "image_encodes": self.images.count}
        if failure is not None:
            outcome["error"] = failure[:MAX_ERROR]
        return outcome


# --------------------------------------------------------------------------------------------------
# The mode
# --------------------------------------------------------------------------------------------------

def _fork_module(name):
    """A vendored module by import name, with load_index_modules' origin check."""
    import importlib
    from pathlib import Path
    from lab_imports import VENDOR
    module = importlib.import_module(name)
    if not module.__file__ or not Path(module.__file__).resolve().is_relative_to(VENDOR):
        raise BoundaryError("executor_origin")
    return module


def error_text(error):
    return f"{type(error).__name__}: {error}"


async def build(request):
    """The fork's visual-graph build for one dataset. An ordinary exception of the fork, or its negative progress,
    is `status: error` with its text; a boundary refusal (SideEffectDenied) ends the process. Never retried."""
    from canonical_bootstrap import build_recording_context, load_index_modules
    modules = load_index_modules()
    executor = modules["executor"]
    from api.db.services.tenant_llm_service import TenantLangfuseService, TenantLLMService
    from common import settings
    from rag.nlp import search
    run = VGRun(request, VGGateway(request["gateway_url"]))
    run.install(modules, settings, search, _fork_module("rag.utils.redis_conn"),
                _fork_module("rag.visual_graph_harvest"),
                _fork_module("api.db.joint_services.tenant_model_service"), TenantLLMService, TenantLangfuseService)
    task_context = modules["task_context"]
    with build_recording_context():
        recording = modules["recording_context"].get_recording_context()
        ctx = task_context.TaskContext(
            task=copy.deepcopy(request["task"]),
            limiters=task_context.TaskLimiters(chat=executor.chat_limiter, minio=executor.minio_limiter,
                                               chunk=executor.chunk_limiter, embed=executor.embed_limiter,
                                               kg=executor.kg_limiter),
            callbacks=task_context.TaskCallbacks(progress=run.recorder.progress, has_canceled=executor.has_canceled),
            recording_context=recording)
        ci.set_task_language(ctx, modules["rag_tokenizer"])
        try:
            model_config = dict(request["model_config"], api_key=ci.model_key(), model_type="embedding")
            embedding_model = modules["llm_service"].LLMBundle(request["scope"]["tenant_id"], model_config,
                                                               lang=request["task"]["language"])
            with embedding_model:
                await modules["task_handler"].TaskHandler(ctx)._run_visual_graph(embedding_model)
        except Exception as error:
            log.warning("visual_graph build failed", exc_info=True)
            return run.result(error_text(error))
    return run.result()


def serialize_vg_result(outcome):
    result = {"schema": SCHEMA}
    result.update(outcome)
    finite_tree(result)
    if set(result) - {"error"} != RESULT_FIELDS or result["status"] not in STATUSES:
        raise BoundaryError("vg_result")
    if (result["status"] == "error") != ("error" in result) or (
            "error" in result and (not isinstance(result["error"], str) or len(result["error"]) > MAX_ERROR)):
        raise BoundaryError("vg_error")
    families = result["rows_by_family"]
    if not isinstance(families, dict) or any(not isinstance(k, str) or not k or type(v) is not int or v < 0
                                             for k, v in families.items()):
        raise BoundaryError("rows_by_family")
    if type(result["lease_lost"]) is not bool:
        raise BoundaryError("lease_lost")
    if type(result["image_encodes"]) is not int or result["image_encodes"] < 0:
        raise BoundaryError("image_encodes")
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(encoded) > MAX_OUTPUT:
        raise BoundaryError("output_limit")
    return encoded + b"\n"


def endpoints(request):
    """The host:port pairs this mode may reach: the gateway, the embedding model and, when its slot is set, the
    vision model."""
    gateway = urlsplit(request["gateway_url"])
    pairs = [(gateway.hostname, gateway.port or 80)]
    for config in (request["model_config"], request["vision_model_config"]):
        if config is None:
            continue
        pair = ci._model_endpoint(config)
        if pair not in pairs:
            pairs.append(pair)
    return pairs


__all__ = ["SCHEMA", "REQUEST_FIELDS", "TASK_FIELDS", "LEASE_TIMEOUT", "read_vg_request", "build",
           "serialize_vg_result", "endpoints", "point_family", "vision_needed", "build_lock_key", "VGGateway",
           "GatewayBuildLease", "LeaseHolder", "LeaseLost", "make_build_lease", "dataset_lookup", "VGRecorder",
           "RowCounter", "ImageEncodes", "VGRun", "install_state_store", "error_text"]
