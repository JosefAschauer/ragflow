#!/usr/bin/env python3
"""Go mutant runner: copy one worktree file to the scratchpad, apply an exact replacement, overlay the copy
read-only into the offline builder (BUILDER_EXTRA) and run the named tests of one package. The worktree is never
written. Usage: gomut.py <id> <rel file> <package> <test regex> <old-file> <new-file>"""
import os, subprocess, sys, pathlib
W = "/home/jo/rf/ragflow_go-revendor-r34"
OUT = pathlib.Path(__file__).resolve().parent
mid, rel, pkg, regex, old_f, new_f = sys.argv[1:7]
src = (pathlib.Path(W) / rel).read_text()
old, new = pathlib.Path(old_f).read_text(), pathlib.Path(new_f).read_text()
if src.count(old) != 1:
    sys.exit("%s: replacement matches %d times" % (mid, src.count(old)))
mutated = OUT / (mid + "_" + pathlib.Path(rel).name)
mutated.write_text(src.replace(old, new))
env = dict(os.environ, GO_LAB_BUILD="/home/jo/rf/ragflow-go-lab/build-rc2",
           LAB_RUNTIME_VISION="/home/jo/rf/ragflow_go/.runtime/vision",
           BUILDER_EXTRA="--mount type=bind,src=%s,dst=/src/%s,readonly" % (mutated, rel))
log = OUT / (mid + ".log")
with open(log, "w") as stream:
    rc = subprocess.run(["timeout", "2400", "bash", W + "/docker/go-lab-test.sh", pkg, "-run", regex, "-count=1"],
                        env=env, stdout=stream, stderr=subprocess.STDOUT).returncode
text = log.read_text()
fails = [l.strip() for l in text.splitlines() if l.strip().startswith("--- FAIL")]
print("%s\trc=%d\t%s\t%s" % (mid, rc, "KILLED" if rc != 0 and fails else ("SURVIVED" if rc == 0 else "BUILD-FAIL?"),
                              "; ".join(fails[:6])))
