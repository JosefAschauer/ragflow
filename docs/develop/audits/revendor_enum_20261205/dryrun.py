"""Dry-run vendor_tool.plan_update (writes nothing to the vendor) for a path set.
Usage: python3 -B dryrun.py <commit> <paths_file> <exclude_file|-> <out_json>"""
import json, sys
from pathlib import Path
REPO = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPO / "vision_sidecar"))
import vendor_tool as vt
commit, paths_file, excl_file, out = sys.argv[1:5]
paths = [l for l in Path(paths_file).read_text().split() if l]
excl = set(Path(excl_file).read_text().split()) if excl_file != "-" else set()
paths = [p for p in paths if p not in excl]
m = vt.load_manifest(REPO / "vision_sidecar/manifest.json")
retire = [p for p in paths if m["files"].get(p, {}).get("lab_change")]
try:
    new, blobs, rep = vt.plan_update("/home/jo/rf/ragflow_p1", commit, paths, REPO / "vision_sidecar/vendor", m, retire=retire)
except ValueError as e:
    json.dump({"refused": str(e).splitlines(), "paths": len(paths), "retire": retire}, open(out, "w"), indent=1)
    print("REFUSED\n" + str(e)); sys.exit(1)
json.dump(rep, open(out, "w"), indent=1, sort_keys=True)
print(json.dumps({"paths": len(paths), "retire": retire, "updated": len(rep["updated"]), "new": len(rep["new"]),
                  "retired": rep["retired"], "introduced": rep["closure"]["introduced"],
                  "resolved": rep["closure"]["resolved"], "missing_local_imports": rep["missing_local_imports"],
                  "tests_required": len(rep["tests_required"])}, indent=1))
