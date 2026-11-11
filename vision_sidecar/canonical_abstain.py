"""Abstain mode `fork-abstain.v1` (wp9_u11_design.md §3.5): the library calls of the fork's two operator scripts
`scripts/export_abstain_candidates.py` and `scripts/run_abstain_ab.py` (fork c1820fc3f; not vendored, X2), at the
scripts' own call shapes. Go owns everything around them: the KB and document reads, the checks, the lock, the
store I/O, the merge and the output (ABSTAIN.md). This process computes and asks; it writes nothing.

`op: export`: one DONE document's candidate records (vendored `load_ordered_chunks_for_enrichment`,
`abstain_candidates_for_labelling`, `build_candidate_record`) over the dry-run enrichment attempt, with the S11 fix
(`crop_member_ids`, `generator_version` p2-4a-2).
`op: ab`: the labelled records' decisions (vendored `adjudicate_decisions_for_eval`, unpatched: no call cap, no
decision store) and the metric (`labels_from_records`, `run_abstain_ab`) over the `Abstain` attempt, which admits
two object reads only."""
import json
from urllib.parse import urlsplit

import canonical_index as ci
from canonical import (MAX_INPUT, MAX_OBJECT_BYTES, MAX_OUTPUT, BoundaryError, SideEffectDenied, _pairs, fields,
                       finite_tree, identifier)

SCHEMA = "fork-abstain.v1"
OPS = ("export", "ab")
# The S11 fix (register S11, design §3.3): the record schema gains `crop_member_ids`, so its version is bumped. The
# vendored GENERATOR_VERSION ("p2-4a-1") is not part of the canonical descriptor (K3): keys and carry-over hold.
GENERATOR_VERSION = "p2-4a-2"
VENDORED_GENERATOR_VERSION = "p2-4a-1"
REQUEST_FIELDS = {
    "export": ("schema", "request_id", "op", "scope", "gateway_url", "settings", "parser_config", "kb_parser_config",
               "name", "parse_generation"),
    "ab": ("schema", "request_id", "op", "scope", "gateway_url", "model_id", "language", "vlm_model_config",
           "vlm_unresolvable", "object_keys", "records"),
}
SCOPE_FIELDS = {"export": ("tenant_id", "kb_id", "doc_id"), "ab": ("tenant_id", "kb_id")}
RESULT_FIELDS = {"export": ("records",), "ab": ("decisions", "ab_result", "all_lane_off")}
VLM_MODEL_TYPE = "image2text"
VLM_MODEL_REFUSED = (("api_key", "vlm_model_credential"), ("api_key_payload", "vlm_model_payload"), ("id", "vlm_model_id"))
AE_MODULE = "rag.svr.task_executor_refactor.artifact_enrichment"


# --------------------------------------------------------------------------------------------------
# Request
# --------------------------------------------------------------------------------------------------

def _read_vlm_slot(request):
    """The A/B's model slot (Decision 9, 12, 18): null, or the credential-free image2text chat-slot shape of
    `_read_vlm_config` without the picker rule, whose ref is `model_id.strip()` (the id the fork strips at
    artifact_enrichment.py:1031). `vlm_unresolvable` (Go refused the model: producer (c)) excludes a slot. A model
    that strips to empty has neither (producer (a)); a non-empty model has exactly one of them. Cloud mode needs its
    key before any work."""
    vlm = request["vlm_model_config"]
    unresolvable = request["vlm_unresolvable"]
    model = request["model_id"].strip()
    if type(unresolvable) is not bool:
        raise BoundaryError("vlm_unresolvable")
    if unresolvable and (vlm is not None or not model):
        raise BoundaryError("vlm_unresolvable")
    if vlm is None:
        if model and not unresolvable:
            raise BoundaryError("vlm_model_config")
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
    if ref != model:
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
    """The admitted crop keys: [bucket, key] pairs, bucket = the KB, no repeats (enrich mode's shape)."""
    keys = request["object_keys"]
    if not isinstance(keys, list):
        raise BoundaryError("object_keys")
    seen = set()
    for pair in keys:
        if not isinstance(pair, list) or len(pair) != 2:
            raise BoundaryError("object_keys")
        identifier(pair[0])
        identifier(pair[1])
        if pair[0] != request["scope"]["kb_id"] or tuple(pair) in seen:
            raise BoundaryError("object_keys")
        seen.add(tuple(pair))


def _read_records(records):
    """The labelled records Go read (U6) and filtered (Decision 8): D23, a str `candidate_key`; D18, a
    `crop_member_ids` list of str that is a permutation of `canonical.member_ids` (its sorted form equals them).
    Nothing else is gated: the vendored lane reads the rest as the fork does."""
    if not isinstance(records, list) or not records:
        raise BoundaryError("records")
    for record in records:
        if not isinstance(record, dict) or not isinstance(record.get("candidate_key"), str) or not record["candidate_key"]:
            raise BoundaryError("abstain_record")
        canonical = record.get("canonical")
        crop = record.get("crop_member_ids")
        if not isinstance(canonical, dict) or not isinstance(crop, list) or not all(isinstance(m, str) for m in crop):
            raise BoundaryError("abstain_record")
        if sorted(crop) != canonical.get("member_ids"):
            raise BoundaryError("abstain_record")


def read_abstain_request(blob):
    """The abstain request, validated at the boundary (every field required, strict). `records` may carry
    NaN/±Infinity as Python wrote them (a hand-edited label file, design §3.5); every other field is finite."""
    if len(blob) > MAX_INPUT:
        raise BoundaryError("input_limit")
    try:
        request = json.loads(blob.decode("utf-8"), object_pairs_hook=_pairs)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise BoundaryError("invalid_json") from error
    if not isinstance(request, dict) or request.get("op") not in OPS:
        raise BoundaryError("op")
    op = request["op"]
    fields(request, REQUEST_FIELDS[op])
    for key, value in request.items():
        if key != "records":
            finite_tree(value)
    if request["schema"] != SCHEMA:
        raise BoundaryError("schema")
    identifier(request["request_id"])
    fields(request["scope"], SCOPE_FIELDS[op])
    for value in request["scope"].values():
        identifier(value)
    gateway = urlsplit(request["gateway_url"])
    if gateway.scheme != "http" or not gateway.hostname or gateway.path not in ("", "/"):
        raise BoundaryError("gateway_url")
    if op == "export":
        from canonical_bootstrap import read_settings
        read_settings(request["settings"])
        for key in ("parser_config", "kb_parser_config"):
            if not isinstance(request[key], dict):
                raise BoundaryError(key)
        if not isinstance(request["name"], str):
            raise BoundaryError("name")
        identifier(request["parse_generation"])
        return request
    for key in ("model_id", "language"):
        if not isinstance(request[key], str):
            raise BoundaryError(key)
    _read_vlm_slot(request)
    _read_object_keys(request)
    _read_records(request["records"])
    return request


# --------------------------------------------------------------------------------------------------
# Adapters (side effects replaced by name; never an algorithm)
# --------------------------------------------------------------------------------------------------

def deny(code):
    def denied(*args, **kwargs):
        raise SideEffectDenied(code)
    return staticmethod(denied)


class AbstainStorage:
    """The fork's STORAGE_IMPL inside the A/B (Decision 10; K14, K15): `get(bucket, fnm)` and
    `obj_exist(bucket, filename)` keep the signatures `adjudicate_decisions_for_eval` binds as method values
    (artifact_enrichment.py:1260, 1263; `id2image` calls bucket=, fnm=, `img_id_exists` bucket=, filename=). Its own
    GETs: a key outside `object_keys` is None / False without a request; a 200 answers the bytes / the flag; a 403
    is Go's recorded refusal and ends the process; any other answer (a failed read, 500; a backend failure, 502)
    and a transport error are None / False, as the fork's storage client answers a failed read (missing → no_crop,
    exists but unreadable → error). No write."""

    def __init__(self, request, client=None):
        import httpx
        self.base = request["gateway_url"].rstrip("/")
        self.client = client if client is not None else httpx.Client(timeout=60)
        self.allowed = {tuple(pair) for pair in request["object_keys"]}
        self.http_error = httpx.HTTPError

    def _ask(self, path, bucket, key):
        try:
            response = self.client.get(self.base + path, params={"bucket": bucket, "key": key})
        except self.http_error:
            return None
        if response.status_code == 403:
            raise SideEffectDenied("gateway_refused")
        return response if response.status_code == 200 else None

    def get(self, bucket, fnm, *args, **kwargs):
        if (bucket, fnm) not in self.allowed:
            return None
        response = self._ask("/objects/get", bucket, fnm)
        if response is None or len(response.content) > MAX_OBJECT_BYTES:
            return None
        return response.content

    def obj_exist(self, bucket, filename, *args, **kwargs):
        if (bucket, filename) not in self.allowed:
            return False
        response = self._ask("/objects/exists", bucket, filename)
        if response is None:
            return False
        try:
            body = response.json()
        except ValueError:
            raise SideEffectDenied("gateway_refused") from None
        if not isinstance(body, dict) or type(body.get("exists")) is not bool:
            raise SideEffectDenied("gateway_refused")
        return body["exists"]

    def put(self, *args, **kwargs):
        raise SideEffectDenied("object_write")

    def delete(self, *args, **kwargs):
        raise SideEffectDenied("object_write")


def abstain_vlm_lookup(request):
    """`tenant_model_service.get_model_config_by_id` as `_resolve_adjudication_bundle` imports it at call time:
    exactly (scope tenant, IMAGE2TEXT, `model_id.strip()`) → the slot's credential-free config with the chat key of
    its mode; with `vlm_unresolvable` that exact triple raises LookupError, which the fork catches into lane_off
    (producer (c)); any other triple is denied."""
    scope = request["scope"]
    vlm = request["vlm_model_config"]
    model = request["model_id"].strip()
    config = {key: value for key, value in (vlm or {}).items() if key not in ("ref", "mode")}

    def lookup(tenant_id, model_type, model_id):
        if tenant_id != scope["tenant_id"]:
            raise SideEffectDenied("tenant_scope")
        if getattr(model_type, "value", model_type) != VLM_MODEL_TYPE:
            raise SideEffectDenied("vlm_model_type")
        if not model or model_id != model:
            raise SideEffectDenied("vlm_model_ref")
        if request["vlm_unresolvable"]:
            raise LookupError("the model %s is not resolvable (Go refused its rows)" % model_id)
        if vlm is None:
            raise SideEffectDenied("vlm_model_ref")
        return dict(config, api_key=ci.chat_model_key(vlm["mode"]), model_type=VLM_MODEL_TYPE)

    return lookup


class DeniedDecisionStore:
    """`artifact_enrichment._DecisionStore` in the A/B (Decision 11): the eval path never constructs it (K15); a
    construction would be loud."""

    def __init__(self, *args, **kwargs):
        raise SideEffectDenied("decision_store")


def install_export(gateway, settings, tlm, document_service, knowledgebase_service, qdrant):
    """The export's crossings: the engine settings and the Qdrant connection over the gateway (the vendored loader
    reads them), the migration-state reads (its writes are denied), and the script's DB reads denied (Go made
    them, Decision 16)."""
    ci.set_engine_settings(settings, qdrant)
    tlm.SqlMigrationStateStore._database_records = staticmethod(gateway.state_records)
    tlm.SqlMigrationStateStore._database_insert = deny("migration_state_write")
    tlm.SqlMigrationStateStore._database_update = deny("migration_state_write")
    tlm.SqlMigrationStateStore._database_delete = deny("migration_state_write")
    document_service.get_by_id = deny("document_read")
    knowledgebase_service.get_by_id = deny("knowledgebase_read")


def install_ab(request, artifact_enrichment, tenant_model_service, tenant_llm_service, tenant_langfuse_service,
               settings, document_service, knowledgebase_service):
    """The A/B's crossings: model construction without its DB wrapper, the slot lookup, the crop storage, the
    decision store denied; `_adjudicate_candidate` stays the fork's (no `bounded_adjudicator`)."""
    ci.install_model_construction(tenant_llm_service, tenant_langfuse_service)
    tenant_model_service.get_model_config_by_id = abstain_vlm_lookup(request)
    settings.STORAGE_IMPL = AbstainStorage(request)
    artifact_enrichment._DecisionStore = DeniedDecisionStore
    document_service.get_by_id = deny("document_read")
    knowledgebase_service.get_by_id = deny("knowledgebase_read")


# --------------------------------------------------------------------------------------------------
# The mode
# --------------------------------------------------------------------------------------------------

def export_record(record, candidate):
    """`build_candidate_record`'s record with the S11 fix: `crop_member_ids` (discovery's walk order, the order of
    `crop_img_ids`, artifact_enrichment.py:684-695) placed right after `crop_img_ids`, and the bumped version."""
    if "crop_img_ids" not in record or record.get("generator_version") != VENDORED_GENERATOR_VERSION:
        raise BoundaryError("generator_version")
    out = {}
    for key, value in record.items():
        out[key] = GENERATOR_VERSION if key == "generator_version" else value
        if key == "crop_img_ids":
            out["crop_member_ids"] = list(candidate["member_ids"])
    return out


async def export(request, modules):
    """export_abstain_candidates.py:71-81 for one document: the effective config, the loader, the candidates, the
    records."""
    from canonical_enrich import _fork_module
    artifact_enrichment = _fork_module(AE_MODULE)
    gold = _fork_module("api.db.services.artifact_gold_service")
    from api.db.services.document_service import DocumentService
    from api.db.services.knowledgebase_service import KnowledgebaseService
    from common import settings
    from common.constants import ARTIFACT_ENRICHMENT_ANALYSIS_VERSION
    from rag.utils.element_grouping import grouping_effective_parser_config
    scope = request["scope"]
    gateway = ci.Gateway(request["gateway_url"])
    install_export(gateway, settings, modules["text_lexical_migration"], DocumentService, KnowledgebaseService,
                   request["settings"]["qdrant"])
    settings.docStoreConn = ci.qdrant_connection(request["gateway_url"])
    parser_config = grouping_effective_parser_config(request["parser_config"], request["kb_parser_config"],
                                                     request["name"])
    ordered = await artifact_enrichment.load_ordered_chunks_for_enrichment(
        scope["tenant_id"], scope["kb_id"], scope["doc_id"], parser_config)
    records = []
    for candidate, preview in artifact_enrichment.abstain_candidates_for_labelling(ordered, scope["doc_id"]):
        records.append(export_record(gold.build_candidate_record(
            dataset_id=scope["kb_id"], doc_id=scope["doc_id"], parse_generation=request["parse_generation"],
            grouper_version=ARTIFACT_ENRICHMENT_ANALYSIS_VERSION, candidate=candidate, ocr_preview=preview), candidate))
    return {"records": records}


async def ab(request, modules):
    """run_abstain_ab.py:36-65 after Go's reads: labels, candidates from the reading-order member ids (S11 fix),
    the vendored eval lane, the count check, the all-lane_off signal, the metric."""
    from canonical_enrich import _fork_module
    artifact_enrichment = _fork_module(AE_MODULE)
    ev = _fork_module("api.db.services.abstain_eval_service")
    tenant_model_service = _fork_module("api.db.joint_services.tenant_model_service")
    from api.db.services.document_service import DocumentService
    from api.db.services.knowledgebase_service import KnowledgebaseService
    from api.db.services.tenant_llm_service import TenantLangfuseService, TenantLLMService
    from common import settings
    install_ab(request, artifact_enrichment, tenant_model_service, TenantLLMService, TenantLangfuseService, settings,
               DocumentService, KnowledgebaseService)
    records = request["records"]
    labels = ev.labels_from_records(records)
    candidates = [{"member_ids": r["crop_member_ids"], "crop_img_ids": r.get("crop_img_ids") or [],
                   "reason": r.get("reason")} for r in records]
    raw = await artifact_enrichment.adjudicate_decisions_for_eval(
        candidates=candidates, tenant_id=request["scope"]["tenant_id"], kb_id=request["scope"]["kb_id"],
        model_id=request["model_id"], language=request["language"])
    if len(raw) != len(records):
        raise BoundaryError("decision_count")
    decisions = {r["candidate_key"]: d["decision"] for r, d in zip(records, raw)}
    all_lane_off = bool(decisions) and all(d == "lane_off" for d in decisions.values())
    return {"decisions": decisions, "ab_result": ev.run_abstain_ab(labels, decisions), "all_lane_off": all_lane_off}


async def abstain(request):
    from canonical_bootstrap import build_recording_context, load_index_modules
    modules = load_index_modules()
    with build_recording_context():
        if request["op"] == "export":
            return await export(request, modules)
        return await ab(request, modules)


def serialize_abstain_result(request, outcome):
    """The result: the request's identity and the op's outcome fields, exactly; finite; bounded by MAX_OUTPUT."""
    op = request["op"]
    if not isinstance(outcome, dict) or set(outcome) != set(RESULT_FIELDS[op]):
        raise BoundaryError("outcome")
    result = {key: request[key] for key in ("schema", "request_id", "op", "scope")}
    result.update(outcome)
    finite_tree(result)
    if op == "export":
        if not isinstance(result["records"], list) or not all(isinstance(r, dict) for r in result["records"]):
            raise BoundaryError("records")
    else:
        if not isinstance(result["decisions"], dict) or not all(isinstance(v, str) for v in result["decisions"].values()):
            raise BoundaryError("decisions")
        if not isinstance(result["ab_result"], dict):
            raise BoundaryError("ab_result")
        if type(result["all_lane_off"]) is not bool:
            raise BoundaryError("all_lane_off")
    parts = bytearray()
    for part in json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).iterencode(result):
        encoded = part.encode("utf-8")
        if len(parts) + len(encoded) > MAX_OUTPUT:
            raise BoundaryError("output_limit")
        parts.extend(encoded)
    return bytes(parts) + b"\n"


def endpoints(request):
    """The host:port pairs this mode may reach: the gateway; the A/B slot's model endpoint when a slot is set."""
    gateway = urlsplit(request["gateway_url"])
    pairs = [(gateway.hostname, gateway.port or 80)]
    if request["op"] == "ab" and request["vlm_model_config"] is not None:
        pair = ci._model_endpoint(request["vlm_model_config"], ("http", "https"))
        if pair not in pairs:
            pairs.append(pair)
    return pairs


__all__ = ["SCHEMA", "GENERATOR_VERSION", "REQUEST_FIELDS", "read_abstain_request", "AbstainStorage",
           "abstain_vlm_lookup", "DeniedDecisionStore", "install_export", "install_ab", "export_record", "export", "ab",
           "abstain", "serialize_abstain_result", "endpoints"]
