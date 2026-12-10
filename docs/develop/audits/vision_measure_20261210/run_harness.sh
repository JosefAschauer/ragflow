#!/usr/bin/env bash
# Run harness.py in a throwaway lab-app-image container (design r2 M1): the api's mounts read-only
# (--volumes-from …:ro, which also makes the api's rw eval-store bind read-only here), the api's networks to
# qdrant-go and the encoder egress (compose.go-app.yml:46-51, 80-82), the x-app hardening, python3 -B.
# The audit directory is read-only except res/. The owner's API token is copied to a private 0640 file (the
# container's uid 0 has no capabilities, so it reads by group 1000), mounted read-only, never printed, and
# removed on exit.
# Usage: run_harness.sh <harness subcommand> [args…]   (bounded by HARNESS_TIMEOUT, default 7200 s)
set -euo pipefail
AUDIT=$(cd "$(dirname "$0")" && pwd)
TOKEN=/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token
mkdir -p "$AUDIT/res"
PRIV=$(mktemp -d)
chmod 700 "$PRIV"
trap 'rm -rf "$PRIV"' EXIT
install -m 0640 -g 1000 "$TOKEN" "$PRIV/token"
timeout "${HARNESS_TIMEOUT:-7200}" docker run --rm --name "vision-measure-$$" \
  --volumes-from ragflow-go-app-api-1:ro \
  --network ragflow-go-lab_qdrant-go-private --network ragflow-go-lab_model-egress \
  --user 0:1000 --read-only --cap-drop ALL --security-opt no-new-privileges:true \
  --tmpfs /tmp:rw,size=1g,mode=1777 --memory 6g --memory-swap 6g --cpus 4 --pids-limit 256 \
  -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp \
  --mount "type=bind,src=$AUDIT,dst=/audit,readonly" \
  --mount "type=bind,src=$AUDIT/res,dst=/audit/res" \
  --mount "type=bind,src=$PRIV/token,dst=/run/harness/token,readonly" \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /audit/harness.py "$@"
