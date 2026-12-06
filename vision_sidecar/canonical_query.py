"""Query mode (fork-query.v1): the fork's retrieval core in a long-lived worker.

Gate Q1 (docs/develop/audits/go_query_seam_20261008/gate_q1_plan_v2*.md). The Go API process starts
`/lab-python/bin/python -B /sidecar/canonical_query.py` once and exchanges length-prefixed JSON frames on
stdin/stdout (QUERY.md). Per request the worker runs what the fork's `POST /api/v1/retrieval` runs inside its
`try:` for the admitted scope (chunk_api.py:531-597): `Dealer.retrieval`, `retrieval_by_children`, `vector`
popped. Go owns the route shell (request decoding, validation, authorization, model resolution, response
mapping). Every store read goes through Go's read gateway under the request's token; nothing here writes.
The worker also answers `embedding_check` frames (F-SET-4 v2): the fork's check_embedding verdict on Go's
sample dicts with the candidate model (fork_embedding_check.py); that operation reads no store.
"""
import asyncio
import copy
import json
import logging
import math
import os
import re
import resource
import sys
import time
from urllib.parse import urlsplit

from canonical import BoundaryError, Closed, MAX_OBJECT_BYTES, MAX_OUTPUT, SideEffectDenied, _constant, _pairs, \
    fields, finite_tree, generation_fields, identifier
import canonical_index as ci

PROTOCOL = "fork-query.v1"
# A request frame carries rows, model configs and ids, never a source; the result frame carries the ranks.
MAX_FRAME = 16 * 1024 * 1024
MAX_ALLOW = 16
MAX_KBS = 1024
MAX_DOCUMENTS = 10000
TOKEN_HEADER = "X-Lab-Token"
REFUSAL_HEADER = "X-Lab-Refusal"
TOKEN = re.compile(r"[A-Za-z0-9._~+/=-]{16,512}")
HOST = re.compile(r"[A-Za-z0-9.-]{1,253}")
REFUSAL_CODE = re.compile(r"[a-z_]{1,64}")
# vision_generation: the row's knowledgebase.vision_generation, the generation the core names the dataset's vision
# collection with (search.annotate_group_displays, get_vision_generations; P-RC267 U4).
KB_FIELDS = ("id", "tenant_id", "status", "embd_id", "tenant_embd_id", "permission", "parser_config", "name",
             "language", "pagerank", "vision_generation")
REQUEST_FIELDS = ("type", "request_id", "token", "tenant_ids", "kbs", "documents", "models", "params")
MODEL_ROLES = ("embedding", "vision", "sparse", "rerank")
PARAM_FIELDS = ("question", "page", "size", "similarity_threshold", "vector_similarity_weight", "doc_ids",
                "knn_top_k", "knn_num_candidates", "highlight", "rerank_candidates_count",
                "include_knowledge_compilation")
MODEL_DENIED = ("api_key", "api_key_payload")
# The rerank model's own key (admitted by the audit hook in query mode only). The embedding/vision key
# (canonical_index.MODEL_KEY_FILE) is never sent to the rerank endpoint, nor this one to the others.
RERANK_KEY_FILE = "/run/secrets/rerank-model-api-key"
# tenant_model_service lookups the admitted path never makes (the route's model resolution is Go's);
# vision by name is answered from the request, the legacy vision id path is refused by name.
DENIED_LOOKUPS = ("get_model_config_by_id", "get_model_config_from_provider_instance", "resolve_model_config",
                  "get_tenant_default_model_by_type", "get_composite_model_name_by_ids")

# RC-21 (QUERY.md "result"): the fork's own fallback WARNINGs in Dealer._rerank_candidates_post_fusion.
RERANK_FUNCTION = "_rerank_candidates_post_fusion"
RERANK_FALLBACKS = {
    "Post-fusion multimodal rerank failed (%s); falling back to RRF order. "
    "Downstream mode selection may differ from rerank-success runs because "
    "RRF top-N ordering is not cross-encoder calibrated. Fix the rerank "
    "endpoint to restore consistent mode selection.": "multimodal",
    "Post-fusion cross-encoder rerank failed (%s); falling back to RRF order.": "cross_encoder",
}


class GatewayRefused(BaseException):
    """The read gateway refused a request (HTTP 403 with X-Lab-Refusal). A BaseException, like
    SideEffectDenied: the fork's `except Exception` swallow sites cannot turn a refusal into an empty or
    partial answer. Backend failures stay ordinary exceptions, so the fork's `_retry` and swallow behaviour
    is unchanged for them."""


# ---------------------------------------------------------------- frames
def read_exact(fd, size):
    """Exactly `size` bytes; None on EOF before the first byte, BoundaryError on EOF inside."""
    parts, have = [], 0
    while have < size:
        chunk = os.read(fd, min(size - have, 1 << 20))
        if not chunk:
            if have == 0:
                return None
            raise BoundaryError("frame_truncated")
        parts.append(chunk)
        have += len(chunk)
    return b"".join(parts)


def decode_frame(body):
    try:
        value = json.loads(body.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=_constant)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise BoundaryError("invalid_json") from error
    finite_tree(value)
    if not isinstance(value, dict):
        raise BoundaryError("frame_type")
    return value


def read_frame(fd, limit=MAX_FRAME):
    """One frame (4-byte big-endian length + UTF-8 JSON object), or None at a clean EOF."""
    header = read_exact(fd, 4)
    if header is None:
        return None
    if len(header) != 4:
        raise BoundaryError("frame_truncated")
    size = int.from_bytes(header, "big")
    if size == 0 or size > limit:
        raise BoundaryError("frame_limit")
    body = read_exact(fd, size)
    if body is None:
        raise BoundaryError("frame_truncated")
    return decode_frame(body)


def encode_frame(value):
    try:
        blob = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except UnicodeEncodeError as error:
        # A lone surrogate (json.loads admits "\ud800") has no UTF-8 form; before ValueError, its base class.
        raise BoundaryError("output_encoding") from error
    except ValueError as error:
        raise BoundaryError("output_nonfinite") from error
    except TypeError as error:
        raise BoundaryError("output_type") from error
    if len(blob) > MAX_OUTPUT:
        raise BoundaryError("output_limit")
    return len(blob).to_bytes(4, "big") + blob


def write_frame(fd, blob):
    view = memoryview(blob)
    while view:
        written = os.write(fd, view)
        view = view[written:]


# ---------------------------------------------------------------- start frame
def read_start(frame):
    fields(frame, ("type", "gateway_url", "allow", "settings"))
    if frame["type"] != "start":
        raise BoundaryError("start_frame")
    url = frame["gateway_url"]
    if not isinstance(url, str) or len(url) > 512:
        raise BoundaryError("gateway_url")
    gateway = urlsplit(url)
    if gateway.scheme != "http" or not gateway.hostname or gateway.path not in ("", "/") or gateway.query \
            or gateway.fragment or gateway.username or gateway.password:
        raise BoundaryError("gateway_url")
    try:
        gateway_pair = (gateway.hostname, gateway.port or 80)
    except ValueError as error:
        raise BoundaryError("gateway_url") from error
    allow = frame["allow"]
    if not isinstance(allow, list) or not 1 <= len(allow) <= MAX_ALLOW:
        raise BoundaryError("allow")
    pairs = []
    for pair in allow:
        if not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str) or not HOST.fullmatch(pair[0]) \
                or type(pair[1]) is not int or not 1 <= pair[1] <= 65535 or tuple(pair) in pairs:
            raise BoundaryError("allow")
        pairs.append(tuple(pair))
    if gateway_pair not in pairs:
        raise BoundaryError("gateway_endpoint")
    from canonical_bootstrap import read_settings
    return {"gateway_url": url.rstrip("/"), "allow": pairs, "qdrant": read_settings(frame["settings"])}


# ---------------------------------------------------------------- request frame
def _text(value, limit=512, empty=False):
    return isinstance(value, str) and (empty or value) and len(value) <= limit


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _positive_int(value):
    return type(value) is int and value > 0


def _model_config(cfg, model_type, code):
    """A credential-free text model config in index mode's model_config shape; returns its endpoint."""
    if not isinstance(cfg, dict):
        raise BoundaryError(code)
    if any(name in cfg for name in MODEL_DENIED):
        raise BoundaryError(code + "_credential")
    if "id" in cfg:
        # Legacy tenant_llm ids carry usage accounting (llm_service.py:224-236); Q1 admits none (plan v2.2).
        raise BoundaryError(code + "_id")
    if not ci.MODEL_FIELDS <= set(cfg) or set(cfg) - ci.MODEL_FIELDS - ci.MODEL_OPTIONAL:
        raise BoundaryError(code)
    if cfg["model_type"] != model_type:
        raise BoundaryError(code + "_type")
    for key in ("llm_factory", "llm_name", "api_base"):
        if not _text(cfg[key]):
            raise BoundaryError(code)
    for key in ("profile", "runtime_model_name"):
        if cfg.get(key) is not None and not _text(cfg[key], empty=True):
            raise BoundaryError(code)
    if cfg.get("is_tools") is not None and type(cfg["is_tools"]) is not bool:
        raise BoundaryError(code)
    if type(cfg["max_tokens"]) is not int or cfg["max_tokens"] < 0:
        raise BoundaryError(code)
    return ci._model_endpoint(cfg)


def _vision_config(cfg):
    """null, a vision config in index mode's shape, or {"lookup_error": text}: Go could not resolve the
    dataset's vision model, and the fork's lookup raises LookupError with that text (swallowed at
    search.py:446: the answer is text-only, as in the fork)."""
    if cfg is None:
        return None
    if isinstance(cfg, dict) and set(cfg) == {"lookup_error"}:
        if not _text(cfg["lookup_error"], limit=4096):
            raise BoundaryError("vision_model_config")
        return None
    return ci.read_vision_model_config(cfg)


def _sparse_config(cfg):
    if cfg is None:
        return
    fields(cfg, ("mode", "model_id"))
    if cfg["mode"] != "sentence_transformers" or cfg["model_id"] != ci.SPLADE_MODEL:
        raise BoundaryError("vision_sparse_refused")


def _rerank_config(cfg):
    """The rerank config without `needs_key` (Go's declaration that the reranker takes a key)."""
    return {key: value for key, value in cfg.items() if key != "needs_key"}


def read_request(frame, allow):
    """Validate a retrieve frame (structure only; the vision decision needs the fork, check_vision_models)."""
    fields(frame, REQUEST_FIELDS)
    identifier(frame["request_id"])
    if not isinstance(frame["token"], str) or not TOKEN.fullmatch(frame["token"]):
        raise BoundaryError("token")
    tenants = frame["tenant_ids"]
    if not isinstance(tenants, list) or not tenants:
        raise BoundaryError("tenant_ids")
    for tenant in tenants:
        identifier(tenant)
    read_kbs(frame["kbs"], tenants)
    # The fork's order (F-Q-10): dict.fromkeys over get_by_ids' rows, first appearance over the kbs in id order.
    if tenants != list(dict.fromkeys(kb["tenant_id"] for kb in sorted(frame["kbs"], key=lambda kb: kb["id"]))):
        raise BoundaryError("tenant_order")
    documents = frame["documents"]
    if documents is not None:
        if not isinstance(documents, list) or not 1 <= len(documents) <= MAX_DOCUMENTS:
            raise BoundaryError("documents")
        for doc_id in documents:
            identifier(doc_id)
    models = frame["models"]
    fields(models, MODEL_ROLES)
    endpoints = [_model_config(models["embedding"], "embedding", "embedding_model_config")]
    vision_endpoint = _vision_config(models["vision"])
    if vision_endpoint is not None:
        endpoints.append(vision_endpoint)
    _sparse_config(models["sparse"])
    rerank = models["rerank"]
    if rerank is not None:
        if not isinstance(rerank, dict) or type(rerank.get("needs_key")) is not bool:
            raise BoundaryError("rerank_model_config")
        endpoints.append(_model_config(_rerank_config(rerank), "rerank", "rerank_model_config"))
    if any(pair not in allow for pair in endpoints):
        raise BoundaryError("model_endpoint")
    params = frame["params"]
    fields(params, PARAM_FIELDS)
    question = params["question"]
    if not isinstance(question, str) or not question or question != question.strip():
        raise BoundaryError("question")
    if type(params["page"]) is not int or params["page"] < 1:
        raise BoundaryError("page")
    if type(params["size"]) is not int or not 1 <= params["size"] <= 100:
        raise BoundaryError("size")
    for key in ("similarity_threshold", "vector_similarity_weight"):
        if not _number(params[key]):
            raise BoundaryError(key)
    if params["doc_ids"] != documents:
        raise BoundaryError("doc_ids")
    if not _positive_int(params["knn_top_k"]):
        raise BoundaryError("knn_top_k")
    if type(params["knn_num_candidates"]) is not int or params["knn_num_candidates"] < params["knn_top_k"]:
        raise BoundaryError("knn_num_candidates")
    for key in ("highlight", "include_knowledge_compilation"):
        if type(params[key]) is not bool:
            raise BoundaryError(key)
    if params["rerank_candidates_count"] is not None and not _positive_int(params["rerank_candidates_count"]):
        raise BoundaryError("rerank_candidates_count")
    return frame


CHECK_FIELDS = ("type", "request_id", "kb", "embd_id", "model", "samples")
SAMPLE_FIELDS = ("chunk_id", "kb_id", "doc_id", "doc_name", "vector_field", "vector_dim", "vector", "page_num_int",
                 "position_int", "top_int", "content_with_weight", "question_kwd")
# random.sample(range(min(total, 1000)), n): the fork's sampler never draws more.
MAX_SAMPLES = 1000


def _optional_text(value):
    return value is None or isinstance(value, str)


def read_check(frame, allow):
    """Validate an embedding_check frame: the dataset, the candidate's ref and credential-free config (an
    endpoint of the start frame's allow list), and the sample dicts of sample_random_chunks_with_vectors
    (dataset_api_service.py:1906-1919) with the JSON types the copied verdict reads; the fields the fork leaves
    as `full_doc.get(...)` may be null."""
    fields(frame, CHECK_FIELDS)
    identifier(frame["request_id"])
    kb = frame["kb"]
    fields(kb, ("id", "tenant_id"))
    identifier(kb["id"])
    identifier(kb["tenant_id"])
    if not _text(frame["embd_id"], limit=1024):
        raise BoundaryError("embd_id")
    if _model_config(frame["model"], "embedding", "embedding_model_config") not in allow:
        raise BoundaryError("model_endpoint")
    samples = frame["samples"]
    if not isinstance(samples, list) or len(samples) > MAX_SAMPLES:
        raise BoundaryError("embedding_check_samples")
    for sample in samples:
        if not isinstance(sample, dict) or set(sample) != set(SAMPLE_FIELDS):
            raise BoundaryError("embedding_check_samples")
        vector = sample["vector"]
        question = sample["question_kwd"]
        if not _text(sample["chunk_id"], limit=1024) or sample["kb_id"] != kb["id"] \
                or not all(_optional_text(sample[key]) for key in ("doc_id", "doc_name", "vector_field")) \
                or not isinstance(vector, list) or not all(_number(x) for x in vector) \
                or type(sample["vector_dim"]) is not int or sample["vector_dim"] != len(vector) \
                or not isinstance(sample["content_with_weight"], str) \
                or not isinstance(question, list) or not all(isinstance(q, str) for q in question):
            raise BoundaryError("embedding_check_samples")
    return frame


def read_kbs(kbs, tenants):
    """The delegated dataset rows (QUERY.md kb rows) of the request's ordered tenants; shared with answer mode."""
    if not isinstance(kbs, list) or not 1 <= len(kbs) <= MAX_KBS:
        raise BoundaryError("kbs")
    seen = set()
    for kb in kbs:
        generation_fields(kb, KB_FIELDS)
        identifier(kb["id"])
        if kb["id"] in seen:
            raise BoundaryError("kbs")
        seen.add(kb["id"])
        if kb["tenant_id"] not in tenants:
            raise BoundaryError("kb_tenant")
        if kb["status"] != "1":
            raise BoundaryError("kb_status")
        if not isinstance(kb["parser_config"], dict):
            raise BoundaryError("kb_parser_config")
        # label_question returns None exactly when no dataset has truthy tag_kb_ids (tag.py:123-143);
        # datasets with tag KBs are refused in the Go shell, so rank_feature is always None here.
        if kb["parser_config"].get("tag_kb_ids"):
            raise BoundaryError("tag_kb_ids")
        for key in ("embd_id", "permission", "name", "language"):
            if not _text(kb[key], limit=1024, empty=True):
                raise BoundaryError("kbs")
        if kb["tenant_embd_id"] is not None and type(kb["tenant_embd_id"]) is not int and not _text(kb["tenant_embd_id"], empty=True):
            raise BoundaryError("kbs")
        if not _number(kb["pagerank"]):
            raise BoundaryError("kbs")
    if {kb["tenant_id"] for kb in kbs} != set(tenants):
        raise BoundaryError("tenant_ids")


def read_model_keys():
    """The model keys, read once at worker start (an unreadable mount is a start-up failure, never a
    BoundaryError inside a fork swallow site such as search.py:445-454). No mount = empty key."""
    return {"model": ci.model_key(), "rerank": ci._secret(RERANK_KEY_FILE, "rerank_model_key") or ""}


def check_keys(request, keys):
    """A reranker Go declares as keyed needs the rerank key: without it the fork's rerank would fail
    (401) inside its swallow (search.py:2100-2115) and answer the unreranked order with code 0."""
    rerank = request["models"]["rerank"]
    if rerank is not None and rerank["needs_key"] and not keys["rerank"]:
        raise BoundaryError("rerank_model_key")


def check_vision_models(request, vision_rag):
    """The fork's vision decision (search.py:460-504, with the fork's own predicates) over the delegated
    rows in KnowledgebaseService.get_by_ids order (primary key, as the adapter answers): Go's models must
    agree with it. A mismatch is refused by name before any work; inside the run the lookup would be
    swallowed at search.py:494-503 into a text-only answer."""
    models = request["models"]
    rows = sorted(request["kbs"], key=lambda kb: kb["id"])
    configs = [kb["parser_config"] for kb in rows if vision_rag.is_vision_enabled(kb["parser_config"])]
    consistent = False
    if configs:
        # The fork's id set (search.py:472): a row naming no model adds "", a list or dict id is its str().
        vision_ids = {str(cfg.get("vision_retrieval_id") or cfg.get("tenant_vision_retrieval_id") or "")
                      for cfg in configs}
        modes = {vision_rag.vision_sparse_mode(cfg) for cfg in configs}
        sparse_ids = {vision_rag.vision_sparse_model_id(cfg) or "" for cfg in configs}
        consistent = "" not in vision_ids and len(vision_ids) == 1 and len(modes) == 1 and len(sparse_ids) == 1
    if not consistent:
        # No vision dataset, or a VisionSettingsConflict (F-Q-4: a row without a model, or differing vision
        # settings), which the run raises (code 100): no vision model is expected.
        if models["vision"] is not None or models["sparse"] is not None:
            raise BoundaryError("vision_models_unexpected")
        return
    first = configs[0]
    vision = models["vision"]
    if vision is None:
        raise BoundaryError("vision_model_missing")
    if "ref" in vision and vision["ref"] != first.get("vision_retrieval_id"):
        raise BoundaryError("vision_model_ref")
    mode = vision_rag.vision_sparse_mode(first)
    expected = None if mode == "off" else {"mode": mode, "model_id": vision_rag.vision_sparse_model_id(first)}
    if models["sparse"] != expected:
        raise BoundaryError("vision_sparse_mismatch")


# ---------------------------------------------------------------- the request binding
class Binding:
    """The request being served. One request at a time per worker; adapters read it from any thread."""

    def __init__(self, request):
        self.token = request["token"]
        self.tenant_ids = list(request["tenant_ids"])
        self.models = request["models"]
        self.rows = {kb["id"]: KbRow(kb) for kb in request["kbs"]}


_BOUND: dict[str, Binding | None] = {"current": None}


def current():
    binding = _BOUND["current"]
    if binding is None:
        raise SideEffectDenied("query_unbound")
    return binding


class KbRow:
    """A knowledgebase row with exactly the delegated columns; any other read denies."""

    def __init__(self, row):
        for name in KB_FIELDS:
            object.__setattr__(self, name, copy.deepcopy(row[name]))

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        raise SideEffectDenied("kb_field")

    def __setattr__(self, name, value):
        raise SideEffectDenied("kb_write")


class Rows(list):
    def dicts(self):
        return list(self)


# ---------------------------------------------------------------- gateway transport and reads
def make_transport():
    """The worker's one httpx transport: adds the bound request's token to every gateway request and
    turns the gateway's refusal marker into GatewayRefused. Every other answer passes through untouched."""
    import httpx

    class QueryTransport(httpx.HTTPTransport):
        def handle_request(self, request):
            request.headers[TOKEN_HEADER] = current().token
            response = super().handle_request(request)
            if response.status_code == 403 and REFUSAL_HEADER in response.headers:
                reason = response.headers.get(REFUSAL_HEADER, "")
                response.close()
                raise GatewayRefused(reason if REFUSAL_CODE.fullmatch(reason) else "refused")
            return response

    return QueryTransport()


class GatewayReads:
    """The read gateway's non-Qdrant routes: document existence and object reads."""

    def __init__(self, base, transport):
        import httpx
        self.base = base.rstrip("/")
        self.client = httpx.Client(transport=transport, timeout=60)

    def existing(self, doc_ids):
        response = self.client.post(self.base + "/documents/exists", json={"ids": doc_ids})
        if response.status_code != 200:
            raise RuntimeError("document existence read failed: HTTP %d" % response.status_code)
        body = response.json()
        if not isinstance(body, dict) or set(body) != {"exists"} or not isinstance(body["exists"], list) \
                or not set(body["exists"]) <= set(doc_ids):
            raise SideEffectDenied("gateway_answer")
        return body["exists"]

    def get_object(self, bucket, key):
        response = self.client.get(self.base + "/objects/get", params={"bucket": bucket, "key": key})
        if response.status_code != 200:
            raise RuntimeError("object read failed: HTTP %d" % response.status_code)
        if len(response.content) > MAX_OBJECT_BYTES:
            raise RuntimeError("object read failed: over the size limit")
        return response.content


class ObjectReader(Closed):
    """settings.STORAGE_IMPL in query mode: get only, for the delegated datasets' buckets (multimodal
    rerank image reads, base64_image.py:179). A failed read stays an ordinary exception, which the fork
    swallows per image; a refusal is GatewayRefused."""

    def __init__(self, reads):
        object.__setattr__(self, "reads", reads)

    def get(self, bucket, fnm, *args, **kwargs):
        if bucket not in current().rows:
            raise SideEffectDenied("object_scope")
        if not isinstance(fnm, str) or not ci.OBJECT_KEY.fullmatch(fnm):
            raise SideEffectDenied("object_key")
        return self.reads.get_object(bucket, fnm)


# ---------------------------------------------------------------- adapters (installed once)
def _deny(code):
    def denied(*args, **kwargs):
        raise SideEffectDenied(code)
    return denied


def install_kb_adapters(kb_service):
    """KnowledgebaseService.get_by_ids / get_by_id / get_vision_generations over the bound request's kb rows (the
    only source of the fork profile's parser_config and of the rows' vision generations); shared with answer mode."""
    def kb_get_by_ids(pids, cols=None):
        # `WHERE id IN (...)` without ORDER BY (common_service.py:322-333): one row per id in primary-key
        # order, as production MySQL answers it (range scan on PRIMARY).
        rows = current().rows
        out = Rows()
        for pid in sorted(dict.fromkeys(pids)):
            if pid not in rows:
                raise SideEffectDenied("kb_scope")
            out.append(rows[pid])
        return out

    def kb_get_by_id(pid):
        rows = current().rows
        if pid not in rows:
            raise SideEffectDenied("kb_scope")
        return True, rows[pid]

    def kb_vision_generations(kb_ids):
        # KnowledgebaseService.get_vision_generations (knowledgebase_service.py:495-500): empty ids are dropped, an
        # id without a row is omitted, no ids gives {}; the rows are the bound request's.
        rows = current().rows
        return {pid: rows[pid].vision_generation for pid in dict.fromkeys(k for k in (kb_ids or []) if k) if pid in rows}

    kb_service.get_by_ids = staticmethod(kb_get_by_ids)
    kb_service.get_by_id = staticmethod(kb_get_by_id)
    kb_service.get_vision_generations = staticmethod(kb_vision_generations)


def install_adapters(modules, reads, keys):
    """The retrieval core's crossings, served from the bound request or the gateway; never an algorithm."""
    install_kb_adapters(modules["knowledgebase_service"].KnowledgebaseService)

    def document_get_by_ids(pids, cols=None):
        current()
        ids = list(dict.fromkeys(pids))
        return Rows({"id": doc_id} for doc_id in reads.existing(ids)) if ids else Rows()

    modules["document_service"].DocumentService.get_by_ids = staticmethod(document_get_by_ids)

    tenant_llm = modules["tenant_llm_service"]
    ci.install_model_construction(tenant_llm.TenantLLMService, tenant_llm.TenantLangfuseService)
    tenant_llm.TenantLLMService.increase_usage_by_id = staticmethod(_deny("usage_accounting"))

    lookups = modules["tenant_model_service"]

    def vision_by_name(tenant_id, model_type, model_name):
        binding = current()
        if tenant_id not in binding.tenant_ids:
            raise SideEffectDenied("tenant_scope")
        if getattr(model_type, "value", model_type) != ci.VISION_MODEL_TYPE:
            raise SideEffectDenied("vision_model_type")
        vision = binding.models["vision"]
        if vision is None:
            raise SideEffectDenied("vision_model_ref")
        if "lookup_error" in vision:
            raise LookupError(vision["lookup_error"])
        if model_name != vision["ref"]:
            raise SideEffectDenied("vision_model_ref")
        # model_instance reads api_key; no id, so no usage accounting.
        config = {key: value for key, value in vision.items() if key != "ref"}
        return dict(config, api_key=keys["model"], model_type=ci.VISION_MODEL_TYPE)

    lookups.get_vision_model_config_by_name = vision_by_name
    for name in DENIED_LOOKUPS:
        setattr(lookups, name, _deny("vision_legacy_model" if name == "get_model_config_by_id" else "model_lookup"))

    vision_sparse = modules["vision_sparse"]
    narrowed = ci.sparse_lookup(lambda mode, model_name=None: vision_sparse.get_vision_sparse_model(mode, model_name))

    def sparse_model(mode, model_name=None):
        expected = current().models["sparse"]
        if (mode or "off").strip().lower() != "off" and (
                expected is None or ((mode or "").strip().lower(), model_name) != (expected["mode"], expected["model_id"])):
            raise SideEffectDenied("vision_sparse_refused")
        return narrowed(mode, model_name)

    # search.py binds the name at import (`from rag.utils.vision_sparse import get_vision_sparse_model`).
    modules["search"].get_vision_sparse_model = sparse_model


def configure(settings, search, conn, storage, qdrant):
    """The settings contract (plan v2.1 Q1-2), without init_settings(): the Qdrant engine flag, production's
    text sparse triple, one long-lived Dealer (its _doc_exists_cache survives requests, as in the fork) on
    the token-routing connection, the object adapter, and no KG retriever (refused path)."""
    settings.DOC_ENGINE_QDRANT = True
    settings.QDRANT = dict(qdrant)
    settings.retriever = search.Dealer(conn)
    settings.STORAGE_IMPL = storage
    settings.kg_retriever = None
    # The retrieval core reads no settings.docStoreConn; anything that does is outside the boundary.
    settings.docStoreConn = Closed()


# ---------------------------------------------------------------- RC-21 recorder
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


class Worker:
    def __init__(self, start):
        from canonical_bootstrap import load_query_modules
        from lab_imports import VENDOR
        self.allow = set(start["allow"])
        self.keys = read_model_keys()
        self.modules = load_query_modules()
        self.rerank_fallback = RerankFallbackRecorder((VENDOR / "rag/nlp/search.py").resolve())
        logging.getLogger().addHandler(self.rerank_fallback)
        transport = make_transport()
        conn = ci.qdrant_connection(start["gateway_url"], transport=transport)
        reads = GatewayReads(start["gateway_url"], transport)
        install_adapters(self.modules, reads, self.keys)
        import fork_embedding_check
        self.verdict = fork_embedding_check.check
        configure(self.modules["settings"], self.modules["search"], conn, ObjectReader(reads), start["qdrant"])
        # The inert config has no Redis section: the synonym dealer runs without realtime synonyms, as
        # production does (no kevin_synonyms key), and every Redis-reading branch is refused in Go.
        if self.modules["redis_conn"].REDIS_CONN.is_alive():
            raise BoundaryError("redis_reachable")

    async def retrieve(self, request, symbol_domains=None, by_children=True):
        """chunk_api.py:531-597 for the admitted scope, with Go's resolved models and ordered tenants. Probe mode
        (canonical_probe.py) passes the fork evaluation's symbol legs: `symbol_domains` (Dealer's alias leg) and
        `by_children=False` (the jobs' `_retrieve` applies no retrieval_by_children); query mode keeps both defaults."""
        settings = self.modules["settings"]
        bundle = self.modules["llm_service"].LLMBundle
        binding = current()
        kb_ids = [kb["id"] for kb in request["kbs"]]
        kb = binding.rows[kb_ids[0]]
        models = request["models"]
        embd_mdl = bundle(kb.tenant_id, dict(models["embedding"], api_key=self.keys["model"], model_type="embedding"))
        rerank_mdl = None
        if models["rerank"] is not None:
            rerank_mdl = bundle(kb.tenant_id, dict(_rerank_config(models["rerank"]), api_key=self.keys["rerank"],
                                                   model_type="rerank"))
        params = request["params"]
        doc_ids = params["doc_ids"]
        ranks = await settings.retriever.retrieval(
            params["question"],
            embd_mdl,
            list(request["tenant_ids"]),
            kb_ids,
            params["page"],
            params["size"],
            float(params["similarity_threshold"]),
            float(params["vector_similarity_weight"]),
            doc_ids=list(doc_ids) if doc_ids is not None else None,
            knn_top_k=params["knn_top_k"],
            knn_num_candidates=params["knn_num_candidates"],
            rerank_mdl=rerank_mdl,
            highlight=params["highlight"],
            # label_question(question, kbs) for datasets without tag_kb_ids (tag.py:123-143).
            rank_feature=None,
            trace_id="",
            must_not=None if params["include_knowledge_compilation"] else {"exists": "compile_kwd"},
            rerank_candidates_count=params["rerank_candidates_count"],
            symbol_domains=symbol_domains,
        )
        if by_children:
            ranks["chunks"] = settings.retriever.retrieval_by_children(ranks["chunks"], list(request["tenant_ids"]))
        for chunk in ranks["chunks"]:
            chunk.pop("vector", None)
        return ranks

    def embedding_check(self, frame, base):
        """check_embedding's verdict (dataset_api_service.py:1954-2019, the copy) on Go's sample dicts with
        `emb_mdl = LLMBundle(kb.tenant_id, model)`, the worker's key injected as `retrieve` does. No binding is
        installed: nothing here reads the store, and every bound lookup answers query_unbound."""
        try:
            request = read_check(frame, self.allow)
        except BoundaryError as error:
            return dict(base, ok=False, boundary=boundary_code(error))
        except Exception:
            return dict(base, ok=False, boundary="request_invalid")
        kb = request["kb"]
        try:
            emb_mdl = self.modules["llm_service"].LLMBundle(
                kb["tenant_id"], dict(request["model"], api_key=self.keys["model"], model_type="embedding"))
            status, result = self.verdict(kb["id"], request["embd_id"], emb_mdl, request["samples"])
            return dict(base, ok=True, check={"status": status, "result": result})
        except GatewayRefused:
            return dict(base, ok=False, refused=True)
        except SideEffectDenied as error:
            return dict(base, ok=False, boundary=boundary_code(error))
        except Exception as error:
            return dict(base, ok=False, error=error_frame(error))

    def handle(self, frame, loop):
        """One retrieve or embedding_check frame -> one encoded result frame. A frame of another type or
        without a valid request_id is a protocol error (BoundaryError to the caller: the worker exits);
        anything about the request itself is answered in a result frame and the worker stays. Every result
        frame carries the request's rerank fallbacks (RC-21; always [] for a check)."""
        kind = frame.get("type")
        if kind not in ("retrieve", "embedding_check"):
            raise BoundaryError("frame_type")
        identifier(frame.get("request_id"))
        self.rerank_fallback.reset()
        base = {"type": "result", "request_id": frame["request_id"]}

        def reply(answer):
            return self.encode(base, answer, self.rerank_fallback.take())

        if kind == "embedding_check":
            return reply(self.embedding_check(frame, base))
        try:
            request = read_request(frame, self.allow)
            check_keys(request, self.keys)
        except BoundaryError as error:
            return reply(dict(base, ok=False, boundary=boundary_code(error)))
        except Exception:
            # A request the validation did not anticipate (an api_base port out of range, ...).
            return reply(dict(base, ok=False, boundary="request_invalid"))
        try:
            check_vision_models(request, self.modules["vision_rag"])
        except BoundaryError as error:
            return reply(dict(base, ok=False, boundary=boundary_code(error)))
        except Exception as error:
            # The fork computes the same vision decision inside the route's try (search.py:430-439), so it
            # answers code 100 with the repr (for example an unhashable vision_retrieval_id).
            return reply(dict(base, ok=False, error=error_frame(error)))
        _BOUND["current"] = Binding(request)
        try:
            ranks = loop.run_until_complete(self.retrieve(request))
            answer = dict(base, ok=True, ranks=ranks)
        except GatewayRefused:
            answer = dict(base, ok=False, refused=True)
        except SideEffectDenied as error:
            answer = dict(base, ok=False, boundary=boundary_code(error))
        except Exception as error:
            answer = dict(base, ok=False, error=error_frame(error))
        finally:
            _BOUND["current"] = None
        return reply(answer)

    @staticmethod
    def encode(base, answer, fallback):
        """The result frame with `rerank_fallback`. Records that do not encode (a record's error text) are
        dropped rather than failing the answer; an answer that does not encode is answered by name."""
        try:
            return encode_frame(dict(answer, rerank_fallback=fallback))
        except BoundaryError as error:
            code = boundary_code(error)
        if fallback:
            try:
                return encode_frame(dict(answer, rerank_fallback=[]))
            except BoundaryError as error:
                code = boundary_code(error)
        return encode_frame(dict(base, ok=False, boundary=code, rerank_fallback=[]))


def boundary_code(error):
    code = str(error)
    return code if re.fullmatch(r"[a-z_]{1,64}", code) else "boundary_failure"


def _typed_code(code):
    """getattr(e, "code", None) as the fork's `== 401` sees it (api_utils.py:142): numbers stay numbers,
    strings stay strings ("401" does not match), anything else travels as its repr (a string)."""
    if code is None or isinstance(code, (bool, str)):
        return code
    if isinstance(code, int):
        return int(code)
    if isinstance(code, float) and math.isfinite(code):
        return float(code)
    try:
        return repr(code)
    except Exception:
        return "<unrepresentable>"


def error_frame(error):
    """R6: what the route's mapping needs (chunk_api.py:598-601, api_utils.py:138-156)."""
    def text(render):
        try:
            return render(error)
        except Exception:
            return "<unrepresentable>"
    try:
        code = getattr(error, "code", None)
    except Exception:
        code = None
    kind = type(error)
    return {"type": "%s.%s" % (kind.__module__, kind.__qualname__), "repr": text(repr), "str": text(str),
            "code": _typed_code(code)}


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
        from canonical_bootstrap import allow_endpoint, arm_input_deadline, executed, isolate
        # The start frame is read under the input deadline; isolate("query") cancels it.
        arm_input_deadline()
        frame = read_frame(0)
        if frame is None:
            raise BoundaryError("start_frame")
        start = read_start(frame)
        isolate("query")
        for host, port in start["allow"]:
            allow_endpoint(host, port)
        began = time.monotonic()
        worker = Worker(start)
        import_seconds = time.monotonic() - began
        rss = _rss_bytes()
        max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        write_frame(out_fd, encode_frame({
            "type": "ready", "protocol": PROTOCOL, "import_seconds": round(import_seconds, 3), "rss_bytes": rss,
            "max_rss_bytes": max_rss, "provenance": worker.modules["provenance"], "executed": executed()}))
        os.write(err_fd, ("canonical-query: ready import_seconds=%.2f rss_mib=%d max_rss_mib=%d\n"
                          % (import_seconds, rss >> 20, max_rss >> 20)).encode())
        loop = asyncio.new_event_loop()
        while True:
            frame = read_frame(0)
            if frame is None:
                return 0
            write_frame(out_fd, worker.handle(frame, loop))
    except SystemExit:
        raise
    except BaseException as error:
        # Never echo exception text: a fixed code, on the frame stream and on stderr.
        code = failure_code(error)
        try:
            write_frame(out_fd, encode_frame({"type": "fatal", "code": code}))
        except OSError:
            pass
        os.write(err_fd, ("canonical-query: " + code + "\n").encode())
        return 1
    finally:
        os.close(out_fd)
        os.close(err_fd)


if __name__ == "__main__":
    sys.modules["canonical_query"] = sys.modules[__name__]
    raise SystemExit(main())
