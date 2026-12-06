"""Record R1 lab changes in the manifest: bytes/sha256 from the vendor bytes; lab_change per spec.
Usage: python3 -B record_lab_changes.py <repo> <spec.json>
spec: {path: {"reason": str, "register": [..], "plan": str, "mode": "reported"|"carry"}}
reported: the entry was retired to the fork blob by update; fork_sha256 = that entry's sha256 (blob at entry commit).
carry: the entry already is a lab change; fork_sha256/commit unchanged; reason/register/plan replaced."""
import hashlib, json, sys
from pathlib import Path
repo = Path(sys.argv[1]); spec = json.load(open(sys.argv[2]))
sys.path.insert(0, str(repo / "vision_sidecar"))
import vendor_tool as vt
mp = repo / "vision_sidecar/manifest.json"
m = vt.load_manifest(mp)
for path, s in spec.items():
    e = m["files"][path]
    blob = (repo / "vision_sidecar/vendor" / path).read_bytes()
    if s["mode"] == "reported":
        assert not e.get("lab_change"), path
        fork_sha = e["sha256"]
    else:
        assert e.get("lab_change"), path
        fork_sha = e["lab_change"]["fork_sha256"]
    e["lab_change"] = {"fork_sha256": fork_sha, "plan": s["plan"], "reason": s["reason"], "register": s["register"]}
    e["bytes"] = len(blob); e["sha256"] = hashlib.sha256(blob).hexdigest()
    assert e["sha256"] != fork_sha, f"{path}: bytes equal the fork blob, not a lab change"
mp.write_text(vt.render_manifest(m))
print("recorded", len(spec))
