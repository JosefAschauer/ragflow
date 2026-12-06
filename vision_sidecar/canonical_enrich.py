"""Enrichment mode `fork-enrich.v1`: the fork's `TaskHandler._run_artifact_enrichment`, unmodified, with
its side effects replaced at the boundaries index mode already uses (design `artifact_enrichment/design.md`
Q2). Durable mutations belong to the Go gateway; this process computes and asks."""
import contextvars
import importlib
import json
import logging
import re
import threading
from types import SimpleNamespace
from typing import Any, Callable
from urllib.parse import quote, urlsplit

import canonical_index as ci
from canonical import (MAX_INPUT, MAX_OBJECT_BYTES, MAX_OUTPUT, BoundaryError, SideEffectDenied,
                       _constant, _pairs, fields, finite_tree, identifier, vision_generation)

SCHEMA = "fork-enrich.v1"
PROFILE = "fork-python-v1"
# Index mode's request minus `chunks` and `source`, plus the lane fields. `object_keys`, `embedding_batch_size`
# and `doc_bulk_size` stay because `install_adapters` is called unchanged (it reads all three).
REQUEST_FIELDS = ("schema", "request_id", "scope", "profile", "task", "collection", "model_config", "gateway_url",
                  "settings", "object_keys", "embedding_batch_size", "doc_bulk_size", "vision_model_config",
                  "vlm_model_config", "vlm_call_cap", "vlm_unresolvable", "vlm_dry_run", "parse_generation")
# The VLM slot: the chat slot's credential-free shape with model_type image2text (design Q6).
VLM_MODEL_TYPE = "image2text"
VLM_MODEL_REFUSED = (("api_key", "vlm_model_credential"), ("api_key_payload", "vlm_model_payload"), ("id", "vlm_model_id"))
OUTCOMES = ("done", "abandoned", "lane_failed", "lease_lost", "dry_run")
STAT_KEYS = ("chunks", "unplaced", "groups", "vlm_groups", "vision_written", "ordinary_written", "gc_removed",
             "stamps_cleared")
VLM_STAT_KEYS = ("calls", "reused", "errors", "stopped_at_cap", "candidates", "errors_unavailable", "errors_rejected",
                 "errors_unusable")
# The resources a run's failure is attributed to (unit 4 design §4.2): the code suffix set of
# resource_unavailable_<r> / resource_rejected_<r>. The child observes its own calls to the first three and posts
# begin / ok / end for each to POST /enrichment/resource; Go observes store and objects in its gateway and memory
# in the admission. Golden: testdata/enrich_resource_wire.json.
RESOURCES = ("embedding", "vision", "vlm", "store", "objects", "memory")
ROUTE_RESOURCES = ("embedding", "vision", "vlm")
RESOURCE_EVENTS = ("begin", "ok", "end")
UNAVAILABLE, REJECTED = "unavailable", "rejected"


def resource_code(kind, resource):
    """The stderr code of a run that ended on a resource: `resource_unavailable_<r>` or `resource_rejected_<r>`."""
    if kind not in (UNAVAILABLE, REJECTED) or resource not in RESOURCES:
        raise BoundaryError("resource_code")
    return "resource_%s_%s" % (kind, resource)


class ResourceFailure(SideEffectDenied):
    """The run ended on a resource call; its text is the code (`resource_code`). Raised by `enrich` when the handler
    raised an exception whose chain holds a `ResourceCallFailed`, so the process ends with that call's code."""


class ResourceCallFailed(Exception):
    """A failed resource call inside the run (code review r1 F1). An Exception, never a BaseException: the fork's
    `@timeout` batch encode runs the call in a raw thread that hands back only an Exception, and a BaseException there
    kills the thread and leaves its caller blocked until Go kills the child. The fork's retries and best-effort
    handlers see an ordinary failure (a retry that then succeeds clears it); the error the handler finally raises
    carries it in its chain, and `enrich` ends the run with its code."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _status_fact(status):
    """A rejection is the resource answering HTTP 400-499 other than 408 and 429; any other status is unavailable."""
    if type(status) is not int:
        return None
    return REJECTED if 400 <= status <= 499 and status not in (408, 429) else UNAVAILABLE


def call_facts(error):
    """`unavailable` or `rejected` for a failed resource call, from the exception chain's types and attributes only,
    never its message (design §4.2): the status of `requests.HTTPError.response`, the OpenAI SDK's
    `APIStatusError.status_code`, `ProviderReplyError.code` (a provider's in-body status). The first status found
    from the outermost exception decides; a chain without one (a timeout, a connection error, an unknown type) is
    unavailable, so no outage is labelled deterministic unless the resource itself answered 4xx."""
    import requests
    statuses: list[tuple[type[BaseException], Callable[[Any], Any]]] = [
        (requests.HTTPError, lambda e: getattr(e.response, "status_code", None))]
    try:
        import openai
        statuses.append((openai.APIStatusError, lambda e: e.status_code))
    except ImportError:
        pass
    try:
        from rag.llm.chat_model import ProviderReplyError
        statuses.append((ProviderReplyError, lambda e: e.code))
    except ImportError:
        pass
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        for kind, status in statuses:
            if isinstance(error, kind):
                fact = _status_fact(status(error))
                if fact is not None:
                    return fact
        error = error.__cause__ or error.__context__
    return UNAVAILABLE


# Set while the fork's `_bind_embedding_model` runs: its `encode(["ok"])` is the bind call, posted with bind true.
_BIND_CALL = contextvars.ContextVar("enrich_bind_call", default=False)


class ResourceCalls:
    """The child's resource calls, posted to Go's journal: `begin` before each call, `ok` after a usable answer and
    `end` in a finally (review r2 R2-6), so the resource in flight is known when the run is killed. A failed call
    raises `ResourceCallFailed` with its code."""

    def __init__(self, gateway):
        self.gateway = gateway

    def event(self, resource, event):
        self.gateway.resource_event(resource, event, _BIND_CALL.get())

    def call(self, resource, fn, *args, **kwargs):
        self.event(resource, "begin")
        try:
            try:
                result = fn(*args, **kwargs)
            except Exception as error:
                raise ResourceCallFailed(resource_code(call_facts(error), resource)) from error
            self.event(resource, "ok")
            return result
        finally:
            self.event(resource, "end")


# LLMBundle's methods that call the model endpoint; pooling and layout are local and stay unwrapped.
BUNDLE_NETWORK_METHODS = ("encode", "encode_queries", "encode_visual_pages", "encode_visual_query", "encode_sparse",
                          "encode_sparse_queries", "similarity", "score_multimodal", "score_visual_query_images")
# The bundle's resource by its model_type: the dataset's embedding model and its vision_retrieval model.
BUNDLE_RESOURCES = {"embedding": "embedding", "vision_retrieval": "vision"}


def resource_bundle_class(base, calls):
    """`LLMBundle` with its network methods as the resource boundary (design §4.2): the name the fork binds in the
    task handler (`_bind_embedding_model`, the GROUP writer) and in the executor (`resolve_vision_runtime`) is replaced
    by this class, so the bind's own `encode(["ok"])` inside its `try` is observed too. A bundle of another model
    type calls through unobserved."""

    class ResourceBundle(base):
        def __init__(self, tenant_id, model_config, *args, **kwargs):
            super().__init__(tenant_id, model_config, *args, **kwargs)
            kind = model_config.get("model_type") if isinstance(model_config, dict) else None
            kind = getattr(kind, "value", kind)
            self._lab_resource = BUNDLE_RESOURCES.get(kind) if isinstance(kind, str) else None

    def observed(name):
        original = getattr(base, name)

        def method(self, *args, **kwargs):
            if self._lab_resource is None:
                return original(self, *args, **kwargs)
            return calls.call(self._lab_resource, original, self, *args, **kwargs)
        method.__name__ = name
        return method

    for name in BUNDLE_NETWORK_METHODS:
        if hasattr(base, name):
            setattr(ResourceBundle, name, observed(name))
    return ResourceBundle


def mark_bind(task_handler_class):
    """`TaskHandler._bind_embedding_model` with `_BIND_CALL` set while it runs (review r2 R2-3)."""
    original = task_handler_class._bind_embedding_model

    async def bind(self, *args, **kwargs):
        token = _BIND_CALL.set(True)
        try:
            return await original(self, *args, **kwargs)
        finally:
            _BIND_CALL.reset(token)
    task_handler_class._bind_embedding_model = bind


# Armed by the bounded adjudicator around one candidate: the fork's parser found the model's reply unusable.
_UNUSABLE_REPLY: contextvars.ContextVar[list | None] = contextvars.ContextVar("enrich_unusable_reply", default=None)


def recording_parser(original):
    """`artifact_enrichment._parse_adjudication`, recording an `error` decision (a reply with no JSON object or no
    decision: the call returned, its reply is unusable) for the adjudicator that armed the cell."""

    def parse(raw, member_ids):
        decision, ids = original(raw, member_ids)
        cell = _UNUSABLE_REPLY.get()
        if decision == "error" and cell is not None:
            cell.append(True)
        return decision, ids
    return parse
# The group display panel's object key (artifact_enrichment.py GROUP_DISPLAY_VERSION = "v3").
DISPLAY_KEY = re.compile(r"[0-9a-f]{16}\.display\.v3")
VERSION_FIELD = "artifact_enrichment_version"

log = logging.getLogger("ragflow.canonical_enrich")


# --------------------------------------------------------------------------------------------------
# Request
# --------------------------------------------------------------------------------------------------

def _read_vlm_config(request):
    """`vlm_model_config`: null, or exactly the credential-free chat-slot fields with model_type image2text,
    whose ref is the dataset's `artifact_enrichment_vlm_model` picker (the id the fork resolves at
    artifact_enrichment.py:1035). Cloud mode needs its key before any work."""
    vlm = request["vlm_model_config"]
    if type(request["vlm_unresolvable"]) is not bool:
        raise BoundaryError("vlm_unresolvable")
    if request["vlm_unresolvable"] and (vlm is not None or request["vlm_call_cap"] != 0):
        # Go refused the lane's model (review r1 F1): no slot, no cap; the lookup fails inside the fork.
        raise BoundaryError("vlm_unresolvable")
    if vlm is None:
        if request["vlm_call_cap"] > 0:
            raise BoundaryError("vlm_call_cap")
        return
    if not isinstance(vlm, dict):
        raise BoundaryError("vlm_model_config")
    for named, code in VLM_MODEL_REFUSED:
        if named in vlm:
            raise BoundaryError(code)
    if not ci.CHAT_MODEL_FIELDS <= set(vlm) or set(vlm) - ci.CHAT_MODEL_FIELDS - ci.CHAT_MODEL_OPTIONAL:
        raise BoundaryError("vlm_model_config")
    if vlm["model_type"] != VLM_MODEL_TYPE:
        raise BoundaryError("vlm_model_type")
    if vlm["mode"] not in ci.CHAT_MODES:
        raise BoundaryError("vlm_model_mode")
    ref = vlm["ref"]
    if not isinstance(ref, str) or not ref or len(ref) > 512:
        raise BoundaryError("vlm_model_config")
    picker = request["task"]["kb_parser_config"].get("artifact_enrichment_vlm_model")
    if not isinstance(picker, str) or picker.strip() != ref:
        raise BoundaryError("vlm_model_ref")
    for key in ("llm_factory", "llm_name", "api_base"):
        if not isinstance(vlm[key], str) or not vlm[key]:
            raise BoundaryError("vlm_model_config")
    for key in ("profile", "runtime_model_name"):
        if vlm.get(key) is not None and (not isinstance(vlm[key], str) or len(vlm[key]) > 512):
            raise BoundaryError("vlm_model_config")
    if vlm.get("is_tools") is not None and type(vlm["is_tools"]) is not bool:
        raise BoundaryError("vlm_model_config")
    if type(vlm["max_tokens"]) is not int or vlm["max_tokens"] < 0:
        raise BoundaryError("vlm_model_config")
    ci._model_endpoint(vlm, ("http", "https"))
    ci.chat_model_key(vlm["mode"])


def _read_object_keys(request):
    scope = request["scope"]
    keys = request["object_keys"]
    if not isinstance(keys, list):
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


def read_enrich_request(blob):
    """The enrichment request, validated at the boundary (every field required, strict). Returns the request;
    the fork-predicate checks that need the vendored code (`check_inputs`) run inside `enrich` before any
    installer."""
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
    if "generation" in task and task["generation"] != scope["generation"]:
        raise BoundaryError("task_scope")
    identifier(task.get("id"))
    # The verdict's vision generation: the collection the fork's enrichment names and its live re-check answer
    # (P-RC267 U4), refused here before any side effect.
    vision_generation(task.get("vision_generation"), "task_vision_generation")
    for key in ("parser_config", "kb_parser_config"):
        if not isinstance(task.get(key), dict):
            raise BoundaryError("task_config")
    if not isinstance(task.get("language"), str) or not task["language"] or len(task["language"]) > 64:
        raise BoundaryError("task_language")
    if not isinstance(task.get("name"), str) or not task["name"]:
        raise BoundaryError("task_source")
    if request["collection"] != f"ragflow_{scope['tenant_id']}":
        raise BoundaryError("collection")
    model = request["model_config"]
    if not isinstance(model, dict) or not ci.MODEL_FIELDS <= set(model) or set(model) - ci.MODEL_FIELDS - ci.MODEL_OPTIONAL:
        raise BoundaryError("model_config")
    for key in ("embedding_batch_size", "doc_bulk_size"):
        if type(request[key]) is not int or not 1 <= request[key] <= 1024:
            raise BoundaryError(key)
    gateway = urlsplit(request["gateway_url"])
    if gateway.scheme != "http" or not gateway.hostname or gateway.path not in ("", "/"):
        raise BoundaryError("gateway_url")
    from canonical_bootstrap import read_settings
    read_settings(request["settings"])
    _read_object_keys(request)
    if request["vision_model_config"] is not None:
        ci.read_vision_model_config(request["vision_model_config"])
    if type(request["vlm_call_cap"]) is not int or request["vlm_call_cap"] < 0:
        raise BoundaryError("vlm_call_cap")
    _read_vlm_config(request)
    if type(request["vlm_dry_run"]) is not bool:
        raise BoundaryError("vlm_dry_run")
    identifier(request["parse_generation"])
    return request


def check_inputs(request, executor, vision_rag):
    """The refusals that need the fork's own predicates, before any installer (P38): the vision slot is present
    exactly when the handler's branch (`is_vision_enabled_for_doc` on the raw configs, task_handler.py:795)
    runs the vision writer, and its ref is the effective `vision_retrieval_id`; the VLM slot is present exactly
    when the handler's lane gate (`artifact_enrichment_vlm_model_for_doc` and
    `is_artifact_enrichment_enabled_for_doc`, :763) is open."""
    task = request["task"]
    pc, kb_pc = task["parser_config"], task["kb_parser_config"]
    vision = request["vision_model_config"]
    if bool(vision_rag.is_vision_enabled_for_doc(pc, kb_pc)) != (vision is not None):
        raise BoundaryError("vision_inputs")
    if vision is not None:
        config = executor._effective_vision_parser_config(task)
        ref = config.get("vision_retrieval_id")
        if not ref:
            raise BoundaryError("vision_legacy_model" if config.get("tenant_vision_retrieval_id") else "vision_model_ref")
        if not isinstance(ref, str) or ref.count("@") < 2:
            raise BoundaryError("vision_legacy_model")
        if ref != vision["ref"]:
            raise BoundaryError("vision_model_ref")
        mode = vision_rag.vision_sparse_mode(config)
        sparse_model = vision_rag.vision_sparse_model_id(config)
        if mode != "off" and not (mode == "sentence_transformers" and sparse_model == ci.SPLADE_MODEL):
            raise BoundaryError("vision_sparse_refused")
    lane = bool(vision_rag.artifact_enrichment_vlm_model_for_doc(pc, kb_pc)) and bool(
        vision_rag.is_artifact_enrichment_enabled_for_doc(pc, kb_pc))
    if lane != (request["vlm_model_config"] is not None or request["vlm_unresolvable"]):
        raise BoundaryError("vlm_inputs")


# --------------------------------------------------------------------------------------------------
# Gateway routes of this mode
# --------------------------------------------------------------------------------------------------

class EnrichGateway(ci.Gateway):
    """Index mode's gateway client plus the enrichment routes. A 409 on the lease and decision routes is a
    signal the fork handles, not a refusal; a 403 is Go's recorded refusal and ends the process."""

    def _answer(self, method, path, body=None, admitted=(200,)):
        """(status, decoded body) for an admitted status; a refusal (anything else) ends the process."""
        response = self.client.request(method, self.base + path, json=body)
        if response.status_code not in admitted:
            raise SideEffectDenied("gateway_refused")
        try:
            return response.status_code, response.json()
        except ValueError as error:
            raise SideEffectDenied("gateway_refused") from error

    def enrich_document(self):
        """GET /enrichment/document: {run, process_begin_at, artifact_enrichment_version}."""
        _status, body = self._answer("GET", "/enrichment/document")
        if not isinstance(body, dict) or body.get("run") not in ("1", "3") \
                or not isinstance(body.get("process_begin_at"), str) \
                or not isinstance(body.get(VERSION_FIELD), (str, type(None))):
            raise SideEffectDenied("gateway_refused")
        return body

    def lease_alive(self):
        """GET /enrichment/lease: True while Go holds the run lease, False once it is lost (409)."""
        status, _body = self._answer("GET", "/enrichment/lease", admitted=(200, 409))
        return status == 200

    def write_version(self, version):
        """PUT /enrichment/version: the rows changed (0 when the column already held the value). A document
        that is no longer the attempt's generation answers 409 {"stale": true}, a stale run named apart from a
        refusal; any other 409 (Go's plain-text cancel answer) is a refusal like a 403."""
        response = self.client.request("PUT", self.base + "/enrichment/version", json={"version": version})
        if response.status_code not in (200, 409):
            raise SideEffectDenied("gateway_refused")
        try:
            body = response.json()
        except ValueError:
            raise SideEffectDenied("gateway_refused") from None
        if response.status_code == 409:
            if isinstance(body, dict) and body.get("stale") is True:
                raise SideEffectDenied("document_stale")
            raise SideEffectDenied("gateway_refused")
        updated = body.get("updated") if isinstance(body, dict) else None
        if type(updated) is not int or updated < 0:
            raise SideEffectDenied("gateway_refused")
        return updated

    def _decision_path(self, field):
        return "/enrichment/decisions/" + quote(str(field), safe="")

    def decision_get(self, field):
        """GET /enrichment/decisions/{field}: {found, decision, ids}. A backend failure (502) is a GatewayError
        the store swallows as the fork does; a refusal ends the process."""
        response = self.client.get(self.base + self._decision_path(field))
        if response.status_code == 502:
            raise ci.GatewayError(502)
        if response.status_code != 200:
            raise SideEffectDenied("gateway_refused")
        body = response.json()
        if not isinstance(body, dict) or type(body.get("found")) is not bool:
            raise SideEffectDenied("gateway_refused")
        return body

    def decision_put(self, field, decision, ids):
        response = self.client.put(self.base + self._decision_path(field), json={"decision": decision, "ids": ids})
        if response.status_code == 502:
            raise ci.GatewayError(502)
        if response.status_code != 200:
            raise SideEffectDenied("gateway_refused")

    def resource_event(self, resource, event, bind):
        """POST /enrichment/resource {resource, event, bind}: Go's journal of the child's resource calls (the
        resource in flight, the time of its last `ok`). `bind` marks the embedding bind's `encode(["ok"])`, which
        never counts as recovery of an open hold (review r2 R2-3)."""
        if resource not in ROUTE_RESOURCES or event not in RESOURCE_EVENTS or type(bind) is not bool:
            raise BoundaryError("resource_event")
        self._answer("POST", "/enrichment/resource", {"resource": resource, "event": event, "bind": bind})

    def object_exists(self, bucket, key):
        """GET /objects/exists for a key of the document's inventory."""
        response = self.client.get(self.base + "/objects/exists", params={"bucket": bucket, "key": key})
        if response.status_code != 200:
            raise SideEffectDenied("gateway_refused")
        body = response.json()
        if not isinstance(body, dict) or type(body.get("exists")) is not bool:
            raise SideEffectDenied("gateway_refused")
        return body["exists"]


# --------------------------------------------------------------------------------------------------
# Adapters (side effects replaced by name; never an algorithm)
# --------------------------------------------------------------------------------------------------

class LeaseHolder:
    """Every GatewayLease the fork constructs during one `enrich` call. The fork keeps its lock as a local
    (task_handler.py:707) and the handler returns None, so the lost flag is read here after the handler
    returned. No instance means the handler returned before :707, which is not a lost lease."""

    def __init__(self):
        self.instances = []

    @property
    def lost(self):
        return any(lease.lost for lease in self.instances)


class GatewayLease:
    """RedisDistributedLock's surface for the enrichment run: acquire() True, renew() asks Go whether the
    document's run lease is still held (409 → False → the fork raises _EnrichmentLeaseLost), release() nothing."""

    def __init__(self, gateway):
        self.gateway = gateway
        self.lost = False
        self.renewals = 0

    def acquire(self):
        return True

    def renew(self):
        self.renewals += 1
        alive = self.gateway.lease_alive()
        if not alive:
            self.lost = True
        return alive

    def release(self):
        return None


def make_gateway_lease(gateway, request, holder, lock_key):
    """The replacement for `task_handler.RedisDistributedLock`: the call signature of the fork's constructor
    (key, timeout=1800, blocking_timeout=0), bound to this call's holder. Only the document's own lock key is
    admitted."""
    expected = lock_key(request["scope"]["kb_id"], request["scope"]["doc_id"])

    def construct(key, timeout=1800, blocking_timeout=0, **kwargs):
        if key != expected:
            raise SideEffectDenied("lock_scope")
        lease = GatewayLease(gateway)
        holder.instances.append(lease)
        return lease

    return construct


class DocumentAdapter:
    """DocumentService.get_by_id / update_by_id for the enrichment run: the document the attempt was built for,
    as Go serves it, and the version stamp as Go's only document write (W8)."""

    def __init__(self, gateway, request):
        self.gateway = gateway
        self.scope = request["scope"]
        self.parse_generation = request["parse_generation"]
        self.served = []
        self.stamp_version = None
        self.updated = None
        self._lock = threading.Lock()

    @property
    def abandoned(self):
        """The fork abandons (-1, no stamp) when a served run is not DONE (task_handler.py:691, :716, :822, :885)."""
        return any(run != "3" for run in self.served)

    def get_by_id(self, doc_id):
        if doc_id != self.scope["doc_id"]:
            raise SideEffectDenied("document_scope")
        body = self.gateway.enrich_document()
        if body["process_begin_at"] != self.parse_generation:
            # The gateway's attempt and this request name different parse generations: a wiring error, loud.
            raise SideEffectDenied("generation_scope")
        with self._lock:
            self.served.append(body["run"])
        return True, SimpleNamespace(id=doc_id, kb_id=self.scope["kb_id"], run=body["run"],
                                     process_begin_at=body["process_begin_at"],
                                     artifact_enrichment_version=body[VERSION_FIELD])

    def update_by_id(self, doc_id, data):
        if doc_id != self.scope["doc_id"]:
            raise SideEffectDenied("document_scope")
        if not isinstance(data, dict) or set(data) != {VERSION_FIELD} or not isinstance(data[VERSION_FIELD], str):
            raise SideEffectDenied("document_write")
        version = data[VERSION_FIELD]
        updated = self.gateway.write_version(version)
        with self._lock:
            self.stamp_version = version
            self.updated = updated
        return updated


def embedding_lookup(request):
    """The three resolvers `_bind_embedding_model` (task_handler.py:367-416) calls from its own namespace,
    answered from the request: the dataset's bound embedding model (tenant_embd_id by id, embd_id by ref) with
    the model key injected; a tenant default or any other model is denied."""
    scope, task = request["scope"], request["task"]
    config = dict(request["model_config"])

    def answer(tenant_id, model_type):
        if tenant_id != scope["tenant_id"]:
            raise SideEffectDenied("tenant_scope")
        if getattr(model_type, "value", model_type) != "embedding":
            raise SideEffectDenied("embedding_model_type")
        return dict(config, api_key=ci.model_key(), model_type="embedding")

    def by_id(tenant_id, model_type, model_id):
        if not task.get("tenant_embd_id") or model_id != task["tenant_embd_id"]:
            raise SideEffectDenied("embedding_model_ref")
        return answer(tenant_id, model_type)

    def resolve(tenant_id, model_type, model_ref):
        if not task.get("embd_id") or model_ref != task["embd_id"]:
            raise SideEffectDenied("embedding_model_ref")
        return answer(tenant_id, model_type)

    def tenant_default(*args, **kwargs):
        raise SideEffectDenied("tenant_default_model")

    return by_id, resolve, tenant_default


def generation_lookup(request):
    """`KnowledgebaseService.get_vision_generation` for the handler's `vision_generation_check`
    (task_handler.py:769): the task's vision generation (the verdict's) for the scope's dataset, any other dataset
    denied. The check then passes inside the child; the live re-check is Go's fence under the tenant lock, and the
    gateway refuses another generation's collection (P-RC267 D3, U4)."""
    kb_id, generation = request["scope"]["kb_id"], request["task"]["vision_generation"]

    def get_vision_generation(asked):
        if asked != kb_id:
            raise SideEffectDenied("kb_scope")
        return generation

    return get_vision_generation


def vlm_lookup(request):
    """`tenant_model_service.get_model_config_by_id` as `_resolve_adjudication_bundle` imports it at call time
    (artifact_enrichment.py:1035): exactly (this tenant, IMAGE2TEXT, the picker's id) → the credential-free
    config with the chat key of the lab's mode; anything else is denied. With the lane off, every call is. With
    the lane's model unresolvable in Go (`vlm_unresolvable`), the exact lookup raises an ordinary exception, as the
    fork's own lookup does for such rows: `_resolve_adjudication_bundle` catches it and the fork's lane fails only
    when the document has candidates (artifact_enrichment.py:1157-1163)."""
    scope = request["scope"]
    vlm = request["vlm_model_config"]
    if request["vlm_unresolvable"]:
        picker = request["task"]["kb_parser_config"].get("artifact_enrichment_vlm_model")

        def unresolvable(tenant_id, model_type, model_id):
            if tenant_id != scope["tenant_id"]:
                raise SideEffectDenied("tenant_scope")
            if getattr(model_type, "value", model_type) != VLM_MODEL_TYPE:
                raise SideEffectDenied("vlm_model_type")
            if not isinstance(picker, str) or model_id != picker.strip():
                raise SideEffectDenied("vlm_model_ref")
            raise LookupError("the lane's model %s is not resolvable (Go refused its rows)" % model_id)
        return unresolvable
    if vlm is None:
        def denied(*args, **kwargs):
            raise SideEffectDenied("vlm_model_ref")
        return denied
    config = {key: value for key, value in vlm.items() if key not in ("ref", "mode")}

    def by_id(tenant_id, model_type, model_id):
        if tenant_id != scope["tenant_id"]:
            raise SideEffectDenied("tenant_scope")
        if getattr(model_type, "value", model_type) != VLM_MODEL_TYPE:
            raise SideEffectDenied("vlm_model_type")
        if model_id != vlm["ref"]:
            raise SideEffectDenied("vlm_model_ref")
        return dict(config, api_key=ci.chat_model_key(vlm["mode"]), model_type=VLM_MODEL_TYPE)

    return by_id


class VLMStats:
    """The lane's counters the result reports: `calls`, `errors`, `stopped_at_cap` from the bounded adjudicator,
    `reused` from the decision store's hits, `candidates` from discovery; `errors_unavailable`, `errors_rejected`
    and `errors_unusable` split the error decisions by the facts of their model call (design §4.2): the rest of
    `errors` is the lane's local errors."""

    def __init__(self, cap):
        self.cap = cap
        self.calls = 0
        self.errors = 0
        self.reused = 0
        self.candidates = 0
        self.stopped_at_cap = False
        self.errors_unavailable = 0
        self.errors_rejected = 0
        self.errors_unusable = 0
        self._lock = threading.Lock()

    def report(self):
        return {"calls": self.calls, "reused": self.reused, "errors": self.errors,
                "stopped_at_cap": self.stopped_at_cap, "candidates": self.candidates,
                "errors_unavailable": self.errors_unavailable, "errors_rejected": self.errors_rejected,
                "errors_unusable": self.errors_unusable}


def decision_store_class(gateway, request, stats):
    """`artifact_enrichment._DecisionStore` over the gateway's decisions route (W9), the fork's shape:
    get(field) → (decision, ids) | None, put(field, decision, ids). A backend failure costs a re-ask (get) or is
    logged (put), as the fork's Redis failures do (artifact_enrichment.py:1133-1137); a refusal ends the process."""
    scope = request["scope"]

    class GatewayDecisionStore:
        def __init__(self, kb_id, doc_id):
            if kb_id != scope["kb_id"] or doc_id != scope["doc_id"]:
                raise SideEffectDenied("decision_scope")

        def get(self, field):
            try:
                body = gateway.decision_get(field)
            except Exception:
                log.warning("artifact_enrichment: decision store read failed — re-asking", exc_info=True)
                return None
            if not body["found"]:
                return None
            with stats._lock:
                stats.reused += 1
            return body["decision"], body["ids"]

        def put(self, field, decision, ids):
            try:
                gateway.decision_put(field, decision, ids)
            except Exception:
                log.warning("artifact_enrichment: decision store write failed", exc_info=True)

    return GatewayDecisionStore


class NotingBundle:
    """The lane's image2text bundle for one candidate: `async_chat` notes an exception it raises in the candidate's
    armed list before re-raising it; every other attribute is the bundle's."""

    def __init__(self, bundle, noted):
        self._bundle, self._noted = bundle, noted

    def __getattr__(self, name):
        return getattr(self._bundle, name)

    async def async_chat(self, *args, **kwargs):
        try:
            return await self._bundle.async_chat(*args, **kwargs)
        except Exception as error:
            self._noted.append(error)
            raise


def bounded_adjudicator(original, stats, calls, notes):
    """`artifact_enrichment._adjudicate_candidate` under the lab's per-run call cap (design Q6, S6 §4; RC-46/47 r36).
    The fork asks its `take_call` right before the model call (inv-212) and stops its lane after the first `error`
    and at its own cap (`ARTIFACT_ENRICHMENT_VLM_CALL_CAP`, unset in the lab: unbounded). The wrapper passes the
    fork a `lab_take_call` that refuses once `calls == cap` (the lab's cap; 0 = no call, `stopped_at_cap` set),
    otherwise asks the fork's own bound and counts the call. A candidate the fork decides before its call (`abstain`
    for < 2 members, `no_crop`, `error` for an unreadable crop) spends nothing. An `error` counts as an error only when
    the call was not refused, so a capped lane reports `errors == 0` (Go classifies errors before the cap). `error` is
    never stored, so the fork raises ResidualVlmLaneError at the end and does not stamp. A cache hit never reaches
    this wrapper (the fork's store.get precedes it).

    The facts of an error (unit 4 design §4.2): around each candidate the wrapper arms a fresh list in `notes`
    (cv_model.CHAT_ERROR_NOTES, where every `async_chat` handler notes the exception it turned into `**ERROR**`) and
    a cell the recording parser marks for an unusable reply. A granted call posts `begin` on `vlm` to `calls`, an
    answer posts `ok` (the call returned: its reply was parsed, usable or not) and every granted call posts `end` in
    a finally. An error after a granted call counts as `errors_unavailable` or `errors_rejected` by the noted
    exception's facts, as `errors_unusable` when the reply was unusable; any other error (an unreadable crop, an
    exception the fork's own handler caught) is local. A model handler that raises instead of answering `**ERROR**`
    (Zhipu4V has no handler; code review r1 F6) is noted here, at the bundle's call, before the fork's adjudicator
    catches it."""

    async def adjudicate(cand, bundle, system_prompt, storage_get, crop_exists=None, take_call=None):
        refused = called = False

        def lab_take_call():
            nonlocal refused, called
            with stats._lock:
                if stats.calls >= stats.cap:
                    stats.stopped_at_cap = True
                    refused = True
                    return False
            if take_call is not None and not take_call():
                refused = True
                return False
            with stats._lock:
                stats.calls += 1
            called = True
            calls.event("vlm", "begin")
            return True

        noted, unusable = [], []
        notes_token, unusable_token = notes.set(noted), _UNUSABLE_REPLY.set(unusable)
        try:
            decision, ids = await original(cand, NotingBundle(bundle, noted), system_prompt, storage_get, crop_exists,
                                           lab_take_call)
            if called and not noted and (decision != "error" or unusable):
                calls.event("vlm", "ok")
        finally:
            notes.reset(notes_token)
            _UNUSABLE_REPLY.reset(unusable_token)
            if called:
                calls.event("vlm", "end")
        if decision == "error" and not refused:
            with stats._lock:
                stats.errors += 1
                if called and noted:
                    if call_facts(noted[-1]) == REJECTED:
                        stats.errors_rejected += 1
                    else:
                        stats.errors_unavailable += 1
                elif called and unusable:
                    stats.errors_unusable += 1
        return decision, ids

    return adjudicate


class EnrichStorage:
    """The fork's STORAGE_IMPL inside the enrichment run: get (member crops of the document's inventory),
    obj_exist (the same set; a key outside it is False, not a call: the gateway would refuse it and
    img_id_exists only expects False), put (the group's display panel, W7), no delete."""

    def __init__(self, gateway, request):
        self.gateway = gateway
        self.scope = request["scope"]
        self.allowed = {tuple(pair) for pair in request["object_keys"]}
        self.puts = []

    def get(self, bucket, fnm, *args, **kwargs):
        if (bucket, fnm) not in self.allowed:
            raise SideEffectDenied("object_read")
        return self.gateway.get_object(bucket, fnm)

    def obj_exist(self, bucket, filename):
        if (bucket, filename) not in self.allowed:
            return False
        return self.gateway.object_exists(bucket, filename)

    def put(self, *, bucket, fnm, binary, tenant_id=None):
        if bucket != self.scope["kb_id"] or tenant_id != self.scope["tenant_id"]:
            raise SideEffectDenied("object_scope")
        if not isinstance(fnm, str) or not DISPLAY_KEY.fullmatch(fnm):
            raise SideEffectDenied("object_key")
        if not isinstance(binary, (bytes, bytearray)):
            raise SideEffectDenied("object_bytes")
        if len(binary) > MAX_OBJECT_BYTES:
            raise SideEffectDenied("object_limit")
        self.gateway.put_object(bucket, fnm, bytes(binary))
        self.puts.append((bucket, fnm))
        # The real store returns its write result; image2id treats None as a failed upload.
        return True

    def delete(self, *args, **kwargs):
        raise SideEffectDenied("object_write")


class EnrichRecorder:
    """The progress callback (ProgressRecorder's bound signature). Every (prog, msg) is recorded, nothing is
    raised: a -1 is an outcome of the run, never a parser failure."""

    def __init__(self):
        self.events = []
        self._lock = threading.Lock()

    def progress(self, task_id, from_page=0, to_page=-1, prog=None, msg="Processing..."):
        with self._lock:
            self.events.append((prog, msg))

    @property
    def last(self):
        return self.events[-1] if self.events else (None, "")


class RunCounters:
    """Observation-only recorders on the handler's from-imported step names: the result's counts
    (chunks, groups, writers, GC) are locals of `_run_artifact_enrichment`, surfaced by the fork only inside its
    final progress text. Each wrapper calls through and records the return value."""

    def __init__(self):
        self.stats = {key: 0 for key in STAT_KEYS}

    def _record_async(self, original, record):
        async def wrapped(*args, **kwargs):
            result = await original(*args, **kwargs)
            record(result)
            return result
        return wrapped

    def _record(self, original, record):
        def wrapped(*args, **kwargs):
            result = original(*args, **kwargs)
            record(result)
            return result
        return wrapped

    def install(self, task_handler, artifact_enrichment, vlm):
        stats = self.stats

        def loaded(chunks):
            stats["chunks"] = len(chunks)
            stats["unplaced"] = sum(1 for c in chunks if not artifact_enrichment.has_required_ordinals(c))

        def candidates(found):
            vlm.candidates = len(found)

        task_handler.load_ordered_chunks_for_enrichment = self._record_async(
            task_handler.load_ordered_chunks_for_enrichment, loaded)
        task_handler.discover_artifact_groups = self._record(
            task_handler.discover_artifact_groups, lambda r: stats.__setitem__("groups", len(r[0])))
        task_handler.discover_abstain_candidates = self._record(task_handler.discover_abstain_candidates, candidates)
        task_handler.build_groups_from_merges = self._record(
            task_handler.build_groups_from_merges, lambda r: stats.__setitem__("vlm_groups", len(r)))
        task_handler.merge_vlm_groups = self._record(
            task_handler.merge_vlm_groups, lambda r: stats.__setitem__("groups", len(r)))
        task_handler.build_and_index_ordinary_groups = self._record_async(
            task_handler.build_and_index_ordinary_groups, lambda r: stats.__setitem__("ordinary_written", stats["ordinary_written"] + r))
        task_handler.build_and_index_vision_groups = self._record_async(
            task_handler.build_and_index_vision_groups, lambda r: stats.__setitem__("vision_written", r[0]))
        task_handler.gc_stale_group_points = self._record_async(
            task_handler.gc_stale_group_points, lambda r: stats.__setitem__("gc_removed", len(r)))
        task_handler.gc_stale_member_stamps = self._record_async(
            task_handler.gc_stale_member_stamps, lambda r: stats.__setitem__("stamps_cleared", r))


class EnrichRun:
    """One `enrich` call's adapters and their flags; the outcome is read from them after the handler returned."""

    def __init__(self, request, gateway):
        self.request = request
        self.gateway = gateway
        self.holder = LeaseHolder()
        self.document = DocumentAdapter(gateway, request)
        self.vlm = VLMStats(request["vlm_call_cap"])
        self.counters = RunCounters()
        self.storage = EnrichStorage(gateway, request)
        self.recorder = EnrichRecorder()
        self.calls = ResourceCalls(gateway)

    def install(self, modules, artifact_enrichment, tenant_model_service, vision_rag, settings, document_service, cv_model):
        """The enrichment overrides, after `install_adapters` (which sets get_by_id and STORAGE_IMPL itself), and the
        resource boundary (design §4.2): the bundle class in the handler's and the executor's namespace, the bind
        marker, the parser's unusable-reply record and the adjudicator's error facts."""
        task_handler = modules["task_handler"]
        bundle = resource_bundle_class(task_handler.LLMBundle, self.calls)
        task_handler.LLMBundle = bundle
        modules["executor"].LLMBundle = bundle
        mark_bind(task_handler.TaskHandler)
        artifact_enrichment._parse_adjudication = recording_parser(artifact_enrichment._parse_adjudication)
        task_handler.RedisDistributedLock = make_gateway_lease(self.gateway, self.request, self.holder,
                                                               vision_rag.artifact_enrichment_lock_key)
        document_service.get_by_id = staticmethod(self.document.get_by_id)
        document_service.update_by_id = staticmethod(self.document.update_by_id)
        by_id, resolve, tenant_default = embedding_lookup(self.request)
        task_handler.get_model_config_by_id = by_id
        task_handler.resolve_model_config = resolve
        task_handler.get_tenant_default_model_by_type = tenant_default
        task_handler.KnowledgebaseService.get_vision_generation = staticmethod(generation_lookup(self.request))
        tenant_model_service.get_model_config_by_id = vlm_lookup(self.request)
        artifact_enrichment._DecisionStore = decision_store_class(self.gateway, self.request, self.vlm)
        artifact_enrichment._adjudicate_candidate = bounded_adjudicator(artifact_enrichment._adjudicate_candidate, self.vlm,
                                                                        self.calls, cv_model.CHAT_ERROR_NOTES)
        settings.STORAGE_IMPL = self.storage
        self.counters.install(task_handler, artifact_enrichment, self.vlm)

    def outcome(self):
        """After the handler returned: the structured signals decide, never the progress text (Q2, Q4)."""
        prog, msg = self.recorder.last
        if self.holder.lost:
            outcome = "lease_lost"
        elif self.document.abandoned:
            outcome = "abandoned"
        elif self.document.stamp_version is not None and prog == 1.0:
            outcome = "done"
        elif (self.request["vlm_model_config"] is not None or self.request["vlm_unresolvable"]) and self.document.stamp_version is None:
            outcome = "lane_failed"
        else:
            raise BoundaryError("outcome")
        return {"outcome": outcome, "progress_msg": str(msg or ""),
                "stamp_version": self.document.stamp_version if outcome == "done" else None,
                "stats": dict(self.counters.stats, vlm=self.vlm.report())}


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


async def dry_run(request, ctx, artifact_enrichment, run):
    """`vlm_dry_run`: the loader and the two discoveries the handler makes at task_handler.py:741-767, and nothing
    else: no lock, no get_by_id, no model, no writer. The gateway's DryRun attempt refuses every write anyway."""
    from rag.utils.element_grouping import grouping_effective_parser_config
    ordered = await artifact_enrichment.load_ordered_chunks_for_enrichment(
        ctx.tenant_id, ctx.kb_id, ctx.doc_id,
        grouping_effective_parser_config(ctx.parser_config, ctx.kb_parser_config, ctx.name))
    groups, _states = artifact_enrichment.discover_artifact_groups(ordered, ctx.doc_id)
    grouped = {mid for g in groups for mid in g["member_ids"]}
    candidates = artifact_enrichment.discover_abstain_candidates(ordered, ctx.doc_id, grouped)
    stats = dict(run.counters.stats, chunks=len(ordered),
                 unplaced=sum(1 for c in ordered if not artifact_enrichment.has_required_ordinals(c)),
                 groups=len(groups))
    run.vlm.candidates = len(candidates)
    return {"outcome": "dry_run", "progress_msg": "", "stamp_version": None, "stats": dict(stats, vlm=run.vlm.report())}


async def enrich(request):
    """The fork's enrichment run for one document, in the order design Q2 fixes: `install_adapters` first,
    the engine settings and the store before anything reads it, the vision adapters, then this mode's overrides."""
    from canonical_bootstrap import build_recording_context, load_index_modules
    modules = load_index_modules()
    executor = modules["executor"]
    artifact_enrichment = _fork_module("rag.svr.task_executor_refactor.artifact_enrichment")
    tenant_model_service = _fork_module("api.db.joint_services.tenant_model_service")
    from api.db.services.document_service import DocumentService
    from api.db.services.tenant_llm_service import TenantLLMService
    from common import settings
    from rag.utils import vision_rag
    check_inputs(request, executor, vision_rag)
    gateway = EnrichGateway(request["gateway_url"])
    ci.install_adapters(request, gateway)
    ci.set_engine_settings(settings, request["settings"]["qdrant"])
    settings.docStoreConn = ci.qdrant_connection(request["gateway_url"])
    if request["vision_model_config"] is not None:
        ci.install_vision_adapters(request, executor, TenantLLMService)
    run = EnrichRun(request, gateway)
    run.install(modules, artifact_enrichment, tenant_model_service, vision_rag, settings, DocumentService,
                _fork_module("rag.llm.cv_model"))
    task_context = modules["task_context"]
    with build_recording_context():
        recording = modules["recording_context"].get_recording_context()
        ctx = task_context.TaskContext(
            task=request["task"],
            limiters=task_context.TaskLimiters(chat=executor.chat_limiter, minio=executor.minio_limiter,
                                               chunk=executor.chunk_limiter, embed=executor.embed_limiter,
                                               kg=executor.kg_limiter),
            callbacks=task_context.TaskCallbacks(progress=run.recorder.progress, has_canceled=executor.has_canceled),
            recording_context=recording)
        ci.set_task_language(ctx, modules["rag_tokenizer"])
        if request["vlm_dry_run"]:
            return await dry_run(request, ctx, artifact_enrichment, run)
        try:
            await modules["task_handler"].TaskHandler(ctx)._run_artifact_enrichment()
        except Exception as error:
            # The handler ended on a failed resource call (raised as is after the fork's retries, or chained under
            # its own exception): the run ends with the call's code. A call a retry cleared is not in the chain of
            # a later, unrelated failure; a boundary refusal (a SideEffectDenied) passes unchanged.
            failed = resource_call_failure(error)
            if failed is not None:
                raise ResourceFailure(failed.code) from error
            raise
    return run.outcome()


def resource_call_failure(error):
    """The `ResourceCallFailed` in error's chain (itself, its causes and contexts), None without one. No fork handler
    on the enrichment path catches a model call's failure and returns normally (the bind and the batch retry re-raise
    it; the vision and heading writers have no handler), so the raised chain is the one place a failure is read."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, ResourceCallFailed):
            return error
        error = error.__cause__ or error.__context__
    return None


def serialize_enrich_result(request, outcome, executed):
    result = {key: request[key] for key in ("schema", "request_id", "scope", "profile")}
    result.update(outcome)
    if executed:
        result["executed"] = executed
    finite_tree(result)
    if set(outcome) != {"outcome", "progress_msg", "stamp_version", "stats"} or result["outcome"] not in OUTCOMES:
        raise BoundaryError("outcome")
    if not isinstance(result["progress_msg"], str) or len(result["progress_msg"]) > 4096:
        raise BoundaryError("progress_msg")
    stamp = result["stamp_version"]
    if (result["outcome"] == "done") != (stamp is not None) or (stamp is not None and (
            not isinstance(stamp, str) or not re.fullmatch(r"[0-9A-Za-z.]{1,32}", stamp))):
        raise BoundaryError("stamp_version")
    stats = result["stats"]
    if not isinstance(stats, dict) or set(stats) != set(STAT_KEYS) | {"vlm"} or any(
            type(stats[key]) is not int or stats[key] < 0 for key in STAT_KEYS):
        raise BoundaryError("stats")
    vlm = stats["vlm"]
    if not isinstance(vlm, dict) or set(vlm) != set(VLM_STAT_KEYS) or type(vlm["stopped_at_cap"]) is not bool or any(
            type(vlm[key]) is not int or vlm[key] < 0 for key in VLM_STAT_KEYS if key != "stopped_at_cap"):
        raise BoundaryError("stats")
    if vlm["errors_unavailable"] + vlm["errors_rejected"] + vlm["errors_unusable"] > vlm["errors"]:
        raise BoundaryError("stats")
    encoded = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
    if len(encoded) > MAX_OUTPUT:
        raise BoundaryError("output_limit")
    return encoded + b"\n"


def endpoints(request):
    """The host:port pairs this mode may reach: the gateway; the embedding model (the `encode(["ok"])` probe and
    the ordinary writer); the vision and VLM endpoints when their slots are set. A dry run reaches the gateway only."""
    gateway = urlsplit(request["gateway_url"])
    pairs = [(gateway.hostname, gateway.port or 80)]
    if request["vlm_dry_run"]:
        return pairs
    for config, schemes in ((request["model_config"], ("http",)), (request["vision_model_config"], ("http",)),
                            (request["vlm_model_config"], ("http", "https"))):
        if config is None:
            continue
        pair = ci._model_endpoint(config, schemes)
        if pair not in pairs:
            pairs.append(pair)
    return pairs


__all__ = ["SCHEMA", "REQUEST_FIELDS", "RESOURCES", "ROUTE_RESOURCES", "RESOURCE_EVENTS", "resource_code", "read_enrich_request", "check_inputs", "enrich", "dry_run",
           "serialize_enrich_result", "endpoints", "EnrichGateway", "GatewayLease", "LeaseHolder",
           "make_gateway_lease", "DocumentAdapter", "embedding_lookup", "vlm_lookup", "VLMStats",
           "decision_store_class", "bounded_adjudicator", "EnrichStorage", "EnrichRecorder", "RunCounters", "EnrichRun"]
