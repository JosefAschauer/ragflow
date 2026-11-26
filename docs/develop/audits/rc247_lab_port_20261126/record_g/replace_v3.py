"""RC-247 U-G: replace case V3 of internal/forkquery/testdata/recorded_requests.json (derived by rule until now) with
the recorded with_global sequence of rc247_stages3_requests.json, verbatim, and extend the provenance. Every other
case stays byte-identical (the file's own format: indent 1, trailing newline). Usage: python3 -B replace_v3.py <repo>"""
import json
import sys
from pathlib import Path

testdata = Path(sys.argv[1]) / "internal" / "forkquery" / "testdata"
target = testdata / "recorded_requests.json"
fixture = json.loads(target.read_text(encoding="utf-8"))
stages3 = json.loads((testdata / "rc247_stages3_requests.json").read_text(encoding="utf-8"))
NOTE = (" Case V3 was replaced 2026-11-26 (RC-247, invariant 262) by the recorded with_global sequence of "
        "rc247_stages3_requests.json (its provenance): a fresh worker, KBV at stages 3, the per-dataset collection "
        "with vision_global (schema read, then the split stage 1 S23s) and the legacy collection without it (S19); "
        "replacer docs/develop/audits/rc247_lab_port_20261126/record_g/replace_v3.py.")
if NOTE in fixture["provenance"]:
    raise SystemExit("already replaced")
if fixture["provenance"].count(" V3 ") != 1:
    raise SystemExit("V3 is not named once among the derived cases")
# V3 leaves the r36 list of cases derived by rule.
fixture["provenance"] = fixture["provenance"].replace(" V3 ", " ") + NOTE
fixture["cases"]["V3"] = stages3["cases"]["with_global"]
target.write_text(json.dumps(fixture, indent=1) + "\n", encoding="utf-8")
