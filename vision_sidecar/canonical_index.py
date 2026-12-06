"""Index mode (fork-index.v1): the fork's embedding and Qdrant insert path.

Runs the fork worker's live order after chunking (task_handler
_run_standard_chunking_impl): EmbeddingService.embed_chunks, then
QdrantConnection.create_idx, then ChunkService.insert_chunks. Every Qdrant
request goes through the Go gateway, which validates and executes it; the
text-lexical migration state and the task checkpoint reach Go the same way.
Nothing here writes a datastore directly.
"""
import asyncio
import copy
import json
import logging
import math
import re
import sys
import threading
from types import SimpleNamespace
from urllib.parse import quote, urlsplit

from canonical import (BoundaryError, MAX_CHUNKS, MAX_OBJECT_BYTES, MAX_OBJECTS, MAX_OUTPUT, MAX_SOURCE,
                       SideEffectDenied, _constant, _pairs, check_task_pages, describes_figures, fields, finite_tree,
                       identifier, is_epub, read_source, record_failure_message, vision_generation)

SCHEMA = "fork-index.v1"
PROFILE = "fork-python-v1"
MODEL_KEY_FILE = "/run/secrets/model-api-key"
# The chat model's key is a separate secret, read only for the chat model (never the
# embedding/vision key above, and those two never read this one).
CHAT_KEY_FILE = "/run/secrets/chat-model-api-key"
CHAT_KEY_PLACEHOLDER = "lab-chat-stub-no-key"
# Index mode carries the source PDF (base64) for ranges with vision, plus the
# canonical result the chunks field can hold (MAX_OUTPUT) and the JSON envelope.
# Paired with the Go request cap; pinned at 791,325,356.
INDEX_MAX_INPUT = (MAX_SOURCE + 2) // 3 * 4 + MAX_OUTPUT + 8 * 1024 * 1024
VISION_FIELDS = ("source", "object_keys", "vision_model_config")
REQUEST_FIELDS = ("schema", "request_id", "scope", "profile", "task", "chunks", "collection",
                  "model_config", "embedding_batch_size", "doc_bulk_size", "gateway_url", "settings",
                  "chat_model_config") + VISION_FIELDS
MODEL_FIELDS = {"llm_factory", "llm_name", "model_type", "api_base", "max_tokens"}
MODEL_OPTIONAL = {"profile", "runtime_model_name", "is_tools"}
# The vision model's credential-free config: exactly these fields, and ref is the
# vision_retrieval_id Go resolved. No id (legacy usage accounting), no key.
VISION_MODEL_FIELDS = {"ref", "llm_factory", "llm_name", "model_type", "api_base", "max_tokens", "profile",
                       "runtime_model_name"}
VISION_MODEL_TYPE = "vision_retrieval"
VISION_MODEL_REFUSED = (("api_key", "vision_model_credential"), ("api_key_payload", "api_key_payload"),
                        ("id", "vision_legacy_model"))
# A chat model's credential-free config (what the fork's LLMBundle constructor reads from the resolved dict), for
# the index request's TOC slot and the parse request's extras slot: ref is the document's effective chat id Go
# resolved (canonical.chat_llm_id: parser_config.llm_id, else the task's llm_id); llm_name is the bare name the LLM
# cache key binds. No id (legacy usage accounting), no key, no key payload. null when the slot's step does not run.
# mode is the lab's chat mode: stub never reads the chat key (the placeholder stands in), cloud requires it.
CHAT_MODEL_FIELDS = {"ref", "llm_factory", "llm_name", "model_type", "api_base", "max_tokens", "mode"}
CHAT_MODES = ("stub", "cloud")
CHAT_MODEL_OPTIONAL = {"profile", "runtime_model_name", "is_tools"}
CHAT_MODEL_TYPE = "chat"
CHAT_MODEL_REFUSED = (("api_key", "chat_model_credential"), ("api_key_payload", "chat_model_payload"),
                      ("id", "chat_model_id"))
# The tenant's image model of a parse request (figure description, P-PARSERS T1): the chat slot's shape with the
# fork's VISION type; ref is the task's img2txt_id Go resolved. Its key is a separate secret, read only for the image
# model and only in cloud mode (canonical mode's read set, canonical_bootstrap.CANONICAL_READS); stub mode sends the
# chat placeholder.
IMAGE_KEY_FILE = "/run/secrets/image-model-api-key"
IMAGE_MODEL_TYPE = "vision"
IMAGE_MODEL_REFUSED = (("api_key", "image_model_credential"), ("api_key_payload", "image_model_payload"),
                       ("id", "image_model_id"))
# The only learned-sparse model whose weights the lab provisions.
SPLADE_MODEL = "naver/splade-v3-distilbert"
OBJECT_KEY = re.compile(r"[A-Za-z0-9_.:-]{1,255}")
# The phases DocumentService.credit_task_chunks is called with on the path index mode runs:
# insert_toc_chunk credits "toc". "chunking" is accounted by Go from the result (absolute
# counts) and "raptor" is not an index-mode stage, so any other phase is refused.
CREDIT_PHASES = ("toc",)


def _model_endpoint(config, schemes=("http",)):
    """The model's host:port. Embedding and vision endpoints are plain http; only the chat model may
    be https (a cloud endpoint, port 443 by default)."""
    model = urlsplit(config["api_base"])
    if model.scheme not in schemes or not model.hostname or not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", model.hostname):
        raise BoundaryError("model_endpoint")
    return model.hostname, model.port or (443 if model.scheme == "https" else 80)


def toc_requested(doc):
    """Whether the fork builds a TOC chunk for a range: the exact predicate of task_handler.py:1003
    (`ctx.parser_id.lower() == "naive" and ctx.parser_config.get("toc_extraction", False)`) on the
    task's raw parser_id and parser_config."""
    parser_id, config = doc.get("parser_id"), doc.get("parser_config")
    return isinstance(parser_id, str) and parser_id.lower() == "naive" and isinstance(config, dict) \
        and bool(config.get("toc_extraction", False))


def _read_chat_config(request):
    """Validate chat_model_config (null, or exactly the credential-free fields) and its agreement
    with the task: the model is the document's effective chat id (task_handler.py:995-996 overwrites the
    task's llm_id before the TOC step reads it, P-PARSERS T2 U9), and exactly the ranges the fork builds a
    TOC for carry it (the fork's own predicate, decided again here)."""
    chat, task = request["chat_model_config"], request["task"]
    if (chat is not None) != toc_requested(task):
        raise BoundaryError("toc_inputs")
    if chat is None:
        return
    check_chat_config(chat, effective_llm_id(task))


def effective_llm_id(task):
    """The chat id the fork's TOC step reads from the task: the document's effective chat id (canonical.chat_llm_id;
    task_handler.py:995-996)."""
    from canonical import chat_llm_id
    return chat_llm_id(task.get("parser_config"), task.get("llm_id"))


def check_chat_config(chat, ref):
    """A chat slot's fields (exactly the credential-free fields, of the chat type and a known mode), its agreement
    with the model the caller's task resolves (`ref`: the index request's task llm_id, the parse request's effective
    id) and its endpoint; cloud mode needs its key. Shared by the index request's TOC slot and the parse request's
    extras slot (P-PARSERS T2 U2)."""
    if not isinstance(chat, dict):
        raise BoundaryError("chat_model_config")
    for named, code in CHAT_MODEL_REFUSED:
        if named in chat:
            raise BoundaryError(code)
    if not CHAT_MODEL_FIELDS <= set(chat) or set(chat) - CHAT_MODEL_FIELDS - CHAT_MODEL_OPTIONAL:
        raise BoundaryError("chat_model_config")
    if chat["model_type"] != CHAT_MODEL_TYPE:
        raise BoundaryError("chat_model_type")
    if chat["mode"] not in CHAT_MODES:
        raise BoundaryError("chat_model_mode")
    if not isinstance(chat["ref"], str) or not chat["ref"] or len(chat["ref"]) > 512:
        raise BoundaryError("chat_model_config")
    if ref != chat["ref"]:
        raise BoundaryError("chat_model_ref")
    for key in ("llm_factory", "llm_name", "api_base"):
        if not isinstance(chat[key], str) or not chat[key]:
            raise BoundaryError("chat_model_config")
    for key in ("profile", "runtime_model_name"):
        if chat.get(key) is not None and (not isinstance(chat[key], str) or len(chat[key]) > 512):
            raise BoundaryError("chat_model_config")
    if chat.get("is_tools") is not None and type(chat["is_tools"]) is not bool:
        raise BoundaryError("chat_model_config")
    if type(chat["max_tokens"]) is not int or chat["max_tokens"] < 0:
        raise BoundaryError("chat_model_config")
    _model_endpoint(chat, ("http", "https"))
    # Cloud mode needs its key before any work: no placeholder ever stands in for a real endpoint's key.
    chat_model_key(chat["mode"])


def read_vision_model_config(vision):
    """Validate the credential-free vision model config (shared with query mode); returns its
    model endpoint."""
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
    return _model_endpoint(vision)


def _read_vision_inputs(request):
    """Validate the vision fields (all present or all null) and return the
    decoded source, or None for a range without vision."""
    present = [request[key] is not None for key in VISION_FIELDS]
    if not any(present):
        return None
    if not all(present):
        raise BoundaryError("vision_fields")
    scope, task = request["scope"], request["task"]
    read_vision_model_config(request["vision_model_config"])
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
    # A PDF, or an EPUB (region-only vision under vision_adaptive_scope, decided in vision_decision).
    epub = is_epub(task.get("parser_id"), task.get("type"), name)
    if not epub and (task.get("type") != "pdf" or not name.lower().endswith(".pdf")):
        raise BoundaryError("unsupported_type")
    for key in ("parser_config", "kb_parser_config"):
        if not isinstance(task.get(key), dict):
            raise BoundaryError("task_config")
    check_task_pages(task, epub)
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
    # The task row's stamp the fork's writers name the vision collection from (task_vision_generation, P-RC267 U4):
    # refused here, before any side effect, rather than mid-run.
    vision_generation(task.get("vision_generation"), "task_vision_generation")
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
    from canonical_bootstrap import read_settings
    read_settings(request["settings"])
    _read_chat_config(request)
    return request, _read_vision_inputs(request)


class GatewayError(Exception):
    """A non-200 answer of the gateway's cache route (an Exception, unlike SideEffectDenied)."""


def cache_frame(parts):
    """Length-prefixed body of the cache route: each part is a 4-byte big-endian length and its bytes."""
    return b"".join(len(part).to_bytes(4, "big") + part for part in parts)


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

    def llm_cache(self, method, parts):
        """The scoped LLM cache route (GET: the inputs; PUT: the inputs and the value). The inputs
        travel as length-prefixed UTF-8 in the body, never in the URL. Returns the decoded JSON
        answer; any status other than 200 is a plain error for the caller to count."""
        response = self.client.request(method, self.base + "/llm_cache", content=cache_frame(parts),
                                       headers={"Content-Type": "application/octet-stream"})
        if response.status_code != 200:
            raise GatewayError(response.status_code)
        return response.json()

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
    failure still fails the range (check). The latest negative message is
    recorded for the failure document."""

    def __init__(self):
        self.failed = False
        self._lock = threading.Lock()

    def progress(self, task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
        if prog is not None and prog < 0:
            with self._lock:
                self.failed = True
                record_failure_message(msg)

    def check(self):
        if self.failed:
            raise SideEffectDenied("parser_failure")


def vision_decision(request, executor, vision_rag):
    """Whether the range runs the vision step, decided by the fork's own
    functions (task_handler.py:1027-1033), and the refusals that must come before
    any work. Returns the effective vision parser config, or None."""
    task = request["task"]
    config = executor._effective_vision_parser_config(task)
    required = bool(executor.vision_sidecar_required(task))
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


def set_engine_settings(settings, qdrant):
    """The fork's engine settings for the whole index call (Gate SV-c, L13, L25), as production's executor process
    holds them after init_settings(): DOC_ENGINE_QDRANT true and settings.QDRANT the text sparse triple the request
    carries (read_settings admitted exactly production's). Their readers on the index path:
    sparse_vector._sparse_config (the text sparse vector embed_chunks and the TOC row attach),
    qdrant_conn._text_index_tokenizer (create_idx's text index; "multilingual", its default when unset) and the vision
    step's resolve_vision_runtime. QdrantConnection.__init__ (the other settings.QDRANT reader) never runs:
    qdrant_connection builds the connection without its constructor."""
    settings.DOC_ENGINE_QDRANT = True
    settings.QDRANT = dict(qdrant)


def install_model_construction(tenant_llm_service, tenant_langfuse_service):
    """Model construction (LLMBundle): the @DB.connection_context() wrapper and the Langfuse
    lookup are side effects; the constructor body runs unchanged. Shared with query mode."""
    tenant_llm_service.model_instance = classmethod(tenant_llm_service.__dict__["model_instance"].__func__.__wrapped__)
    tenant_langfuse_service.filter_by_tenant = staticmethod(lambda **kwargs: None)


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
    install_model_construction(TenantLLMService, TenantLangfuseService)

    settings.STORAGE_IMPL = Storage(gateway, request)
    settings.EMBEDDING_BATCH_SIZE = request["embedding_batch_size"]
    settings.DOC_BULK_SIZE = request["doc_bulk_size"]
    return credits


def qdrant_connection(gateway_url, transport=None):
    """The fork's real QdrantConnection, built without its connecting
    constructor, with a real REST client pointed at the Go gateway. Query mode
    passes its own httpx transport (request token, refusal marker)."""
    import logging

    from qdrant_client import QdrantClient
    from rag.utils.qdrant_conn import QdrantConnection

    conn = object.__new__(QdrantConnection)
    conn.logger = logging.getLogger("ragflow.qdrant_conn")
    conn.prefer_grpc = False
    conn.timeout = 60
    conn.url = gateway_url.rstrip("/") + "/qdrant"
    extra = {} if transport is None else {"transport": transport}
    conn.client = QdrantClient(url=conn.url, prefer_grpc=False, timeout=conn.timeout, check_compatibility=False, **extra)
    return conn


def _secret(path, code):
    """A trusted secret mount's text, or None when nothing is mounted."""
    import os
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as stream:
            return stream.read().strip()
    except OSError as error:
        raise BoundaryError(code) from error


def model_key():
    """The embedding/vision model API key; the lab's local Jina runtime takes none, so no mount
    means an empty key."""
    return _secret(MODEL_KEY_FILE, "model_key") or ""


def chat_model_key(mode):
    """The chat model API key, from its own secret and only for the chat model. Stub mode never reads
    the secret (a mounted real key is never sent to the stub): the fork's OpenAI-compatible client
    refuses an empty key, so the placeholder stands in. Cloud mode requires the secret, a non-empty
    file, and refuses otherwise: the placeholder is never sent to a real endpoint."""
    if mode == "stub":
        return CHAT_KEY_PLACEHOLDER
    if mode != "cloud":
        raise BoundaryError("chat_model_mode")
    key = _secret(CHAT_KEY_FILE, "chat_model_key")
    if not key:
        raise BoundaryError("chat_model_key")
    return key


def chat_model_lookup(request):
    """resolve_model_config for the TOC step (task_handler._build_toc), answered from the request:
    exactly the tenant's chat model, with the chat key injected; every other lookup denies."""
    scope = request["scope"]
    chat = request["chat_model_config"]
    config = {key: value for key, value in chat.items() if key not in ("ref", "mode")}

    def resolve(tenant_id, model_type, model_ref):
        if tenant_id != scope["tenant_id"]:
            raise SideEffectDenied("tenant_scope")
        if getattr(model_type, "value", model_type) != CHAT_MODEL_TYPE:
            raise SideEffectDenied("chat_model_type")
        if model_ref != chat["ref"]:
            raise SideEffectDenied("chat_model_ref")
        return dict(config, api_key=chat_model_key(chat["mode"]), model_type=CHAT_MODEL_TYPE)

    return resolve


def read_image_slot(request):
    """Validate a parse request's image slot (image_model_config, image_model_unresolvable) and its agreement with
    the task (the guard `figure_inputs`): exactly the documents the fork describes figures for (describes_figures on
    the task) carry Go's decision, a config or the unresolvable flag, never both; any other document carries
    neither. A task with a tenant_img2txt_id is refused: the fork would take its id step into the denied lookup.
    A config is the chat slot's shape with model_type vision and the task's img2txt_id as ref; cloud mode needs its
    key before any work."""
    config, unresolvable, task = request["image_model_config"], request["image_model_unresolvable"], request["task"]
    if type(unresolvable) is not bool:
        raise BoundaryError("image_model_unresolvable")
    if task.get("tenant_img2txt_id"):
        raise BoundaryError("task_tenant_img2txt_id")
    figures = describes_figures(task.get("parser_id"), task.get("type"), task.get("name"), task.get("parser_config"),
                                task.get("img2txt_id"))
    if (config is not None and unresolvable) or figures != (config is not None or unresolvable):
        raise BoundaryError("figure_inputs")
    if config is None:
        return
    if not isinstance(config, dict):
        raise BoundaryError("image_model_config")
    for named, code in IMAGE_MODEL_REFUSED:
        if named in config:
            raise BoundaryError(code)
    if not CHAT_MODEL_FIELDS <= set(config) or set(config) - CHAT_MODEL_FIELDS - CHAT_MODEL_OPTIONAL:
        raise BoundaryError("image_model_config")
    if config["model_type"] != IMAGE_MODEL_TYPE:
        raise BoundaryError("image_model_type")
    if config["mode"] not in CHAT_MODES:
        raise BoundaryError("image_model_mode")
    ref = config["ref"]
    if not isinstance(ref, str) or not ref or len(ref) > 512:
        raise BoundaryError("image_model_config")
    if task.get("img2txt_id") != ref:
        raise BoundaryError("image_model_ref")
    for key in ("llm_factory", "llm_name", "api_base"):
        if not isinstance(config[key], str) or not config[key]:
            raise BoundaryError("image_model_config")
    for key in ("profile", "runtime_model_name"):
        if config.get(key) is not None and (not isinstance(config[key], str) or len(config[key]) > 512):
            raise BoundaryError("image_model_config")
    if config.get("is_tools") is not None and type(config["is_tools"]) is not bool:
        raise BoundaryError("image_model_config")
    if type(config["max_tokens"]) is not int or config["max_tokens"] < 0:
        raise BoundaryError("image_model_config")
    _model_endpoint(config, ("http", "https"))
    # Cloud mode needs its key before any work: no placeholder ever stands in for a real endpoint's key.
    image_model_key(config["mode"])


def image_model_key(mode):
    """The image model API key, from its own secret and only for the image model: stub mode never reads it (the
    placeholder stands in, as for the chat model); cloud mode requires a non-empty file."""
    if mode == "stub":
        return CHAT_KEY_PLACEHOLDER
    if mode != "cloud":
        raise BoundaryError("image_model_mode")
    key = _secret(IMAGE_KEY_FILE, "image_model_key")
    if not key:
        raise BoundaryError("image_model_key")
    return key


def read_chat_slot(request):
    """Validate a parse request's chat slot (chat_model_config) and its agreement with the task (the guard
    `extras_inputs`, P-PARSERS T2 design section 6): tag sets are refused first; exactly the tasks that run a chat
    extra (keywords, questions, metadata: the fork's gates) carry Go's model, and its ref is the fork's effective id
    (the document's parser_config.llm_id, else the task's)."""
    from canonical import chat_llm_id, llm_extras
    chat, task = request["chat_model_config"], request["task"]
    extras = llm_extras(task["parser_config"], task["kb_parser_config"])
    if extras.tags:
        raise BoundaryError("unsupported_model_capability")
    if extras.needs_chat != (chat is not None):
        raise BoundaryError("extras_inputs")
    if chat is not None:
        check_chat_config(chat, chat_llm_id(task["parser_config"], task.get("llm_id")))


def chat_endpoint(request):
    """The chat model's host:port a parse request admits, or None without a config."""
    config = request["chat_model_config"]
    return None if config is None else _model_endpoint(config, ("http", "https"))


def image_endpoint(request):
    """The image model's host:port a parse request admits, or None without a config."""
    config = request["image_model_config"]
    return None if config is None else _model_endpoint(config, ("http", "https"))


def image_model_lookup(request, original):
    """resolve_model_config for figure description (tenant_model_service.get_tenant_default_model_by_type's last
    step, read from that module's globals at call time), answered from the request for exactly this tenant, the
    VISION type (or its legacy name image2text) and the task's img2txt_id: the slot's config with the image key and
    model_type vision, or the fork's LookupError for a default Go found unresolvable. Every other call goes to the
    original function unchanged."""
    scope, task = request["scope"], request["task"]
    config, unresolvable = request["image_model_config"], request["image_model_unresolvable"]

    def resolve(tenant_id, model_type, model_ref):
        if (tenant_id != scope["tenant_id"] or getattr(model_type, "value", model_type) not in (IMAGE_MODEL_TYPE, "image2text")
                or model_ref != task.get("img2txt_id")):
            return original(tenant_id, model_type, model_ref)
        if unresolvable:
            raise LookupError("the tenant's image model is not resolvable (Go's resolution)")
        resolved = {key: value for key, value in config.items() if key not in ("ref", "mode")}
        return dict(resolved, api_key=image_model_key(config["mode"]), model_type=IMAGE_MODEL_TYPE)

    return resolve


class LLMCacheAdapters:
    """The fork's get_llm_cache / set_llm_cache (rag/graphrag/utils.py:201-232) over the gateway's
    scoped cache route, with the same signatures. The inputs are encoded strictly as UTF-8 first
    and an encoding error propagates, as the fork's own encode does before Redis is reached; only
    transport and gateway errors are swallowed, logged and counted (the fork's Redis wrapper
    swallows every error). The key is never named here: Go derives it from the inputs.
    `is_error_answer` is the fork's own _is_llm_error_answer (F-T-3): a stored error answer is a
    miss and an error answer is never written."""

    def __init__(self, gateway, is_error_answer):
        self.gateway = gateway
        self.is_error_answer = is_error_answer
        self.errors = 0
        self._lock = threading.Lock()

    def _failed(self, operation, error):
        with self._lock:
            self.errors += 1
        logging.getLogger("ragflow.llm_cache").warning("LLM cache %s failed: %s", operation, type(error).__name__)

    @staticmethod
    def _inputs(llmnm, txt, history, genconf):
        # str() of each argument, then the strict encode of the fork's concatenation, part by part.
        return [str(part).encode("utf-8") for part in (llmnm, txt, history, genconf)]

    def get(self, llmnm, txt, history, genconf):
        parts = self._inputs(llmnm, txt, history, genconf)
        try:
            answer = self.gateway.llm_cache("GET", parts)
            value = answer["value"] if answer["hit"] else None
            if value is not None and not isinstance(value, str):
                raise GatewayError(0)
        except Exception as error:
            self._failed("get", error)
            return None
        # `if not bin: return None`: an empty stored value is a miss, and so is a cached error answer.
        if not value or self.is_error_answer(value):
            return None
        return value

    def set(self, llmnm, txt, v, history, genconf):
        if self.is_error_answer(v):
            logging.warning("LLM cache: not caching an error answer for %s", llmnm)
            return None
        parts = self._inputs(llmnm, txt, history, genconf)
        parts.append(v.encode("utf-8"))
        try:
            answer = self.gateway.llm_cache("PUT", parts)
            # Go answers {"stored": true} for a write it made; anything else is an uncached answer.
            if not isinstance(answer, dict) or answer.get("stored") is not True:
                raise GatewayError(0)
        except Exception as error:
            self._failed("set", error)
        return None


def install_chat_adapters(request, gateway, graphrag_utils):
    """The TOC step's chat-model side effects, replaced by name at the function boundary
    (gen_json imports both cache names at call time). REDIS_CONN is not touched. Without a chat
    config nothing is replaced and the fork's Redis stays denied by the audit hook. Returns the
    cache adapters (their error count goes into the result), or None."""
    if request["chat_model_config"] is None:
        return None
    cache = LLMCacheAdapters(gateway, graphrag_utils._is_llm_error_answer)
    graphrag_utils.get_llm_cache = cache.get
    graphrag_utils.set_llm_cache = cache.set
    return cache


def install_chat_resolver(request, task_handler):
    """resolve_model_config in task_handler's namespace answers the tenant's chat model from the
    request; LLMBundle (patched by install_adapters at the constructor boundary) builds from it."""
    task_handler.resolve_model_config = chat_model_lookup(request)


def set_task_language(ctx, rag_tokenizer):
    """The tokenizer language of this task (Gate SV-a, L13; fork F-Q-15).

    The fork's TaskHandler.handle sets it once, at its start (task_handler.py:218-220): the language
    is a ContextVar (rag_tokenizer.py), so it holds for the task's context and the threads
    thread_pool_exec and asyncio.to_thread run with a copy of it (the TOC thread among them). Index
    mode runs no TaskHandler, so it sets the same value before embed_chunks: the text sparse vector
    (embed_chunks), the insert's text_lexical vector and the TOC thread then tokenise as the fork's
    task does. A language without a stemmer, or an absent one (TaskContext's default "Chinese"),
    resets to the English default, as in the fork."""
    rag_tokenizer.tokenizer.set_language(ctx.language)


async def index(request, binary=None):
    """Embed, create the collection and insert, in the fork worker's order; then,
    for a range with vision, the fork's vision step (task_handler.py:1023-1054); and for a
    range with a chat model the fork's TOC step (task_handler.py:1007-1011, 1070-1073)."""
    from canonical_bootstrap import build_recording_context, load_index_modules
    modules = load_index_modules()
    executor = modules["executor"]
    from common import settings
    from rag.utils import vision_rag
    # Refusals that need the fork's own config resolution come before any work.
    vision = vision_decision(request, executor, vision_rag)
    gateway = Gateway(request["gateway_url"])
    credits = install_adapters(request, gateway)
    set_engine_settings(settings, request["settings"]["qdrant"])
    cache = None
    if request["chat_model_config"] is not None:
        from rag.graphrag import utils as graphrag_utils
        cache = install_chat_adapters(request, gateway, graphrag_utils)
        install_chat_resolver(request, modules["task_handler"])
    task_context = modules["task_context"]
    recorder = ProgressRecorder()
    with build_recording_context():
        recording = modules["recording_context"].get_recording_context()
        # task_handler.py:995-996: the fork overwrites its raw task's llm_id with the effective id, in place, before the
        # TOC step reads it (P-PARSERS T2 U9); the fork's later steps get the same task object.
        request["task"]["llm_id"] = effective_llm_id(request["task"])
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
        set_task_language(ctx, modules["rag_tokenizer"])
        toc_thread = None
        try:
            model_config = dict(request["model_config"], api_key=model_key(), model_type="embedding")
            model = modules["llm_service"].LLMBundle(request["task"]["tenant_id"], model_config,
                                                     lang=request["task"].get("language", "English"))
            events = EmbeddingEvents(model)
            token_count, vector_size = await modules["embedding_service"].EmbeddingService(ctx).embed_chunks(
                chunks, model, ctx.parser_config)
            handler = modules["task_handler"].TaskHandler(ctx)
            if ctx.parser_id.lower() == "naive" and ctx.parser_config.get("toc_extraction", False):
                # task_handler.py:1008-1011: the TOC is built, concurrently with the insert below, from a
                # shallow snapshot of the chunks, so neither the insert nor the vision step's stamp reaches it.
                toc_thread = asyncio.create_task(asyncio.to_thread(handler._build_toc, ctx, [dict(c) for c in chunks],
                                                                   ctx.progress_cb))
            settings.docStoreConn = qdrant_connection(request["gateway_url"])
            settings.docStoreConn.create_idx(request["collection"], request["scope"]["kb_id"], vector_size,
                                             request["task"].get("parser_id"))
            chunk_service = modules["chunk_service"].ChunkService(ctx)
            inserted = await chunk_service.insert_chunks(
                request["task"]["id"], request["scope"]["tenant_id"], request["scope"]["kb_id"], chunks)
            recorder.check()
            if not inserted:
                raise BoundaryError("insert_failed")
        except Exception as error:
            # A negative progress ends the range as a parser failure, whatever
            # the fork raised after reporting it (the text path's code).
            if toc_thread is not None:
                toc_thread.cancel()
            if recorder.failed:
                raise SideEffectDenied("parser_failure") from error
            raise
        region_skips = None
        try:
            if vision is not None:
                from api.db.services.tenant_llm_service import TenantLLMService
                install_vision_adapters(request, executor, TenantLLMService)
                try:
                    # The same chunks object the text insert mutated, and the same task dict; it returns
                    # the region-image skip report the result carries.
                    region_skips = await executor.run_vision_sidecar(
                        ctx.raw_task, binary, chunks, ctx.progress_cb, task_tenant_id=ctx.tenant_id,
                        task_dataset_id=ctx.kb_id, task_doc_id=ctx.doc_id, inserted_text_chunks=True)
                except Exception as error:
                    # The fork's handler already reported its own -1 text (carrying the region-skip count);
                    # the failure document keeps the last one, so report only an error the fork did not.
                    if not recorder.failed:
                        ctx.progress_cb(-1, msg=f"Vision indexing failed: {error}")
                    raise
                recorder.check()
            # task_handler.py:1070-1073: awaited after the text insert and the vision step; an
            # exception of the TOC build (an unresolvable chat model, a denied side effect, the
            # empty page_num_int sort) escapes here and fails the range, as it fails the fork's task.
            toc_chunk = await handler._process_toc_thread(toc_thread)
            toc_inserted = False
            if toc_chunk:
                toc_inserted = await modules["post_processor"].PostProcessor(ctx).insert_toc_chunk(toc_chunk, chunk_service)
                recorder.check()
        except BaseException:
            if toc_thread is not None:
                toc_thread.cancel()
            raise
        outcome = {"token_count": token_count, "vector_size": vector_size,
                   "chunk_count": len({c["id"] for c in chunks}), "embedding_events": events.events}
        if credits.totals:
            outcome["credit"] = credits.report()
        if toc_inserted:
            # The TOC chunk the fork inserted and credited (insert_toc_chunk: +1 chunk, 0 tokens).
            if "toc" not in credits.totals:
                raise BoundaryError("toc_credit")
            chunk_num, token_num = credits.totals["toc"]
            outcome["toc"] = {"id": toc_chunk["id"], "chunk_num": chunk_num, "token_num": token_num}
        if cache is not None:
            outcome["cache_errors"] = cache.errors
        if vision is not None:
            outcome["vision_region_skips"] = region_skips
        return outcome


def region_skips_valid(skips):
    """run_vision_sidecar's report: exactly the three counts, non-negative ints,
    skipped_without_text <= skipped <= candidates."""
    return isinstance(skips, dict) and set(skips) == {"candidates", "skipped", "skipped_without_text"} \
        and all(type(skips[key]) is int and skips[key] >= 0 for key in skips) \
        and skips["skipped_without_text"] <= skips["skipped"] <= skips["candidates"]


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
    if request["chat_model_config"] is not None:
        # Present exactly for a request with a chat model; the acceptance runs assert it is 0.
        result.setdefault("cache_errors", 0)
        if type(result["cache_errors"]) is not int or result["cache_errors"] < 0:
            raise BoundaryError("cache_errors")
    toc = result.get("toc")
    if toc is not None:
        # Present only for a request with a chat model, and only for a TOC chunk the fork inserted
        # and credited: the credit field carries the same totals.
        if request["chat_model_config"] is None or not isinstance(toc, dict) or set(toc) != {"id", "chunk_num", "token_num"} \
                or not isinstance(toc["id"], str) or not toc["id"] \
                or any(type(toc[key]) is not int or toc[key] < 0 for key in ("chunk_num", "token_num")) \
                or result.get("credit") != {"toc": {"chunk_num": toc["chunk_num"], "token_num": toc["token_num"]}}:
            raise BoundaryError("toc")
    # Present exactly for a range that ran the vision step: vision admitted and chunks to index (an empty
    # range returns before it); zeros included. A missing report there is refused, not dropped.
    vision_ran = request["vision_model_config"] is not None and result["chunk_count"] > 0
    if vision_ran != ("vision_region_skips" in result) or (vision_ran and not region_skips_valid(result["vision_region_skips"])):
        raise BoundaryError("vision_region_skips")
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
    embedding model, and the vision and chat models when they are different endpoints."""
    gateway = urlsplit(request["gateway_url"])
    pairs = [(gateway.hostname, gateway.port or 80), _model_endpoint(request["model_config"])]
    if request["vision_model_config"] is not None:
        pair = _model_endpoint(request["vision_model_config"])
        if pair not in pairs:
            pairs.append(pair)
    if request["chat_model_config"] is not None:
        pair = _model_endpoint(request["chat_model_config"], ("http", "https"))
        if pair not in pairs:
            pairs.append(pair)
    return pairs


__all__ = ["SCHEMA", "INDEX_MAX_INPUT", "read_index_request", "index", "serialize_index_result", "endpoints",
           "install_model_construction", "set_task_language",
           "install_adapters", "install_vision_adapters", "install_chat_adapters", "install_chat_resolver", "chat_model_lookup",
           "chat_model_key", "read_image_slot", "image_model_key", "image_endpoint", "image_model_lookup",
           "toc_requested", "LLMCacheAdapters", "cache_frame", "vision_decision", "set_engine_settings", "qdrant_connection",
           "EmbeddingEvents", "Gateway", "Storage", "ProgressRecorder", "sys"]
