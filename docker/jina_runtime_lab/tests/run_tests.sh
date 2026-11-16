#!/usr/bin/env bash
# Unit pins for the lab jina runtime, inside the built image: CPU, network none, HF cache read-only.
# Usage: tests/run_tests.sh [image] [extra docker args...]   (default image ragflow-go-jina-native:local)
# Mutation runs pass e.g. `-v /path/mutated.py:/app/jina_v4_native.py:ro` as extra args (the lab dir is /lab).
set -euo pipefail
lab="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
image="${1:-ragflow-go-jina-native:local}"
shift || true
exec timeout 1200 docker run --rm --network none --memory 6g --cpus 8 \
  -e HF_HUB_OFFLINE=1 -e HF_RUNTIME_DEVICE=cpu -e PYTHONDONTWRITEBYTECODE=1 \
  -v /home/jo/rf/.cache:/root/.cache/huggingface:ro \
  -v "$lab":/lab:ro \
  "$@" \
  --entrypoint python "$image" -B -m unittest discover -s /lab/tests -p 'test_*.py' -v
