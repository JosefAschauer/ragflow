#!/bin/bash
# usage: py_mutant.sh <name> <file under vision_sidecar> <old> <new> <unittest ids...>
# One exact replacement in a scratch copy of the worktree's vision_sidecar (MW, with conf/internal links), the named
# unittest ids in the lab image (suite_run.sh, --network none), then the file is restored. Killed = the run fails.
set -u
MW=/tmp/claude-1000/-home-jo-rf-ragflow-go/c9fc13f3-8289-4b08-8aab-8b0ad872ef79/scratchpad/r36/mw
HERE=$(cd "$(dirname "$0")" && pwd)
NAME=$1; F=$MW/vision_sidecar/$2; OLD=$3; NEW=$4; shift 4
cp "$F" "$F.r36orig"
python3 -B - "$F" "$OLD" "$NEW" <<'PY' || { mv "$F.r36orig" "$F"; echo "ANCHOR FAILED" > "$HERE/$NAME.txt"; exit 2; }
import sys
p, old, new = sys.argv[1:4]
s = open(p).read()
assert s.count(old) == 1, "mutation anchor not unique/absent"
open(p, "w").write(s.replace(old, new))
PY
bash "$HERE/../suite_run.sh" "$MW" -v "$@" > "$HERE/$NAME.txt" 2>&1
rc=$?
mv "$F.r36orig" "$F"
if [ $rc -ne 0 ]; then echo "KILLED $NAME (rc=$rc)"; else echo "SURVIVED $NAME"; fi | tee -a "$HERE/$NAME.txt"
