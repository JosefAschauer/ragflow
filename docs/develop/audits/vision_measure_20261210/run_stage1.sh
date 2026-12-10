#!/usr/bin/env bash
# Run stage1cmp.py (design_stage1.md r2, S1/S2) in a throwaway lab-app-image container with run_harness.sh's flags
# unchanged: the api's mounts read-only, the qdrant-go network, the x-app hardening, a 6 GB memory cap, python3 -B.
# No API token is mounted (stage1cmp calls neither /retrieval nor the encoder). The model-egress network is not
# joined for the same reason.
# Host side, outside the worker: every call appends {argv, start, end, exit} to res/s1cmp_exit.jsonl, so an OOM kill
# (137) or the timeout (124) is recorded even when the worker wrote no end marker.
# Usage: HARNESS_TIMEOUT=<s> run_stage1.sh <stage1cmp subcommand> [args…]   (HARNESS_TIMEOUT is required)
set -euo pipefail
AUDIT=$(cd "$(dirname "$0")" && pwd)
: "${HARNESS_TIMEOUT:?set HARNESS_TIMEOUT explicitly (design_stage1.md S1)}"
mkdir -p "$AUDIT/res"
START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
set +e
NAME="vision-stage1-$$"
# --init: python is not PID 1, so TERM from timeout ends it; -k: the client is killed 30 s later, and the
# container with it below (S1 review F2).
timeout -k 30 "$HARNESS_TIMEOUT" docker run --rm --init --name "$NAME" \
  --volumes-from ragflow-go-app-api-1:ro \
  --network ragflow-go-lab_qdrant-go-private \
  --user 0:1000 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --tmpfs /tmp:rw,size=1g,mode=1777 --memory 6g --memory-swap 6g --cpus 4 --pids-limit 256 \
  -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --mount "type=bind,src=$AUDIT,dst=/audit,readonly" \
  --mount "type=bind,src=$AUDIT/res,dst=/audit/res" \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /audit/stage1cmp.py "$@"
RC=$?
if [ "$RC" -eq 124 ] || [ "$RC" -eq 137 ]; then docker kill "$NAME" >/dev/null 2>&1 || true; fi
set -e
END=$(date -u +%Y-%m-%dT%H:%M:%SZ)
printf '{"argv": "%s", "timeout_s": "%s", "start": "%s", "end": "%s", "exit": %d}\n' \
  "$*" "$HARNESS_TIMEOUT" "$START" "$END" "$RC" >> "$AUDIT/res/s1cmp_exit.jsonl"
exit "$RC"
