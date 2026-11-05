#!/bin/bash
# usage: pins_run_es.sh (pins_run.sh plus an inert es.hosts, a diagnostic for the KeyError hosts class)
# was: pins_run.sh <vendor-dir> <out-dir> <vendored test file ...>
# The vendored fork pins, one pytest process per file, in the lab image (--network none) on a scratch copy of the
# vendor (its unit-test conftest writes under the repository root) with the inert service configuration of
# test_vendored_inv171.py. A mutant run passes a mutated vendor copy as <vendor-dir>.
V=$1; OUT=$2; shift 2
R=/home/jo/rf/ragflow_go/.runtime/vision
mkdir -p "$OUT"
: > "$OUT/summary.tsv"
for f in "$@"; do
  log=$OUT/$(basename "$f" .py).log
  timeout 1200 docker run --rm --network none --user 0:1000 --read-only \
    -v $R/python:/lab-python:ro -v $R/assets:/lab-assets:ro -v $R/site-packages:/lab-python/lib/python3.13/site-packages:ro \
    -v $R/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro -v $V/rag/prompts:/lab-assets/rag/prompts:ro \
    -v $R/hf-cache:/lab-hf:ro -v $R/rag-res:/lab-assets/rag/res:ro -v $V/conf:/lab-assets/conf:ro -v $V:/vendor:ro \
    --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp:exec -w /tmp -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 \
    --entrypoint /bin/bash ragflow-go-lab-app:local -c '
      set -e; cp -r /vendor /tmp/v
      printf "mysql:\n  name: isolated\n  host: 127.0.0.1\n  port: 1\n  user: denied\n  password: \"\"\nredis: {}\nes:\n  hosts: http://127.0.0.1:1\n" > /tmp/conf.yaml
      cd /tmp/v && RAGFLOW_CONFIG=/tmp/conf.yaml RAG_PROJECT_BASE=/lab-assets \
        NLTK_DATA=/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data \
        /lab-python/bin/python -B -m pytest -p no:cacheprovider --color=no -q "$1"' _ "$f" > "$log" 2>&1
  printf '%s\t%s\t%s\n' "$f" "$?" "$(grep -E '(passed|failed|error)' "$log" | tail -1)" >> "$OUT/summary.tsv"
done
cat "$OUT/summary.tsv"
