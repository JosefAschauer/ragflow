"""mutant.py <src vision_sidecar> <dst dir> <vendor-relative file> <old> <new>: copy, mutate once, re-record manifest."""
import hashlib, json, shutil, sys
from pathlib import Path
src, dst, rel, old, new = sys.argv[1:6]
dst = Path(dst)
if dst.exists(): shutil.rmtree(dst)
shutil.copytree(src, dst, symlinks=True)
f = dst / "vendor" / rel; s = f.read_text()
assert s.count(old) == 1, ("count", s.count(old)); f.write_text(s.replace(old, new))
mp = dst / "manifest.json"; m = json.loads(mp.read_text()); b = f.read_bytes()
m["files"][rel].update(sha256=hashlib.sha256(b).hexdigest(), bytes=len(b))
mp.write_text(json.dumps(m, indent=2, sort_keys=True) + "\n"); print("mutated", rel)
