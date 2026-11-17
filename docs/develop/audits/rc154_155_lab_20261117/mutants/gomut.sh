#!/usr/bin/env bash
# gomut.sh <name> <repo-relative file> <spec name> <pkg> <-run regexp>
# Unit 4 Go mutant runner: overlays a mutated copy of <file> (the first occurrence of specs/<spec>.old replaced by
# specs/<spec>.new) read-only over the builder's /src/<file> (BUILDER_EXTRA) and runs the named tests. KILLED needs
# a test failure; a build failure is reported as such (a mutant that does not compile proves nothing).
# Environment: GO_LAB_BUILD, LAB_RUNTIME_VISION (as docker/go-lab-test.sh); GOMUT_FLAGS extra go test flags
# (e.g. -tags integration); GOMUT_RUNNER the runner script (default docker/go-lab-test.sh; the MySQL pins use
# docker/go-lab-mysql-it.sh); MUT_WORK the work directory (default ${TMPDIR:-/tmp}/u4mut).
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../../../.." && pwd)
WORK=${MUT_WORK:-${TMPDIR:-/tmp}/u4mut}
RUNNER=${GOMUT_RUNNER:-$REPO/docker/go-lab-test.sh}
name=$1 file=$2 spec=$3 pkg=$4 run=$5
mkdir -p "$WORK"
out="$WORK/$name.$(basename "$file")"
python3 -B - "$REPO/$file" "$HERE/specs/$spec.old" "$HERE/specs/$spec.new" "$out" <<'EOF'
import sys
src, old, new, out = sys.argv[1:]
text, o, n = open(src).read(), open(old).read(), open(new).read()
if o not in text:
    sys.exit("mutant text not found")
open(out, "w").write(text.replace(o, n, 1))
EOF
[ $? = 0 ] || { echo "$name: MUTANT NOT APPLIED"; exit 2; }
BUILDER_EXTRA="--mount type=bind,src=$out,dst=/src/$file,readonly ${BUILDER_EXTRA:-}" timeout 2400 bash "$RUNNER" -count=1 ${GOMUT_FLAGS:-} \
  -run "$run" "$pkg" > "$WORK/$name.log" 2>&1
rc=$?
if grep -q "build failed" "$WORK/$name.log"; then echo "$name: BUILD FAILED (no verdict)"
elif grep -q "^--- FAIL" "$WORK/$name.log"; then echo "$name: KILLED"; grep -m3 -E -- "--- FAIL|_test.go:[0-9]+: " "$WORK/$name.log"
elif [ $rc = 0 ]; then echo "$name: SURVIVED"; else echo "$name: ERROR rc=$rc"; tail -5 "$WORK/$name.log"; fi
