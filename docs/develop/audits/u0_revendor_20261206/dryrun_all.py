"""all_files=True dry run; auto-iterate lab-change decisions (retire each fork-moved lab change), record the order."""
import json, re, sys
from pathlib import Path
REPO = Path("/home/jo/rf/ragflow_go-u0")
sys.path.insert(0, str(REPO / "vision_sidecar"))
import vendor_tool as vt
commit, out = sys.argv[1], sys.argv[2]
m = vt.load_manifest(REPO / "vision_sidecar/manifest.json")
retire, log = [], []
pat = re.compile(r"Lab-changed file needs an explicit decision: (\S+) \(register ([^)]*)\)")
while True:
    try:
        new, blobs, rep = vt.plan_update("/home/jo/rf/ragflow_p1", commit, [], REPO / "vision_sidecar/vendor", m,
                                         all_files=True, retire=retire)
    except ValueError as e:
        s = str(e); mm = pat.search(s)
        if mm:
            retire.append(mm.group(1)); log.append({"retire": mm.group(1), "register": mm.group(2)}); continue
        json.dump({"refused": s.splitlines(), "retire": retire, "log": log}, open(out, "w"), indent=1)
        print("REFUSED"); print(s); print("retire:", retire); sys.exit(1)
    break
json.dump({"retire": retire, "log": log, "report": rep}, open(out, "w"), indent=1, sort_keys=True)
print(json.dumps({"retire": retire, "updated": len(rep["updated"]), "new": len(rep["new"]), "introduced": rep["closure"]["introduced"]}, indent=1))
