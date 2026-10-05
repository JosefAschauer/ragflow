"""Index mode (fork-index.v1): the fork's embedding and Qdrant insert path.

Runs the fork worker's live order after chunking (task_handler
_run_standard_chunking_impl): EmbeddingService.embed_chunks, then
QdrantConnection.create_idx, then ChunkService.insert_chunks. Every Qdrant
request goes through the Go gateway, which validates and executes it; the
text-lexical migration state and the task checkpoint reach Go the same way.
Nothing here writes a datastore directly.
"""
import copy
import json
import math
import re
import sys
import threading
from types import SimpleNamespace
from urllib.parse import urlsplit

from canonical import (BoundaryError, MAX_CHUNKS, MAX_INPUT, MAX_OUTPUT, SideEffectDenied, _constant, _pairs,
                       fields, finite_tree, identifier)

SCHEMA = "fork-index.v1"
PROFILE = "fork-python-v1"
MODEL_KEY_FILE = "/run/secrets/model-api-key"
REQUEST_FIELDS = ("schema", "request_id", "scope", "profile", "task", "chunks", "collection",
                  "model_config", "embedding_batch_size", "doc_bulk_size", "gateway_url")
MODEL_FIELDS = {"llm_factory", "llm_name", "model_type", "api_base", "max_tokens"}
MODEL_OPTIONAL = {"profile", "runtime_model_name", "is_tools"}


def read_index_request(blob):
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
    return request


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

    def document_status(self):
        """The document's live status, read by Go when the fork's insert asks."""
        status = self._call("GET", "/document/status").get("status")
        if status not in ("0", "1"):
            raise SideEffectDenied("document_status")
        return status

    def delete_object(self, bucket, key):
        self._call("POST", "/objects/delete", {"bucket": bucket, "key": key})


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

    DocumentService.get_by_id = staticmethod(get_by_id)
    TaskService.update_chunk_ids = staticmethod(update_chunk_ids)
    # Model construction: the @DB.connection_context() wrapper and the Langfuse
    # lookup are side effects; the constructor body runs unchanged.
    TenantLLMService.model_instance = classmethod(TenantLLMService.__dict__["model_instance"].__func__.__wrapped__)
    TenantLangfuseService.filter_by_tenant = staticmethod(lambda **kwargs: None)

    class Storage:
        def delete(self, bucket, key, *args, **kwargs):
            gateway.delete_object(bucket, key)

    settings.STORAGE_IMPL = Storage()
    settings.EMBEDDING_BATCH_SIZE = request["embedding_batch_size"]
    settings.DOC_BULK_SIZE = request["doc_bulk_size"]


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


async def index(request, progress):
    """Embed, create the collection and insert, in the fork worker's order."""
    from canonical_bootstrap import build_recording_context, load_index_modules
    modules = load_index_modules()
    gateway = Gateway(request["gateway_url"])
    install_adapters(request, gateway)
    from common import settings
    task_context = modules["task_context"]
    with build_recording_context():
        recording = modules["recording_context"].get_recording_context()
        executor = modules["executor"]
        ctx = task_context.TaskContext(
            task=request["task"],
            limiters=task_context.TaskLimiters(chat=executor.chat_limiter, minio=executor.minio_limiter,
                                               chunk=executor.chunk_limiter, embed=executor.embed_limiter,
                                               kg=executor.kg_limiter),
            callbacks=task_context.TaskCallbacks(progress=progress, has_canceled=executor.has_canceled),
            recording_context=recording)
        chunks = copy.deepcopy(request["chunks"])
        if not chunks:
            # The fork skips embedding and insertion when no chunk was built.
            return {"token_count": 0, "vector_size": 0, "chunk_count": 0, "embedding_events": []}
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
        if not inserted:
            raise BoundaryError("insert_failed")
        return {"token_count": token_count, "vector_size": vector_size,
                "chunk_count": len({c["id"] for c in chunks}), "embedding_events": events.events}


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
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(encoded) > MAX_OUTPUT:
        raise BoundaryError("output_limit")
    return encoded + b"\n"


def endpoints(request):
    """The two trusted host:port pairs index mode may reach."""
    gateway = urlsplit(request["gateway_url"])
    model = urlsplit(request["model_config"]["api_base"])
    if model.scheme != "http" or not model.hostname or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", model.hostname):
        raise BoundaryError("model_endpoint")
    return [(gateway.hostname, gateway.port or 80), (model.hostname, model.port or 80)]


__all__ = ["SCHEMA", "read_index_request", "index", "serialize_index_result", "endpoints", "install_adapters",
           "qdrant_connection", "EmbeddingEvents", "Gateway", "sys"]
