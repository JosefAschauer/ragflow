#!/usr/bin/env bash
# r34 design §6 dry runs: lab image, network ragflow-go-lab_qdrant-go-private (qdrant-go, minio-go; the conf points
# mysql at 127.0.0.1:1), /sidecar = the MAIN checkout's vision_sidecar read-only, lab service_conf outside vendor via
# RAGFLOW_CONFIG, python3 -B, PYTHONDONTWRITEBYTECODE=1, every write under /out. APPLY runner: apply.py admits only the two reviewed applies (inv-200 indexes, RC-28 backfill).
# Usage: run.sh <script-name> [args...]
set -euo pipefail
D=/tmp/claude-1000/-home-jo-rf-ragflow-go/bfdc8f57-7092-4f0b-9631-ca6d66d082f9/scratchpad/datastep
R=/home/jo/rf/ragflow_go/.runtime/vision
W=/home/jo/rf/ragflow_go/vision_sidecar
exec timeout 3600 docker run --rm --pull never --network ragflow-go-lab_qdrant-go-private --user 0:1000 --read-only \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp \
  -v $R/python:/lab-python:ro -v $R/site-packages:/lab-python/lib/python3.13/site-packages:ro \
  -v $R/assets:/lab-assets:ro -v $R/rag-res:/lab-assets/rag/res:ro -v $R/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro \
  -v $W:/sidecar:ro -v $W/vendor/conf:/lab-assets/conf:ro \
  -v $D/service_conf.yaml:/conf/service_conf.yaml:ro -v $D/apply.py:/apply.py:ro -v $D/out:/out \
  -w /tmp -e HOME=/tmp -e RAGFLOW_CONFIG=/conf/service_conf.yaml -e RAG_PROJECT_BASE=/lab-assets \
  -e DOC_ENGINE=qdrant -e STORAGE_IMPL=MINIO -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /apply.py "$@"
