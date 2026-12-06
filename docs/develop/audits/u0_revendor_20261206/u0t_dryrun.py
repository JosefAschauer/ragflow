"""U0-T surrounding check (read-only): plan_update --all at the target with the eight retires of dryrun_all_de13.json.

Step 1 prints the closure refusals with their keys; step 2 accepts the two reviewed false positives (DESIGN §2.4, keys
read from step 1's output) and must refuse with exactly refusal 1 (chunk_builder.py). plan_update writes nothing."""
import json
import re
import sys
from pathlib import Path

REPO = Path("/home/jo/rf/ragflow_go-u0")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "vision_sidecar"))
import vendor_tool as vt  # noqa: E402

commit, out = sys.argv[1], sys.argv[2]
manifest = vt.load_manifest(REPO / "vision_sidecar/manifest.json")
retire = json.loads((HERE / "dryrun_all_de13.json").read_text())["retire"]
FALSE_POSITIVES = ("test/unit_test/api/db/services/test_rc267_u8_settle_gate.py",
                   "test/unit_test/rag/utils/test_rc267_vision_collection_names.py")


def run(accept):
    try:
        vt.plan_update("/home/jo/rf/ragflow_p1", commit, [], REPO / "vision_sidecar/vendor", manifest,
                       all_files=True, retire=retire, accept=accept)
    except ValueError as error:
        return str(error).splitlines()
    return []


first = run({})
keys = dict(re.search(r" \[key: (.+)=(\d+)\]$", line).groups() for line in first)
accept = {k: int(n) for k, n in keys.items() if k.split(" ")[1] in FALSE_POSITIVES}
second = run(accept)
record = {"commit": commit, "retire": retire, "step1_refused": first, "accept": accept, "step2_refused": second}
Path(out).write_text(json.dumps(record, indent=1) + "\n")
print(json.dumps(record, indent=1))
EXPECTED_ACCEPT = {  # DESIGN §2.4: exactly refusals 2 and 3, each at count 1
    "attribute test/unit_test/api/db/services/test_rc267_u8_settle_gate.py api/db/services/document_service.py TaskService": 1,
    "call test/unit_test/rag/utils/test_rc267_vision_collection_names.py rag/utils/vision_rag.py vision_index_name "
    "too many positional arguments (3 given)": 1}
ok = accept == EXPECTED_ACCEPT and len(second) == 1 and "merge_vision_indexes_parser_config" in second[0]
print("EXPECTED" if ok else "UNEXPECTED")
sys.exit(0 if ok else 1)
