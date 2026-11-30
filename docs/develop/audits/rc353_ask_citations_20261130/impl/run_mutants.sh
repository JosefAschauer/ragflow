#!/usr/bin/env bash
# Run each mutant (manifest from make_mutants.py) against its pins and record
# the kill mode:
#   KILLED/test  - a pinned test failed on an assertion
#   KILLED/panic - a pinned test panicked
#   BUILD        - the mutant did not compile (not a kill: rewrite the mutant)
#   SURVIVED     - every pinned test passed
# Only failures of the named pins count: under -tags manual, build.sh also runs
# deepdoc/native, whose manual tests fail independently of this change.
# Usage: run_mutants.sh <manifest> <result-file>
set -u
cd /home/jo/rf/ragflow_go-rc353
MAN=$1
RES=$2
D=$(dirname "$MAN")
: > "$RES"
while IFS=$'\t' read -r mid rel copy run pkg extra; do
  log="$D/$mid.log"
  # shellcheck disable=SC2086
  flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock env GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm \
    LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision \
    BUILDER_EXTRA="${extra:-} --mount type=bind,src=$copy,dst=/src/$rel,readonly" \
    bash docker/go-lab-test.sh -run "$run" -v $pkg > "$log" 2>&1
  python3 -B -I - "$mid" "$run" "$log" >> "$RES" <<'EOF'
import re, sys
mid, run, log = sys.argv[1:4]
text = open(log, encoding="utf-8", errors="replace").read()
pins = re.compile(r"^(?:%s)$" % run)
failed = sorted({m for m in re.findall(r"^\s*--- FAIL: (\S+)", text, re.M) if pins.match(m.split("/")[0])})
passed = sorted({m for m in re.findall(r"^\s*--- PASS: (\S+)", text, re.M) if pins.match(m) and "/" not in m})
if re.search(r"\[build failed\]|\[setup failed\]|^# ragflow/", text, re.M):
    mode = "BUILD"
elif re.search(r"^panic: ", text, re.M):
    mode = "KILLED/panic"
elif failed:
    mode = "KILLED/test"
else:
    mode = "SURVIVED"
print(f"{mid}\t{mode}\tpins={run}\tfailed={','.join(f for f in failed if '/' not in f)}\tpassed={','.join(passed)}")
EOF
done < "$MAN"
