#!/usr/bin/env bash
# Run each mutant (manifest from make_mutants.py) against its pins; a mutant is
# KILLED when the pinned tests fail. Usage: run_mutants.sh <manifest> <result-file>
set -u
cd /home/jo/rf/ragflow_go-rc353
MAN=$1
RES=$2
D=$(dirname "$MAN")
: > "$RES"
while IFS=$'\t' read -r mid rel copy run pkg; do
  log="$D/$mid.log"
  # shellcheck disable=SC2086
  flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock env GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm \
    LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision \
    BUILDER_EXTRA="--mount type=bind,src=$copy,dst=/src/$rel,readonly" \
    bash docker/go-lab-test.sh -run "$run" -v $pkg > "$log" 2>&1
  rc=$?
  fails=$(grep -E '^\s*--- FAIL: ' "$log" | sed -E 's/^\s*--- FAIL: ([^ ]+).*/\1/' | sort -u | tr '\n' ' ')
  panics=$(grep -c '^panic:' "$log")
  passes=$(grep -cE '^\s*--- PASS: ' "$log")
  if [ $rc -ne 0 ]; then verdict=KILLED; else verdict=SURVIVED; fi
  printf '%s\t%s\trc=%s\tfail=[%s]\tpanic=%s\tpass=%s\n' "$mid" "$verdict" "$rc" "$fails" "$panics" "$passes" >> "$RES"
done < "$MAN"
