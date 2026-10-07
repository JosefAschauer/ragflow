"""Index mode (fork-index.v1): the fork's embedding and Qdrant insert path.

Runs the fork worker's live order after chunking (task_handler
_run_standard_chunking_impl): EmbeddingService.embed_chunks, then
QdrantConnection.create_idx, then ChunkService.insert_chunks. Every Qdrant
request goes through the Go gateway, which validates and executes it; the
text-lexical migration state and the task checkpoint reach Go the same way.
Nothing here writes a datastore directly.
"""
import contextlib
import copy
import json
import math
import re
import sys
import threading
from types import SimpleNamespace
from urllib.parse import quote, urlsplit

from canonical import (BoundaryError, MAX_CHUNKS, MAX_OBJECT_BYTES, MAX_OBJECTS, MAX_OUTPUT, MAX_SOURCE,
                       SideEffectDenied, _constant, _pairs, fields, finite_tree, identifier, read_source)

SCHEMA = "fork-index.v1"
PROFILE = "fork-python-v1"
MODEL_KEY_FILE = "/run/secrets/model-api-key"
# Index mode carries the source PDF (base64) for ranges with vision, plus the
# canonical result the chunks field can hold (MAX_OUTPUT) and the JSON envelope.
# Paired with the Go request cap; pinned at 254,454,444.
INDEX_MAX_INPUT = (MAX_SOURCE + 2) // 3 * 4 + MAX_OUTPUT + 8 * 1024 * 1024
VISION_FIELDS = ("source", "object_keys", "vision_model_config")
REQUEST_FIELDS = ("schema", "request_id", "scope", "profile", "task", "chunks", "collection",
                  "model_config", "embedding_batch_size", "doc_bulk_size", "gateway_url") + VISION_FIELDS
MODEL_FIELDS = {"llm_factory", "llm_name", "model_type", "api_base", "max_tokens"}
MODEL_OPTIONAL = {"profile", "runtime_model_name", "is_tools"}
# The vision model's credential-free config: exactly these fields, and ref is the
# vision_retrieval_id Go resolved. No id (legacy usage accounting), no key.
VISION_MODEL_FIELDS = {"ref", "llm_factory", "llm_name", "model_type", "api_base", "max_tokens", "profile",
                       "runtime_model_name"}
VISION_MODEL_TYPE = "vision_retrieval"
VISION_MODEL_REFUSED = (("api_key", "vision_model_credential"), ("api_key_payload", "api_key_payload"),
                        ("id", "vision_legacy_model"))
# The only learned-sparse model whose weights the lab provisions.
SPLADE_MODEL = "naver/splade-v3-distilbert"
OBJECT_KEY = re.compile(r"[A-Za-z0-9_.:-]{1,255}")
# The phases DocumentService.credit_task_chunks is called with on the path index mode runs:
# insert_toc_chunk credits "toc". "chunking" is accounted by Go from the result (absolute
# counts) and "raptor" is not an index-mode stage, so any other phase is refused.
CREDIT_PHASES = ("toc",)


def _model_endpoint(config):
    model = urlsplit(config["api_base"])
    if model.scheme != "http" or not model.hostname or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", model.hostname):
        raise BoundaryError("model_endpoint")
    return model.hostname, model.port or 80


def _read_vision_inputs(request):
    """Validate the vision fields (all present or all null) and return the
    decoded source, or None for a range without vision."""
    present = [request[key] is not None for key in VISION_FIELDS]
    if not any(present):
        return None
    if not all(present):
        raise BoundaryError("vision_fields")
    scope, task = request["scope"], request["task"]
    vision = request["vision_model_config"]
    if not isinstance(vision, dict):
        raise BoundaryError("vision_model_config")
    for named, code in VISION_MODEL_REFUSED:
        if named in vision:
            raise BoundaryError(code)
    if set(vision) != VISION_MODEL_FIELDS:
        raise BoundaryError("vision_model_config")
    if vision["model_type"] != VISION_MODEL_TYPE:
        raise BoundaryError("vision_model_type")
    ref = vision["ref"]
    if not isinstance(ref, str) or not ref or len(ref) > 512:
        raise BoundaryError("vision_model_config")
    if ref.count("@") < 2:
        raise BoundaryError("vision_legacy_model")
    for key in ("llm_factory", "llm_name", "api_base"):
        if not isinstance(vision[key], str) or not vision[key]:
            raise BoundaryError("vision_model_config")
    for key in ("profile", "runtime_model_name"):
        if vision[key] is not None and (not isinstance(vision[key], str) or len(vision[key]) > 512):
            raise BoundaryError("vision_model_config")
    if type(vision["max_tokens"]) is not int or vision["max_tokens"] < 0:
        raise BoundaryError("vision_model_config")
    _model_endpoint(vision)
    keys = request["object_keys"]
    if not isinstance(keys, list) or len(keys) > MAX_OBJECTS:
        raise BoundaryError("object_keys")
    seen = set()
    for pair in keys:
        if not isinstance(pair, list) or len(pair) != 2:
            raise BoundaryError("object_keys")
        identifier(pair[0])
        identifier(pair[1])
        if pair[0] != scope["kb_id"] or tuple(pair) in seen:
            raise BoundaryError("object_keys")
        seen.add(tuple(pair))
    binary = read_source(request["source"])
    name = request["source"]["name"]
    if task.get("name") != name or type(task.get("size")) is not int or task["size"] != len(binary):
        raise BoundaryError("task_source")
    if task.get("type") != "pdf" or not name.lower().endswith(".pdf"):
        raise BoundaryError("unsupported_type")
    for key in ("parser_config", "kb_parser_config"):
        if not isinstance(task.get(key), dict):
            raise BoundaryError("task_config")
    for key in ("from_page", "to_page"):
        if type(task.get(key)) is not int or task[key] < 0 or task[key] > 100000:
            raise BoundaryError("task_pages")
    if task["to_page"] <= task["from_page"]:
        raise BoundaryError("task_pages")
    if not isinstance(task.get("language"), str) or not task["language"] or len(task["language"]) > 64:
        raise BoundaryError("task_language")
    # The decoded bytes replace the base64 text; only one copy stays resident.
    request["source"] = None
    return binary


def read_index_request(blob):
    """Returns (request, binary); binary is the source PDF of a range with
    vision, else None."""
    if len(blob) > INDEX_MAX_INPUT:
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
    fields(request["scope"], ("tenant_id", "kb_id", "doc_id", "generation"))
    for value in request["scope"].values():
        identifier(value)
    scope, task = request["scope"], request["task"]
    if not isinstance(task, dict) or any(task.get(k) != scope[k] for k in ("tenant_id", "kb_id", "doc_id")):
        raise BoundaryError("task_scope")
    identifier(task.get("id"))
    if request["collection"] != f"ragflow_{scope['tenant_id']}":
        raise BoundaryError("collection")
    chunks = request["chunks"]
    if not isinstance(chunks, list) or len(chunks) > MAX_CHUNKS:
        raise BoundaryError("chunk_limit")
    for chunk in chunks:
        if not isinstance(chunk, dict) or chunk.get("doc_id") != scope["doc_id"] or chunk.get("kb_id") != scope["kb_id"]:
            raise BoundaryError("chunk_scope")
        identifier(chunk.get("id"))
        if "mom" in chunk or "mom_with_weight" in chunk:
            raise BoundaryError("delimiter_child")
    model = request["model_config"]
    if not isinstance(model, dict) or not MODEL_FIELDS <= set(model) or set(model) - MODEL_FIELDS - MODEL_OPTIONAL:
        raise BoundaryError("model_config")
    for key in ("embedding_batch_size", "doc_bulk_size"):
        if type(request[key]) is not int or not 1 <= request[key] <= 1024:
            raise BoundaryError(key)
    gateway = urlsplit(request["gateway_url"])
    if gateway.scheme != "http" or not gateway.hostname or gateway.path not in ("", "/"):
        raise BoundaryError("gateway_url")
    return request, _read_vision_inputs(request)


class Gateway:
    """The Go gateway's narrow non-Qdrant endpoints."""

    def __init__(self, base):
        import httpx
        self.base = base.rstrip("/")
        self.client = httpx.Client(timeout=60)

    def _call(self, method, path, body=None):
        response = self.client.request(method, self.base + path, json=body)
        if response.status_code // 100 != 2:
            raise SideEffectDenied("gateway_refused")
        return response.json()

    def state_records(self, name):
        return [SimpleNamespace(value=r["value"]) for r in self._call("GET", "/state/" + name)["records"]]

    def state_write(self, method, name, data):
        self._call(method, "/state/" + name,
                   {"value": data["value"], "source": data["source"], "data_type": data["data_type"]})

    def set_chunk_ids(self, task_id, chunk_ids):
        self._call("PUT", "/task/chunk_ids", {"task_id": task_id, "chunk_ids": chunk_ids})

    def chunk_ids(self, task_id):
        """The chunk_ids the attempt's task has recorded: a string, or None for SQL NULL."""
        value = self._call("GET", "/task/chunk_ids?task_id=" + quote(task_id, safe=""))["chunk_ids"]
        if value is not None and not isinstance(value, str):
            raise SideEffectDenied("gateway_refused")
        return value

    def document_status(self):
        """The document's live status, read by Go when the fork's insert asks."""
        status = self._call("GET", "/document/status").get("status")
        if status not in ("0", "1"):
            raise SideEffectDenied("document_status")
        return status

    def delete_object(self, bucket, key):
        self._call("POST", "/objects/delete", {"bucket": bucket, "key": key})

    def get_object(self, bucket, key):
        """Raw bytes of one of the range's canonical objects (read-only route)."""
        response = self.client.get(self.base + "/objects/get", params={"bucket": bucket, "key": key})
        if response.status_code != 200 or len(response.content) > MAX_OBJECT_BYTES:
            raise SideEffectDenied("gateway_refused")
        return response.content

    def put_object(self, bucket, key, data):
        """Store one vision image; the gateway admits only this attempt's unit ids."""
        response = self.client.post(self.base + "/objects/put", params={"bucket": bucket, "key": key},
                                    content=data, headers={"Content-Type": "image/jpeg"})
        if response.status_code // 100 != 2:
            raise SideEffectDenied("gateway_refused")


class CreditLedger:
    """DocumentService.credit_task_chunks (document_service.py:1230-1253) for one attempt.

    The fork keeps each phase's credited [chunks, tokens] on the task row and returns the
    difference to the stored total, so a repeated credit of the same work counts once. Here
    the totals live for the attempt only: Go applies absolute counts per run and purges
    and rebuilds on a rerun, so there is no persistent credit. The final totals are
    reported in the index result."""

    def __init__(self, request):
        self.task_id = request["task"]["id"]
        self.doc_id = request["scope"]["doc_id"]
        self.kb_id = request["scope"]["kb_id"]
        self.totals = {}

    def credit(self, task_id, doc_id, kb_id, phase, chunk_num, token_num, duration=0):
        if task_id != self.task_id:
            raise SideEffectDenied("task_scope")
        if doc_id != self.doc_id or kb_id != self.kb_id:
            raise SideEffectDenied("document_scope")
        if phase not in CREDIT_PHASES:
            raise SideEffectDenied("credit_phase")
        for value in (chunk_num, token_num):
            if type(value) is not int or value < 0:
                raise SideEffectDenied("credit_value")
        if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not 0 <= duration < math.inf:
            raise SideEffectDenied("credit_value")
        old_chunks, old_tokens = self.totals.get(phase, (0, 0))
        self.totals[phase] = (chunk_num, token_num)
        return chunk_num - old_chunks, token_num - old_tokens

    def report(self):
        """The result's credit field: the final totals per phase."""
        return {phase: {"chunk_num": chunks, "token_num": tokens} for phase, (chunks, tokens) in self.totals.items()}


class EmbeddingEvents:
    """Records each encode call (batch size, outcome) without changing it."""

    def __init__(self, model):
        self.events = []
        self._lock = threading.Lock()
        original = model.encode

        def encode(texts):
            try:
                result = original(texts)
            except BaseException as error:
                with self._lock:
                    self.events.append({"texts": len(texts), "outcome": type(error).__name__})
                raise
            with self._lock:
                self.events.append({"texts": len(texts), "outcome": "ok"})
            return result

        model.encode = encode


class Storage:
    """The fork's STORAGE_IMPL inside index mode: delete (the fork's rollback),
    and for a range with vision get (only the range's canonical objects) and
    put (vision images). A refusal is a BaseException so the fork's
    best-effort handlers cannot turn it into a silently dropped unit."""

    def __init__(self, gateway, request):
        self.gateway = gateway
        self.scope = request["scope"]
        self.vision = request["vision_model_config"] is not None
        self.allowed = {tuple(pair) for pair in request["object_keys"] or ()}

    def delete(self, bucket, key, *args, **kwargs):
        self.gateway.delete_object(bucket, key)

    def get(self, bucket, fnm, *args, **kwargs):
        if (bucket, fnm) not in self.allowed:
            raise SideEffectDenied("object_read")
        return self.gateway.get_object(bucket, fnm)

    def put(self, *, bucket, fnm, binary, tenant_id=None):
        if not self.vision:
            raise SideEffectDenied("object_write")
        if bucket != self.scope["kb_id"] or tenant_id != self.scope["tenant_id"]:
            raise SideEffectDenied("object_scope")
        if not isinstance(fnm, str) or not OBJECT_KEY.fullmatch(fnm):
            raise SideEffectDenied("object_key")
        if not isinstance(binary, (bytes, bytearray)):
            raise SideEffectDenied("object_bytes")
        if len(binary) > MAX_OBJECT_BYTES:
            raise SideEffectDenied("object_limit")
        self.gateway.put_object(bucket, fnm, bytes(binary))
        # The real store returns its write result; image2id fails closed on None.
        return True


class ProgressRecorder:
    """The index-mode progress callback. A negative progress is recorded, never
    raised: the fork's own error handling then runs and the original error
    reaches the caller. If the step ends without an exception, the recorded
    failure still fails the range (check)."""

    def __init__(self):
        self.failed = False
        self._lock = threading.Lock()

    def progress(self, task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
        if prog is not None and prog < 0:
            with self._lock:
                self.failed = True

    def check(self):
        if self.failed:
            raise SideEffectDenied("parser_failure")


def vision_decision(request, executor, vision_rag):
    """Whether the range runs the vision step, decided by the fork's own
    functions (task_handler.py:1027-1033), and the refusals that must come before
    any work. Returns the effective vision parser config, or None."""
    task = request["task"]
    config = executor._effective_vision_parser_config(task)
    required = bool(vision_rag.is_vision_enabled(config)) and bool(executor._supports_vision_sidecar_indexing(task))
    vision = request["vision_model_config"]
    if required != (vision is not None):
        raise BoundaryError("vision_inputs")
    if not required:
        return None
    ref = config.get("vision_retrieval_id")
    if not ref:
        raise BoundaryError("vision_legacy_model" if config.get("tenant_vision_retrieval_id") else "vision_model_ref")
    if not isinstance(ref, str) or ref.count("@") < 2:
        raise BoundaryError("vision_legacy_model")
    if ref != vision["ref"]:
        raise BoundaryError("vision_model_ref")
    mode = vision_rag.vision_sparse_mode(config)
    sparse_model = vision_rag.vision_sparse_model_id(config)
    if mode != "off" and not (mode == "sentence_transformers" and sparse_model == SPLADE_MODEL):
        raise BoundaryError("vision_sparse_refused")
    return config


def vision_model_lookup(request):
    """The vision model lookups the fork makes, answered from the request."""
    scope = request["scope"]
    vision = request["vision_model_config"]
    config = {key: value for key, value in vision.items() if key != "ref"}

    def by_name(tenant_id, model_type, model_name):
        if tenant_id != scope["tenant_id"]:
            raise SideEffectDenied("tenant_scope")
        if getattr(model_type, "value", model_type) != VISION_MODEL_TYPE:
            raise SideEffectDenied("vision_model_type")
        if model_name != vision["ref"]:
            raise SideEffectDenied("vision_model_ref")
        # model_instance reads api_key; no id, so no usage accounting.
        return dict(config, api_key=model_key(), model_type=VISION_MODEL_TYPE)

    def by_id(*args, **kwargs):
        raise SideEffectDenied("vision_legacy_model")

    return by_name, by_id


def sparse_lookup(original):
    """get_vision_sparse_model, narrowed to the one provisioned SPLADE model."""
    def get(mode, model_name=None):
        mode = (mode or "off").strip().lower()
        if mode == "off":
            return None
        if mode == "sentence_transformers" and model_name == SPLADE_MODEL:
            return original(mode, model_name)
        raise SideEffectDenied("vision_sparse_refused")
    return get


async def keep_partial_index(*args, **kwargs):
    """Go owns cleanup (the gateway journal and the runner's purge); the fork's
    own re-raises the original error afterwards."""
    return None


def deny_usage_accounting(*args, **kwargs):
    raise SideEffectDenied("vision_usage_accounting")


def install_vision_adapters(request, executor, tenant_llm_service):
    """The vision step's side effects, replaced by name; never an algorithm."""
    by_name, by_id = vision_model_lookup(request)
    executor.get_vision_model_config_by_name = by_name
    executor.get_model_config_by_id = by_id
    executor.get_vision_sparse_model = sparse_lookup(executor.get_vision_sparse_model)
    executor.cleanup_partial_document_index = keep_partial_index
    tenant_llm_service.increase_usage_by_id = staticmethod(deny_usage_accounting)


@contextlib.contextmanager
def vision_engine(settings):
    """DOC_ENGINE_QDRANT is the vision step's only engine switch
    (task_executor.py resolve_vision_runtime); it is true only around that step,
    so the text path never sees the flip, and the text sparse config stays off."""
    if (settings.QDRANT or {}).get("sparse_model"):
        raise BoundaryError("qdrant_sparse_config")
    previous = settings.DOC_ENGINE_QDRANT
    settings.DOC_ENGINE_QDRANT = True
    try:
        yield
    finally:
        settings.DOC_ENGINE_QDRANT = previous


def install_adapters(request, gateway):
    """Replace side effects of the fork's index path; never an algorithm."""
    from api.db.services.document_service import DocumentService
    from api.db.services.task_service import TaskService
    from api.db.services.tenant_llm_service import TenantLangfuseService, TenantLLMService
    from common import settings
    from rag.utils import text_lexical_migration as tlm

    # Migration state (SqlMigrationStateStore seams, read when stores are built).
    tlm.SqlMigrationStateStore._database_records = staticmethod(gateway.state_records)
    tlm.SqlMigrationStateStore._database_insert = staticmethod(
        lambda data: gateway.state_write("POST", data["name"], data))
    tlm.SqlMigrationStateStore._database_update = staticmethod(
        lambda name, data: gateway.state_write("PUT", name, data))
    tlm.SqlMigrationStateStore._database_delete = staticmethod(
        lambda name: gateway._call("DELETE", "/state/" + name))

    scope = request["scope"]

    def get_by_id(doc_id):
        if doc_id != scope["doc_id"]:
            raise SideEffectDenied("document_scope")
        # The fork reads the status when a task's insert starts
        # (_apply_document_availability); Go answers with the live value.
        return True, SimpleNamespace(id=doc_id, kb_id=scope["kb_id"], status=gateway.document_status())

    def update_chunk_ids(task_id, chunk_ids):
        if task_id != request["task"]["id"]:
            raise SideEffectDenied("task_scope")
        gateway.set_chunk_ids(task_id, chunk_ids)

    def task_get_by_id(task_id):
        # The append path (ChunkService._recorded_task_chunk_ids) reads the ids the task has
        # recorded; Go answers with its checkpoint for this attempt's task only.
        if task_id != request["task"]["id"]:
            raise SideEffectDenied("task_scope")
        return True, SimpleNamespace(id=task_id, chunk_ids=gateway.chunk_ids(task_id))

    credits = CreditLedger(request)
    DocumentService.get_by_id = staticmethod(get_by_id)
    TaskService.get_by_id = staticmethod(task_get_by_id)
    TaskService.update_chunk_ids = staticmethod(update_chunk_ids)
    DocumentService.credit_task_chunks = staticmethod(credits.credit)
    # Model construction: the @DB.connection_context() wrapper and the Langfuse
    # lookup are side effects; the constructor body runs unchanged.
    TenantLLMService.model_instance = classmethod(TenantLLMService.__dict__["model_instance"].__func__.__wrapped__)
    TenantLangfuseService.filter_by_tenant = staticmethod(lambda **kwargs: None)

    settings.STORAGE_IMPL = Storage(gateway, request)
    settings.EMBEDDING_BATCH_SIZE = request["embedding_batch_size"]
    settings.DOC_BULK_SIZE = request["doc_bulk_size"]
    return credits


def qdrant_connection(gateway_url):
    """The fork's real QdrantConnection, built without its connecting
    constructor, with a real REST client pointed at the Go gateway."""
    import logging

    from qdrant_client import QdrantClient
    from rag.utils.qdrant_conn import QdrantConnection

    conn = object.__new__(QdrantConnection)
    conn.logger = logging.getLogger("ragflow.qdrant_conn")
    conn.prefer_grpc = False
    conn.timeout = 60
    conn.url = gateway_url.rstrip("/") + "/qdrant"
    conn.client = QdrantClient(url=conn.url, prefer_grpc=False, timeout=conn.timeout, check_compatibility=False)
    return conn


def model_key():
    """The model API key from the trusted secret mount; the lab's local Jina
    runtime takes none, so no mount means an empty key."""
    import os
    if not os.path.exists(MODEL_KEY_FILE):
        return ""
    try:
        with open(MODEL_KEY_FILE, encoding="utf-8") as stream:
            return stream.read().strip()
    except OSError as error:
        raise BoundaryError("model_key") from error


async def index(request, binary=None):
    """Embed, create the collection and insert, in the fork worker's order; then,
    for a range with vision, the fork's vision step (task_handler.py:1023-1054)."""
    from canonical_bootstrap import build_recording_context, load_index_modules
    modules = load_index_modules()
    executor = modules["executor"]
    from common import settings
    from rag.utils import vision_rag
    # Refusals that need the fork's own config resolution come before any work.
    vision = vision_decision(request, executor, vision_rag)
    gateway = Gateway(request["gateway_url"])
    credits = install_adapters(request, gateway)
    task_context = modules["task_context"]
    recorder = ProgressRecorder()
    with build_recording_context():
        recording = modules["recording_context"].get_recording_context()
        ctx = task_context.TaskContext(
            task=request["task"],
            limiters=task_context.TaskLimiters(chat=executor.chat_limiter, minio=executor.minio_limiter,
                                               chunk=executor.chunk_limiter, embed=executor.embed_limiter,
                                               kg=executor.kg_limiter),
            callbacks=task_context.TaskCallbacks(progress=recorder.progress, has_canceled=executor.has_canceled),
            recording_context=recording)
        chunks = copy.deepcopy(request["chunks"])
        if not chunks:
            # The fork skips embedding and insertion when no chunk was built.
            return {"token_count": 0, "vector_size": 0, "chunk_count": 0, "embedding_events": []}
        try:
            model_config = dict(request["model_config"], api_key=model_key(), model_type="embedding")
            model = modules["llm_service"].LLMBundle(request["task"]["tenant_id"], model_config,
                                                     lang=request["task"].get("language", "English"))
            events = EmbeddingEvents(model)
            token_count, vector_size = await modules["embedding_service"].EmbeddingService(ctx).embed_chunks(
                chunks, model, ctx.parser_config)
            settings.docStoreConn = qdrant_connection(request["gateway_url"])
            settings.docStoreConn.create_idx(request["collection"], request["scope"]["kb_id"], vector_size,
                                             request["task"].get("parser_id"))
            inserted = await modules["chunk_service"].ChunkService(ctx).insert_chunks(
                request["task"]["id"], request["scope"]["tenant_id"], request["scope"]["kb_id"], chunks)
            recorder.check()
            if not inserted:
                raise BoundaryError("insert_failed")
        except Exception as error:
            # A negative progress ends the range as a parser failure, whatever
            # the fork raised after reporting it (the text path's code).
            if recorder.failed:
                raise SideEffectDenied("parser_failure") from error
            raise
        if vision is not None:
            from api.db.services.tenant_llm_service import TenantLLMService
            install_vision_adapters(request, executor, TenantLLMService)
            with vision_engine(settings):
                try:
                    # The same chunks object the text insert mutated, and the same task dict.
                    await executor.run_vision_sidecar(
                        ctx.raw_task, binary, chunks, ctx.progress_cb, task_tenant_id=ctx.tenant_id,
                        task_dataset_id=ctx.kb_id, task_doc_id=ctx.doc_id, inserted_text_chunks=True)
                except Exception as error:
                    ctx.progress_cb(-1, msg=f"Vision indexing failed: {error}")
                    raise
            recorder.check()
        outcome = {"token_count": token_count, "vector_size": vector_size,
                   "chunk_count": len({c["id"] for c in chunks}), "embedding_events": events.events}
        if credits.totals:
            outcome["credit"] = credits.report()
        return outcome


def serialize_index_result(request, outcome, executed):
    result = {key: request[key] for key in ("schema", "request_id", "scope", "profile")}
    result.update(outcome)
    result["accounting"] = {"token_count": outcome["token_count"], "chunk_count": outcome["chunk_count"],
                            "duration": 0}
    if executed:
        result["executed"] = executed
    finite_tree(result)
    for key in ("token_count", "vector_size", "chunk_count"):
        if type(result[key]) is not int or result[key] < 0 or not math.isfinite(result[key]):
            raise BoundaryError(key)
    credit = result.get("credit")
    if credit is not None and (not credit or not isinstance(credit, dict) or set(credit) - set(CREDIT_PHASES) or any(
            not isinstance(v, dict) or set(v) != {"chunk_num", "token_num"}
            or any(type(n) is not int or n < 0 for n in v.values()) for v in credit.values())):
        raise BoundaryError("credit")
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(encoded) > MAX_OUTPUT:
        raise BoundaryError("output_limit")
    return encoded + b"\n"


def endpoints(request):
    """The trusted host:port pairs index mode may reach: the gateway, the
    embedding model, and the vision model when it is a different endpoint."""
    gateway = urlsplit(request["gateway_url"])
    pairs = [(gateway.hostname, gateway.port or 80), _model_endpoint(request["model_config"])]
    if request["vision_model_config"] is not None:
        pair = _model_endpoint(request["vision_model_config"])
        if pair not in pairs:
            pairs.append(pair)
    return pairs


__all__ = ["SCHEMA", "INDEX_MAX_INPUT", "read_index_request", "index", "serialize_index_result", "endpoints",
           "install_adapters", "install_vision_adapters", "vision_decision", "vision_engine", "qdrant_connection",
           "EmbeddingEvents", "Gateway", "Storage", "ProgressRecorder", "sys"]
