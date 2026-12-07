"""mutant.py <worktree> <dest> <vendored rel path> <old> <new>

Copies <worktree>/vision_sidecar to <dest>/vision_sidecar, symlinks <dest>/internal to the worktree's,
replaces <old> (must occur exactly as often as it is listed: every occurrence) with <new> in
vision_sidecar/vendor/<rel>, and updates that file's manifest sha256 and bytes."""
import hashlib, json, os, shutil, sys

wt, dest, rel, old, new = sys.argv[1:6]
side = os.path.join(dest, "vision_sidecar")
if os.path.exists(dest):
    shutil.rmtree(dest)
os.makedirs(dest)
shutil.copytree(os.path.join(wt, "vision_sidecar"), side, symlinks=True)
os.symlink(os.path.join(wt, "internal"), os.path.join(dest, "internal"))
path = os.path.join(side, "vendor", rel)
src = open(path, encoding="utf-8").read()
n = src.count(old)
if n == 0:
    sys.exit("old text not found")
data = src.replace(old, new).encode("utf-8")
open(path, "wb").write(data)
mpath = os.path.join(side, "manifest.json")
raw = open(mpath, encoding="utf-8").read()
manifest = json.loads(raw)
files = manifest["files"] if "files" in manifest else manifest
entry = files[rel]
entry["sha256"] = hashlib.sha256(data).hexdigest()
entry["bytes"] = len(data)
open(mpath, "w", encoding="utf-8").write(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
print(f"replaced {n} occurrence(s) in {rel}; manifest updated")
