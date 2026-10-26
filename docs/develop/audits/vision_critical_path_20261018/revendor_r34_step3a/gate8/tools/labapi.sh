#!/usr/bin/env bash
# Usage: labapi.sh '<request json>'   (token from the tcm-copy file on stdin of the helper; never in argv)
set -euo pipefail
G=/tmp/claude-1000/-home-jo-rf-ragflow-go/bfdc8f57-7092-4f0b-9631-ca6d66d082f9/scratchpad/gate8
T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token)
case "$T" in "Bearer "*) ;; *) T="Bearer $T";; esac
printf '%s\n%s\n' "$T" "$1" | timeout 400 docker run --rm -i --pull never --network container:ragflow-go-app-api-1 \
  --user 1000:1000 --read-only --cap-drop ALL --security-opt no-new-privileges \
  -v "$G/labapi_client.py:/c.py:ro" -v "$G/src:/in:ro" \
  --entrypoint /usr/bin/python3 ragflow-go-lab-app:local -B -I /c.py
