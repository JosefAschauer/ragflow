#!/usr/bin/env bash
# Gate 8 backfill run (design §6): lab image, network ragflow-go-lab_qdrant-go-private only (qdrant-go, minio-go; it
# also carries mysql-go, which the conf points away from: mysql 127.0.0.1:1), /sidecar = the WORKTREE's
# vision_sidecar read-only, lab service_conf outside vendor via RAGFLOW_CONFIG, python3 -B, PYTHONDONTWRITEBYTECODE=1,
# every write under /out (the scratchpad). Usage: backfill.sh <collection> [--apply --log /out/x.jsonl]
set -euo pipefail
G=/tmp/claude-1000/-home-jo-rf-ragflow-go/bfdc8f57-7092-4f0b-9631-ca6d66d082f9/scratchpad/gate8
R=/home/jo/rf/ragflow_go/.runtime/vision
W=/home/jo/rf/ragflow_go-revendor-r34/vision_sidecar
C=$1; shift
mkdir -p "$G/bf/out"
exec timeout 1800 docker run --rm --pull never --network ragflow-go-lab_qdrant-go-private --user 0:1000 --read-only \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp \
  -v $R/python:/lab-python:ro -v $R/site-packages:/lab-python/lib/python3.13/site-packages:ro \
  -v $R/assets:/lab-assets:ro -v $R/rag-res:/lab-assets/rag/res:ro -v $R/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro \
  -v $W:/sidecar:ro -v $W/vendor/conf:/lab-assets/conf:ro \
  -v $G/bf/service_conf.yaml:/conf/service_conf.yaml:ro -v $G/bf/run_backfill.py:/run_backfill.py:ro -v $G/bf/out:/out \
  -w /tmp -e HOME=/tmp -e RAGFLOW_CONFIG=/conf/service_conf.yaml -e RAG_PROJECT_BASE=/lab-assets \
  -e DOC_ENGINE=qdrant -e STORAGE_IMPL=MINIO -e PYTHONDONTWRITEBYTECODE=1 -e GATE8_COLLECTION="$C" \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /run_backfill.py --collection "$C" "$@"
