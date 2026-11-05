#!/bin/bash
# usage: go_mutant.sh <name> <file> <python-replace-old> <python-replace-new> <go-test -run regex> <package>
# Applies one exact replacement to <file> in the worktree, runs the named tests in the builder (docker/go-lab-test.sh,
# GO_LAB_BUILD=build-r36), restores the file, and writes mutants/<name>.txt. A mutant is killed when the run fails.
set -u
W=/home/jo/rf/ragflow_go-revendor-r36
OUT=$(cd "$(dirname "$0")" && pwd)/$1.txt
F=$W/$2
cp "$F" "$F.r36orig"
python3 -B - "$F" "$3" "$4" <<'PY'
import sys
p, old, new = sys.argv[1:4]
s = open(p).read()
assert s.count(old) == 1, "mutation anchor not unique/absent"
open(p, "w").write(s.replace(old, new))
PY
rc=$?
if [ $rc -ne 0 ]; then mv "$F.r36orig" "$F"; echo "ANCHOR FAILED" > "$OUT"; exit 2; fi
(cd $W && GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-r36 LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision \
  bash docker/go-lab-test.sh -count=1 -run "$5" "$6") > "$OUT" 2>&1
trc=$?
mv "$F.r36orig" "$F"
if [ $trc -ne 0 ]; then echo "KILLED $1 (rc=$trc)"; else echo "SURVIVED $1"; fi | tee -a "$OUT"
