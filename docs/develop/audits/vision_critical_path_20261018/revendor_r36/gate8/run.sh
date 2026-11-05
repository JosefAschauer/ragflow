#!/usr/bin/env bash
# r36 gate 8 (pre-deploy): the 13 TCM stub turns on one side (wt | main), r35's procedure: one `run --rm` of the
# retargeted override, a watchdog that stops the run below 3 GiB available (production ragflow_test is large) and
# records the minimum, then a copy of the outputs. Usage: run.sh <wt|main> <scratch gate8 dir>
set -euo pipefail
T=$1; S=$2
G=$(cd "$(dirname "$0")" && pwd)
P=ragflow-go-r36-g8tcm-$T
rm -f "$S/tcm_${T}_out/"*
(
  min=999999
  for _ in $(seq 1 1440); do  # bounded: 1440 x 2.5 s = 1 h (the run's own timeout)
    a=$(awk '/MemAvailable/ {print int($2/1024)}' /proc/meminfo)
    [ "$a" -lt "$min" ] && min=$a
    echo "min avail ${min}MiB" > "$S/watchdog_$T.txt"
    if [ "$a" -lt 3072 ]; then
      echo "STOPPED at ${a}MiB" >> "$S/watchdog_$T.txt"
      docker ps -q --filter "label=com.docker.compose.project=$P" | xargs -r docker stop -t 10
      break
    fi
    [ -f "$S/done_$T" ] && break
    sleep 2.5
  done
) &
W=$!
rm -f "$S/done_$T"
set +e
timeout 3600 docker compose -f "$G/compose.r36_g8tcm_$T.yml" run --rm step0 > "$S/run_$T.console" 2>&1
rc=$?
set -e
touch "$S/done_$T"; wait "$W" || true
echo "rc $rc" >> "$S/run_$T.console"
mkdir -p "$S/full_$T" && cp "$S/tcm_${T}_out/"* "$S/full_$T/"
echo "$T rc=$rc $(cat "$S/watchdog_$T.txt" | tr '\n' ' ')"
