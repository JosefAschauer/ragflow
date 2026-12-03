"""Fork-side oracle of the llm_extras and chat_llm_id verdict (P-PARSERS T2 U1, pin V10).

Runs plan mode's `plan()` and admit mode's `judge()` on one plan request per document shape of the T2 design's pin
table 9.1 (V1 to V7) and prints testdata/extras_verdict_cases.json: per case the plan request, the serialized plan
result, the admit document entry, the admit verdict and the expected llm_extras, chat_llm_id and refusals. Readers:
Go internal/visioncanonical/plan_test.go and admit_test.go (each stored result and verdict passes the Go reader and
decodes to the same values); vision_sidecar/test_canonical_plan.py and test_canonical_admit.py (recomputed equal).

Run in the lab image (plan mode's fork modules, no isolation hook, as the plan tests load them):
    docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
      --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar \
      --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B harness/gen_extras_verdict.py
"""
import contextlib
import copy
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

with contextlib.redirect_stdout(sys.stderr):
    import canonical_admit as ca  # noqa: E402
    import canonical_bootstrap as b  # noqa: E402
    import canonical_plan as cp  # noqa: E402
    from test_canonical_plan import pdf_bytes, request  # noqa: E402

TENANT = "chat@Factory"
DOC_MODEL = "Qwen/Qwen3-VL-8B-Instruct-FP8___VLLM@default@VLLM"
FIELDS = [{"key": "author", "description": "the author"}]
BUILT_IN = [{"key": "update_time", "description": "", "type": "time"}]


def shape(name, parser_config, extras, chat_id, refused=(), kb=None):
    pc = dict({"layout_recognize": "DeepDOC", "chunk_token_num": 512}, **parser_config)
    req = request(pdf_bytes(3), parser_config=pc, kb_parser_config=kb)
    # Planned from the request as the file stores it (sorted keys): the range digest hashes str(parser_config).
    return name, json.loads(json.dumps(req, sort_keys=True)), extras, chat_id, list(refused)


CASES = [
    shape("V1 auto_keywords, no document llm_id", {"auto_keywords": 3}, True, TENANT),
    shape("V2 auto_questions only", {"auto_questions": 2}, True, TENANT),
    shape("V3 metadata fields", {"enable_metadata": True, "metadata": FIELDS}, True, TENANT),
    shape("V3 built_in_metadata only", {"enable_metadata": True, "built_in_metadata": BUILT_IN}, True, TENANT),
    shape("V3b toggle on, no fields", {"enable_metadata": True}, False, TENANT),
    shape("V3b fields, toggle off", {"enable_metadata": False, "metadata": FIELDS}, False, TENANT),
    shape("V3c document on, dataset off", {"enable_metadata": True, "metadata": FIELDS}, False, TENANT,
          kb={"enable_metadata": False}),
    shape("V3c document on, dataset silent", {"enable_metadata": True, "metadata": FIELDS}, True, TENANT, kb={}),
    shape("V3c document off, dataset on", {"enable_metadata": False, "metadata": FIELDS}, False, TENANT,
          kb={"enable_metadata": True}),
    shape("V4 document llm_id", {"auto_keywords": 3, "llm_id": DOC_MODEL}, True, DOC_MODEL),
    shape("V5 document llm_id empty", {"auto_keywords": 3, "llm_id": ""}, True, TENANT),
    shape("V5 document llm_id null", {"auto_keywords": 3, "llm_id": None}, True, TENANT),
    shape("V5 document llm_id 0", {"auto_keywords": 3, "llm_id": 0}, True, TENANT),
    shape("V5 document llm_id empty list", {"auto_keywords": 3, "llm_id": []}, True, TENANT),
    shape("V5 document llm_id empty dict", {"auto_keywords": 3, "llm_id": {}}, True, TENANT),
    shape("V5 document llm_id spaces", {"auto_keywords": 3, "llm_id": "   "}, True, "   "),
    shape("V6 document llm_id a list, extras", {"auto_keywords": 3, "llm_id": ["m"]}, True, "", ["chat_llm_id"]),
    shape("V6 document llm_id a dict, extras", {"auto_keywords": 3, "llm_id": {"m": 1}}, True, "", ["chat_llm_id"]),
    shape("V6 document llm_id 7, extras", {"auto_keywords": 3, "llm_id": 7}, True, "", ["chat_llm_id"]),
    shape("V6 document llm_id true, extras", {"auto_keywords": 3, "llm_id": True}, True, "", ["chat_llm_id"]),
    shape("V6 document llm_id a list, no extras", {"llm_id": ["m"]}, False, ""),
    shape("V6 document llm_id a dict, no extras", {"llm_id": {"m": 1}}, False, ""),
    shape("V6 document llm_id 7, no extras", {"llm_id": 7}, False, ""),
    shape("V6 document llm_id true, no extras", {"llm_id": True}, False, ""),
    shape("V6b document llm_id of 512 characters", {"auto_keywords": 3, "llm_id": "é" * 512}, True, "é" * 512),
    shape("V6c document llm_id of 513 characters", {"auto_keywords": 3, "llm_id": "é" * 513}, True, "", ["chat_llm_id"]),
    shape("V6d document llm_id of 513 characters, no extras", {"llm_id": "é" * 513}, False, ""),
    shape("V7 tag_kb_ids alone", {}, False, TENANT, ["tag_kb"], kb={"tag_kb_ids": ["kb2"]}),
    shape("V7 tag_kb_ids beside auto_keywords", {"auto_keywords": 3}, True, TENANT, ["tag_kb"], kb={"tag_kb_ids": ["kb2"]}),
]


def entry(req):
    return {"scope": {key: req["scope"][key] for key in ("tenant_id", "kb_id", "doc_id")}, "doc": req["doc"],
            "kb_parser_config": req["kb_parser_config"], "chunking_config": req["chunking_config"]}


def compute(req):
    """The serialized plan result and the admit verdict of one plan request."""
    parsed, binary = cp.read_plan_request(json.dumps(req).encode())
    result = json.loads(cp.serialize_plan_result(parsed, cp.plan(parsed, binary)))
    verdict = ca.judge(copy.deepcopy(entry(req)), FORK)
    ca.check_verdict(verdict)
    return result, verdict


def main():
    output = []
    for name, req, extras, chat_id, refused in CASES:
        result, verdict = compute(req)
        for side, got in (("plan", result), ("admit", verdict)):
            if (got["llm_extras"], got["chat_llm_id"], got["refused"]) != (extras, chat_id, refused):
                raise SystemExit(f"{name}: {side} {got['llm_extras']} {got['chat_llm_id'][:20]!r} {got['refused']}, "
                                 f"expected {extras} {chat_id[:20]!r} {refused}")
        output.append({"name": name, "llm_extras": extras, "chat_llm_id": chat_id, "refused": refused,
                       "plan_request": req, "plan_result": result, "admit_entry": entry(req), "admit_verdict": verdict})
    return json.dumps(output, ensure_ascii=False, indent=1, sort_keys=True)


with contextlib.redirect_stdout(sys.stderr):
    cwd = os.getcwd()
    b.write_inert_config()
    FORK = b.load_plan_modules()
    os.chdir(cwd)

if __name__ == "__main__":
    with contextlib.redirect_stdout(sys.stderr):
        text = main()
    print(text)
