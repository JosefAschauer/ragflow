#!/usr/bin/env bash
# pyrun.sh [-s <sidecar dir>] <module or module.Class.test>...
# Sidecar unittest modules in the lab image against a sidecar tree (default: this repository's vision_sidecar),
# with the lab runtime of the main checkout read-only and no network: the README's lab-runtime suite without
# --volumes-from, so the live /sidecar of the main checkout is never the tree under test.
# LAB_RUNTIME_VISION: the lab runtime (default /home/jo/rf/ragflow_go/.runtime/vision).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
SIDECAR=$(cd "$HERE/../../../../../vision_sidecar" && pwd)
if [ "${1:-}" = -s ]; then SIDECAR=$(readlink -f "$2"); shift 2; fi
RT=${LAB_RUNTIME_VISION:-/home/jo/rf/ragflow_go/.runtime/vision}
exec docker run --rm --network none --user 0:1000 \
  -v "$RT/hf-cache:/lab-hf:ro" \
  -v "$SIDECAR:/sidecar:ro" \
  -v "$SIDECAR/vendor/conf:/lab-assets/conf:ro" \
  -v "$SIDECAR/vendor/rag/prompts:/lab-assets/rag/prompts:ro" \
  -v "$RT/python:/lab-python:ro" \
  -v "$RT/assets:/lab-assets:ro" \
  -v "$RT/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro" \
  -v "$RT/site-packages:/lab-python/lib/python3.13/site-packages:ro" \
  -v "$RT/rag-res:/lab-assets/rag/res:ro" \
  -v "$SIDECAR/../internal/ingestion/forkindex/testdata:/internal/ingestion/forkindex/testdata:ro" \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -e PYTHONDONTWRITEBYTECODE=1 \
  --memory 6g --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B -m unittest "$@"
