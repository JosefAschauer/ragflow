#!/bin/bash
# usage: record_run.sh <worktree> > rc247_stages3_requests.json   (r36 record_run.sh's mounts plus
# internal/forkquery/testdata; runs record_rc247.py)
W=$1
SC=$W/vision_sidecar
R=/home/jo/rf/ragflow_go/.runtime/vision
HERE=$(cd "$(dirname "$0")" && pwd)
exec timeout 3000 docker run --rm --network none --user 0:1000 --read-only \
  -v $R/python:/lab-python:ro -v $R/assets:/lab-assets:ro -v $R/site-packages:/lab-python/lib/python3.13/site-packages:ro \
  -v $R/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro -v $SC/vendor/rag/prompts:/lab-assets/rag/prompts:ro \
  -v $R/hf-cache:/lab-hf:ro -v $R/rag-res:/lab-assets/rag/res:ro -v $SC/vendor/conf:/lab-assets/conf:ro \
  -v /home/jo/rf/config_go/service_conf.go-lab.yaml:/ragflow-go/lab-conf/service_conf.yaml:ro \
  -v $W/conf:/ragflow-go/conf:ro -v $W/internal/rag/res/ner.json:/ragflow-go/internal/rag/res/ner.json:ro \
  -v $W/internal/rag/res/synonym.json:/ragflow-go/internal/rag/res/synonym.json:ro \
  -v $W/internal/forkquery/testdata:/internal/forkquery/testdata:ro \
  -v $SC:/sidecar:ro -v /home/jo/rf/config_go/symbol_maps:/config/symbol_maps:ro -v $HERE:/recorder:ro \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /recorder/record_rc247.py
