"""WP9 U11c wire frames of `fork-abstain.v1` (wp9_u11_design.md §3.5), shared by the Python reader tests
(test_canonical_abstain.py) and the Go request/result tests (internal/visioncanonical, U11d):

  python -B harness/wp9_abstain_frames.py  -> ../testdata/abstain_frames.json

Every frame is carried as JSON text, so both sides parse the identical bytes (the `records` of an A/B request are
json.dumps(ensure_ascii=False) of the values, the bytes pyvalue.JSONDumps writes; NaN/±Infinity by name).
- `accepted`: requests both readers admit, with the host:port pairs `endpoints()` derives (AB-1b);
- `refused`: one mutation each, with the boundary code the Python reader raises (AG-6);
- `results`: an outcome and the result bytes `serialize_abstain_result` writes for it;
- `invalid_results`: results Go's validator refuses (AG-7, AB-14), with the reason.
Pure: no vendored import; test_canonical_abstain diffs the committed file against this generator.
"""
import copy
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
sys.path.insert(0, str(SIDECAR))
OUT = SIDECAR / "testdata" / "abstain_frames.json"

MODEL = "62812a38b00c11f1b27127838a5dd4f4"
QDRANT = {"sparse_model": "token", "sparse_vocab_size": 2 ** 32, "text_index_tokenizer": "multilingual"}


def record(key, crop, canonical_ids, crops, label="merge", **extra):
    out = {"candidate_key": key,
           "canonical": {"dataset_id": "kb", "doc_id": "doc", "parse_generation": "log-1", "grouper_version": "7",
                         "member_ids": canonical_ids},
           "reason": "formula_split", "page_num": 1, "crop_img_ids": crops, "crop_member_ids": crop,
           "ocr_preview": "Müller — 中", "label": label, "labeler": "ann",
           "labeled_at": "2026-11-01T00:00:00+00:00", "generator_version": "p2-4a-2",
           "exported_at": "2026-11-01T00:00:00.123456+00:00"}
    out.update(extra)
    return out


def export_request(**changes):
    request = {"schema": "fork-abstain.v1", "request_id": "abstain-export-kb-doc-1762790400000000000", "op": "export",
               "scope": {"tenant_id": "tenant", "kb_id": "kb", "doc_id": "doc"}, "gateway_url": "http://forkindex:18090",
               "settings": {"qdrant": dict(QDRANT)}, "parser_config": {"chunk_token_num": 512},
               "kb_parser_config": {"chunk_token_num": 0, "enable_vision_rag": True}, "name": "fixture.pdf",
               "parse_generation": "log-1"}
    request.update(changes)
    return request


def slot(**changes):
    config = {"ref": MODEL, "llm_factory": "OpenAI-API-Compatible", "llm_name": "vlm-model", "model_type": "image2text",
              "api_base": "http://chat-stub:8080/v1", "max_tokens": 4096, "mode": "stub",
              "runtime_model_name": "vlm-model"}
    config.update(changes)
    return config


def ab_request(**changes):
    request = {"schema": "fork-abstain.v1", "request_id": "abstain-ab-kb-1762790400000000000", "op": "ab",
               "scope": {"tenant_id": "tenant", "kb_id": "kb"}, "gateway_url": "http://forkindex:18090",
               "model_id": " " + MODEL + " ", "language": "English", "vlm_model_config": slot(),
               "vlm_unresolvable": False, "object_keys": [["kb", "crop-2"], ["kb", "crop-3"]],
               "records": [record("k1", ["b", "a"], ["a", "b"], ["kb-crop-2", "kb-crop-3"], score=1.0, big=10 ** 20),
                           record("k2", ["c", "d"], ["c", "d"], ["kb-crop-4", "kb-crop-5"], label="split")]}
    request.update(changes)
    return request


def text(value):
    return json.dumps(value, ensure_ascii=False)


def mutate(base, edit):
    request = copy.deepcopy(base)
    edit(request)
    return request


def records_with(**changes):
    def edit(request):
        request["records"][0].update(changes)
    return edit


def without_crop_member_ids(request):
    del request["records"][0]["crop_member_ids"]


ACCEPTED = [
    # AX-18: vision on, no picker, enrichment off: exported (no check_inputs).
    ("export", export_request(), [["forkindex", 18090]]),
    ("ab stub slot", ab_request(), [["forkindex", 18090], ["chat-stub", 8080]]),
    ("ab cloud slot", ab_request(vlm_model_config=slot(mode="cloud", api_base="https://openrouter.ai/api/v1")),
     [["forkindex", 18090], ["openrouter.ai", 443]]),
    # Producer (a): the model strips to empty; no slot.
    ("ab empty model", ab_request(model_id="  ", vlm_model_config=None), [["forkindex", 18090]]),
    # Producer (c): Go refused the model.
    ("ab unresolvable", ab_request(model_id="legacy-id", vlm_model_config=None, vlm_unresolvable=True),
     [["forkindex", 18090]]),
    # AG-8b: a hand-edited record with NaN/±Infinity in an unread key crosses as Python carries it.
    ("ab nonfinite record", mutate(ab_request(), records_with(note=[float("nan"), float("inf"), float("-inf")])),
     [["forkindex", 18090], ["chat-stub", 8080]]),
    # AB-1b (review r1 F2): urlsplit lowercases the host, reads the port as an int, and `port or default` maps 0.
    ("ab host upper case", ab_request(vlm_model_config=slot(api_base="http://CHAT-STUB:8080/v1")),
     [["forkindex", 18090], ["chat-stub", 8080]]),
    ("ab port zero-padded", ab_request(vlm_model_config=slot(api_base="http://chat-stub:08080/v1")),
     [["forkindex", 18090], ["chat-stub", 8080]]),
    ("ab port zero", ab_request(vlm_model_config=slot(api_base="https://chat-stub:0/v1")),
     [["forkindex", 18090], ["chat-stub", 443]]),
    ("ab https host upper case", ab_request(vlm_model_config=slot(api_base="https://API.Example.com/v1")),
     [["forkindex", 18090], ["api.example.com", 443]]),
    # Review r1 F3: an api_base past 255 bytes, and one with a trailing space; the reader caps neither.
    ("ab long api_base", ab_request(vlm_model_config=slot(api_base="http://chat-stub:8080/" + "v" * 300)),
     [["forkindex", 18090], ["chat-stub", 8080]]),
    ("ab api_base trailing space", ab_request(vlm_model_config=slot(api_base="http://chat-stub:8080/v1 ")),
     [["forkindex", 18090], ["chat-stub", 8080]]),
]

REFUSED = [
    ("export extra key", export_request(extra=1), "envelope_fields"),
    ("ab extra key", ab_request(extra=1), "envelope_fields"),
    ("ab missing records", mutate(ab_request(), lambda r: r.pop("records")), "envelope_fields"),
    ("op unknown", export_request(op="import"), "op"),
    ("schema", export_request(schema="fork-enrich.v1"), "schema"),
    ("ab scope with doc_id", ab_request(scope={"tenant_id": "tenant", "kb_id": "kb", "doc_id": "doc"}), "envelope_fields"),
    ("request_id", export_request(request_id="a b"), "identifier"),
    ("scope identifier", export_request(scope={"tenant_id": "tenant", "kb_id": "k/b", "doc_id": "doc"}), "identifier"),
    ("gateway_url", export_request(gateway_url="https://forkindex:18090"), "gateway_url"),
    ("settings", export_request(settings={"qdrant": dict(QDRANT, sparse_model="bm25")}), "qdrant_settings"),
    ("parser_config", export_request(parser_config=[]), "parser_config"),
    ("kb_parser_config", export_request(kb_parser_config=None), "kb_parser_config"),
    ("name", export_request(name=5), "name"),
    ("parse_generation", export_request(parse_generation=""), "identifier"),
    ("nonfinite outside records", export_request(kb_parser_config={"chunk_token_num": float("nan")}), "json_number"),
    # Review r1 F4: the raw texts json.dumps never writes: a repeated key, a number that overflows to inf.
    ("parser_config repeated key", text(export_request()).replace('"chunk_token_num": 512', '"chunk_token_num": 512, "chunk_token_num": 512'),
     "duplicate_json_key"),
    ("kb_parser_config overflow", text(export_request()).replace('"chunk_token_num": 0', '"chunk_token_num": 1e400'),
     "json_number"),
    ("unresolvable with a slot", ab_request(vlm_unresolvable=True), "vlm_unresolvable"),
    ("unresolvable not bool", ab_request(vlm_model_config=None, vlm_unresolvable="yes"), "vlm_unresolvable"),
    ("unresolvable empty model", ab_request(model_id=" ", vlm_model_config=None, vlm_unresolvable=True), "vlm_unresolvable"),
    ("slot ref not the stripped model", ab_request(model_id="other"), "vlm_model_ref"),
    ("slot with an empty model", ab_request(model_id=""), "vlm_model_ref"),
    ("model without slot", ab_request(vlm_model_config=None), "vlm_model_config"),
    ("slot credential", ab_request(vlm_model_config=slot(api_key="k")), "vlm_model_credential"),
    ("slot type", ab_request(vlm_model_config=slot(model_type="chat")), "vlm_model_type"),
    ("slot endpoint", ab_request(vlm_model_config=slot(api_base="ftp://x/v1")), "model_endpoint"),
    ("model_id not str", ab_request(model_id=5, vlm_model_config=None), "model_id"),
    ("language not str", ab_request(language=None), "language"),
    ("object_keys bucket", ab_request(object_keys=[["kb2", "crop-2"]]), "object_keys"),
    ("object_keys repeated", ab_request(object_keys=[["kb", "crop-2"], ["kb", "crop-2"]]), "object_keys"),
    ("records empty", ab_request(records=[]), "records"),
    # AB-13 (D23): an int candidate_key.
    ("candidate_key int", mutate(ab_request(), records_with(candidate_key=1)), "abstain_record"),
    # AB-5b (D18): crop_member_ids absent / a str / not a permutation / repeated.
    ("crop_member_ids absent", mutate(ab_request(), without_crop_member_ids), "abstain_record"),
    ("crop_member_ids str", mutate(ab_request(), records_with(crop_member_ids="ab")), "abstain_record"),
    ("crop_member_ids other", mutate(ab_request(), records_with(crop_member_ids=["a", "c"])), "abstain_record"),
    ("crop_member_ids repeated", mutate(ab_request(), records_with(crop_member_ids=["a", "a"])), "abstain_record"),
]

EXPORT_RECORD = {"candidate_key": "c0ffee00c0ffee00",
                 "canonical": {"dataset_id": "kb", "doc_id": "doc", "parse_generation": "log-1", "grouper_version": "7",
                               "member_ids": ["a", "b"]},
                 "reason": "formula_split", "page_num": 1, "crop_img_ids": ["kb-crop-3", "kb-crop-2"],
                 "crop_member_ids": ["b", "a"], "ocr_preview": "Müller", "label": None, "labeler": None,
                 "labeled_at": None, "generator_version": "p2-4a-2", "exported_at": "2026-11-10T12:30:05+00:00"}
AB_OUTCOME = {"decisions": {"k1": "merge", "k2": "no_crop"},
              "ab_result": {"p1_only": {"n": 2}, "p1_vlm": {"n": 2, "false_merge_rate": None, "coverage": 0.5},
                            "deltas": {"coverage": 0.5}},
              "all_lane_off": False}

RESULTS = [
    ("export", export_request(), {"records": [EXPORT_RECORD]}),
    ("export empty", export_request(), {"records": []}),
    ("ab", ab_request(), AB_OUTCOME),
    ("ab lane_off", ab_request(model_id="  ", vlm_model_config=None),
     {"decisions": {"k1": "lane_off", "k2": "lane_off"}, "ab_result": {"deltas": {"coverage": 0.0}}, "all_lane_off": True}),
]


def ab_result_text(**changes):
    result = {"schema": "fork-abstain.v1", "request_id": "abstain-ab-kb-1762790400000000000", "op": "ab",
              "scope": {"tenant_id": "tenant", "kb_id": "kb"}}
    result.update(copy.deepcopy(AB_OUTCOME))
    result.update(changes)
    for key in [k for k, v in changes.items() if v is DROP]:
        del result[key]
    return text(result)


DROP = object()

INVALID_RESULTS = [
    ("ab extra key", ab_result_text(executed=[]), "extra key"),
    ("ab missing all_lane_off", ab_result_text(all_lane_off=DROP), "missing all_lane_off"),
    ("ab all_lane_off not bool", ab_result_text(all_lane_off=0), "non-bool all_lane_off"),
    ("ab all_lane_off null", ab_result_text(all_lane_off=None), "null all_lane_off"),
    # AB-14: a decision for a key that was not sent.
    ("ab decision not sent", ab_result_text(decisions={"k1": "merge", "k9": "split"}), "decision key not sent"),
    ("ab more decisions than records", ab_result_text(decisions={"k1": "merge", "k2": "split", "k3": "merge"}),
     "more decisions than records"),
    ("ab identity", ab_result_text(request_id="abstain-ab-kb-1"), "request_id differs"),
]


def frames():
    from canonical_abstain import serialize_abstain_result
    return {
        "accepted": [{"name": n, "request": text(r), "endpoints": e} for n, r, e in ACCEPTED],
        "refused": [{"name": n, "request": r if isinstance(r, str) else text(r), "code": c} for n, r, c in REFUSED],
        "results": [{"name": n, "request": text(r), "outcome": text(o),
                     "result": serialize_abstain_result(r, o).decode("utf-8")} for n, r, o in RESULTS],
        "invalid_results": [{"name": n, "request": text(ab_request()), "result": t, "reason": why}
                            for n, t, why in INVALID_RESULTS],
    }


def render():
    return json.dumps(frames(), indent=1, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] == ["--write"]:
        OUT.write_text(render(), encoding="utf-8")
    else:
        sys.stdout.write(render())
