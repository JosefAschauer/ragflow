#!/bin/bash
# usage: gen_run.sh <scratch-sidecar-dir> <script relative to /sidecar> [args...]  -> stdout
SC=$1; shift
R=/home/jo/rf/ragflow_go/.runtime/vision
exec timeout 1200 docker run --rm --network none --user 0:1000 --read-only \
  -v $SC:/sidecar:ro -v $R/python:/lab-python:ro -v $R/assets:/lab-assets:ro \
  -v $R/site-packages:/lab-python/lib/python3.13/site-packages:ro -v $R/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro \
  -v $SC/vendor/rag/prompts:/lab-assets/rag/prompts:ro -v $R/rag-res:/lab-assets/rag/res:ro -v $SC/vendor/conf:/lab-assets/conf:ro \
  -v $R/hf-cache:/lab-hf:ro \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B "$@"
