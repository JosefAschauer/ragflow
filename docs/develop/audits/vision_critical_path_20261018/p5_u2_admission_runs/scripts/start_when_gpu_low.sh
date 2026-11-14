#!/usr/bin/env bash
# start_when_gpu_low.sh LIMIT_MIB HOLD_S MAX_S -- starts driver.sh (environment passed through, e.g. QUEUE_ONLY,
# ATTEMPT) once the GPU's used memory has stayed at or below LIMIT_MIB for HOLD_S seconds in a row; polls every 30 s
# and gives up after MAX_S. Reason: r2 c804462f (2026-11-14) was stopped by the watchdog's GPU line (23,500 MiB)
# because non-lab GPU holders had grown the baseline to 22.7 GB; r1 started at 15.8 GB and peaked at 23.8 GB.
set -u
S=$(dirname "$(readlink -f "$0")"); EV=$(dirname "$S")
LIMIT=$1; HOLD=$2; MAX=$3
QT=$EV/queue_timeline.txt
log() { echo "$(date -u +%FT%TZ) $*" >> $QT; }
log "gpu gate start pid $$: wait for GPU <= $LIMIT MiB for $HOLD s (max $MAX s); then driver with only '${QUEUE_ONLY:-all}' attempt ${ATTEMPT:-1}"
T0=$(date +%s); low_since=""
while :; do
  now=$(date +%s)
  [ $((now - T0)) -gt "$MAX" ] && { log "gpu gate: GPU not low within $MAX s; driver not started"; exit 1; }
  g=$(timeout 10 nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits | head -1 | tr -d ' ')
  if [ -n "$g" ] && [ "$g" -le "$LIMIT" ] 2>/dev/null; then
    [ -z "$low_since" ] && low_since=$now
    if [ $((now - low_since)) -ge "$HOLD" ]; then
      log "gpu gate open: GPU $g MiB, low for $((now - low_since)) s; starting driver"
      exec bash "$S/driver.sh"
    fi
  else
    low_since=""
  fi
  echo "$(date -u +%FT%TZ) gpu ${g:-?} MiB low_since ${low_since:-none}" > "$EV/gpu_gate.txt"
  sleep 30
done
