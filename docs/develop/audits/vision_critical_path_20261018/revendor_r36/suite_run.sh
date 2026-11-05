#!/bin/bash
# usage: suite_run.sh <worktree> <unittest args...>   (r34 core/suite_run.sh with the worktree as a parameter;
# the worktree's vision_sidecar and repo files mounted read-only, lab image, --network none)
W=$1; shift
SC=$W/vision_sidecar
R=/home/jo/rf/ragflow_go/.runtime/vision
exec timeout 3000 docker run --rm --network none --user 0:1000 --read-only \
  -v $R/python:/lab-python:ro -v $R/assets:/lab-assets:ro -v $R/site-packages:/lab-python/lib/python3.13/site-packages:ro \
  -v $R/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro -v $SC/vendor/rag/prompts:/lab-assets/rag/prompts:ro \
  -v $R/hf-cache:/lab-hf:ro -v $R/rag-res:/lab-assets/rag/res:ro -v $SC/vendor/conf:/lab-assets/conf:ro \
  -v /home/jo/rf/config_go/service_conf.go-lab.yaml:/ragflow-go/lab-conf/service_conf.yaml:ro \
  -v $W/conf:/ragflow-go/conf:ro -v $W/internal/rag/res/ner.json:/ragflow-go/internal/rag/res/ner.json:ro \
  -v $W/internal/rag/res/synonym.json:/ragflow-go/internal/rag/res/synonym.json:ro \
  -v $SC:/sidecar:ro -v /home/jo/rf/config_go/symbol_maps:/config/symbol_maps:ro \
  -v $W/internal/forkquery/labdata:/internal/forkquery/labdata:ro \
  --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B -m unittest "$@"
