#!/usr/bin/env bash
# RC-247 U-G: run the forkquery pins once per mutant written by make_mutants.py, the mutated file overlaid read-only
# on the builder's /src (docker/go-lab-test.sh BUILDER_EXTRA). A mutant is killed when the run fails with test
# failures (not a build error). Usage: run_mutants.sh <repo> [mutant ...]
set -u
REPO=$1; shift
HERE=$(cd "$(dirname "$0")" && pwd)
mutants=("$@")
if [ ${#mutants[@]} -eq 0 ]; then
  mapfile -t mutants < <(cd "$HERE" && ls *.go.mut | sed 's/\.go\.mut$//')
fi
for m in "${mutants[@]}"; do
  target=$(cat "$HERE/$m.target")
  GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision \
    BUILDER_EXTRA="--mount type=bind,src=$HERE/$m.go.mut,dst=/src/$target,readonly" \
    timeout 1500 bash "$REPO/docker/go-lab-test.sh" ./internal/forkquery/ -run 'TestStagesThree|TestRecordedRequestsAreAdmitted|TestRefusals' -v \
    > "$HERE/$m.out.txt" 2>&1
  rc=$?
  fails=$(grep -E '^\s*--- FAIL' "$HERE/$m.out.txt" | sed 's/ (.*//; s/^ *--- FAIL: //' | tr '\n' ' ')
  build=$(grep -cE '\[build failed\]|cannot use|undefined:|declared and not used' "$HERE/$m.out.txt")
  echo "$m rc=$rc build_errors=$build failed: $fails"
done
