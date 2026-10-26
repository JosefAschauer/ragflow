#!/usr/bin/env python3
"""Sidecar mutant: copy the scratch base tree, apply one exact replacement, run the named unittest target on the host
(python3 -B, venv) or in the lab image (suite_run.sh). Usage: scmut.py <id> <host|lab> <rel file> <target> <old> <new>"""
import os, pathlib, shutil, subprocess, sys
S = pathlib.Path(__file__).resolve().parent
mid, where, rel, target, old_f, new_f = sys.argv[1:7]
tree = S / mid
if tree.exists():
    shutil.rmtree(tree)
shutil.copytree(S / "base", tree, symlinks=True)
path = tree / rel
src = path.read_text()
old, new = pathlib.Path(old_f).read_text(), pathlib.Path(new_f).read_text()
if src.count(old) != 1:
    sys.exit("%s: replacement matches %d times" % (mid, src.count(old)))
path.write_text(src.replace(old, new))
if rel.startswith("vendor/"):
    import hashlib, json
    m = json.loads((tree / "manifest.json").read_text())
    entry = m["files"][rel[len("vendor/"):]]
    blob = path.read_bytes()
    entry.update(sha256=hashlib.sha256(blob).hexdigest(), bytes=len(blob))
    (tree / "manifest.json").write_text(json.dumps(m))
log = S / (mid + ".log")
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
if where == "host":
    cmd = ["/home/jo/.venv/bin/python", "-B", "-m", "unittest", "-v", target]
    cwd = tree
else:
    cmd = ["bash", "/home/jo/rf/ragflow_go-revendor-r34/docs/develop/audits/vision_critical_path_20261018/revendor_r34/core/suite_run.sh",
           str(tree), "-v", target]
    cwd = S
with open(log, "w") as stream:
    rc = subprocess.run(cmd, cwd=cwd, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=3000).returncode
text = log.read_text()
bad = [l for l in text.splitlines() if l.endswith("... FAIL") or l.endswith("... ERROR")]
print("%s\t%s\trc=%d\t%s\t%s" % (mid, where, rc, "KILLED" if rc != 0 else "SURVIVED", "; ".join(b.split(" (")[0] for b in bad[:5])))
