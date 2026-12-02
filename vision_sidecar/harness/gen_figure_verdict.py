"""Fork-side oracle of the figure_description verdict (P-PARSERS T1, pin V8).

Runs plan mode's `plan()` and admit mode's `judge()` on one plan request per document row of the T1 design's
pin table 9.1 (V1 to V5) and prints testdata/figure_verdict_cases.json: per case the plan request, the serialized
plan result, the admit document entry, the admit verdict and the expected flag. Readers: Go
internal/visioncanonical/plan_test.go and admit_test.go (each stored result and verdict passes the Go reader and
decodes to the same flag); vision_sidecar/test_canonical_plan.py and test_canonical_admit.py (recomputed equal).

Run in the lab image (plan mode's fork modules, no isolation hook, as the plan tests load them):
    docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
      --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar \
      --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B harness/gen_figure_verdict.py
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
    from test_canonical import epub_bytes  # noqa: E402
    from test_canonical_plan import pdf_bytes, request  # noqa: E402

DEFAULT = "vlm@Factory"


def described(name, figures, img2txt_id=DEFAULT, **overrides):
    epub = overrides.pop("epub", False)
    req = request(epub_bytes(), name="unit.epub", doc_type="doc", **overrides) if epub else request(pdf_bytes(3), **overrides)
    req["chunking_config"]["img2txt_id"] = img2txt_id
    # Planned from the request as the file stores it (sorted keys): the range digest hashes str(parser_config), so
    # its key order is part of the result.
    return name, json.loads(json.dumps(req, sort_keys=True)), figures


CASES = [
    described("V1 DeepDOC PDF, default set", True),
    described("V1 DeepDOC PDF, default a tenant_model id", True, img2txt_id="62812a38b00c11f1b27127838a5dd4f4"),
    described("V2 EPUB, default set", False, epub=True),
    described("V3 Docling PDF, default set", False, parser_config={"layout_recognize": "Docling"}),
    described("V4 DeepDOC PDF, default empty", False, img2txt_id=""),
    described("V4 DeepDOC PDF, default null", False, img2txt_id=None),
    described("V4b DeepDOC PDF, default of spaces only", True, img2txt_id="   "),
    described("V5 DeepDOC PDF, layout absent, default set", True, parser_config={"chunk_token_num": 512}),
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
    for name, req, figures in CASES:
        result, verdict = compute(req)
        if result["figure_description"] is not figures or verdict["figure_description"] is not figures:
            raise SystemExit(f"{name}: plan {result['figure_description']}, admit {verdict['figure_description']}, "
                             f"expected {figures}")
        output.append({"name": name, "figure_description": figures, "plan_request": req, "plan_result": result,
                       "admit_entry": entry(req), "admit_verdict": verdict})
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
