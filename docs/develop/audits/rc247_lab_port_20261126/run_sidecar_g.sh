#!/usr/bin/env bash
# Run sidecar lab-runtime modules against a worktree (rc144 run_sidecar_wt.sh plus the internal/forkquery/testdata mount, which test_canonical_query reads for the RC-247 stages-3 golden).
# Usage: run_sidecar_wt.sh <worktree> <outdir> [module ...]
set -u
WT=$1; OUT=$2; shift 2
MAIN=/home/jo/rf/ragflow_go
RT=$MAIN/.runtime/vision
mkdir -p "$OUT"
mods=("$@")
if [ ${#mods[@]} -eq 0 ]; then
  mapfile -t mods < <(cd "$WT/vision_sidecar" && ls test_*.py | sed 's/\.py$//')
fi
for m in "${mods[@]}"; do
  timeout 1800 docker run --rm --network none --user 0:1000 \
    -v "$RT/assets:/lab-assets:ro" \
    -v "$RT/python:/lab-python:ro" \
    -v "$RT/site-packages:/lab-python/lib/python3.13/site-packages:ro" \
    -v "$RT/rag-res:/lab-assets/rag/res:ro" \
    -v "$RT/hf-cache:/lab-hf:ro" \
    -v "$RT/nltk-data:/lab-assets/ragflow_deps/nltk_data:ro" \
    -v "$WT/vision_sidecar:/sidecar:ro" \
    -v "$WT/vision_sidecar/vendor/rag/prompts:/lab-assets/rag/prompts:ro" \
    -v "$WT/vision_sidecar/vendor/conf:/lab-assets/conf:ro" \
    -v "$MAIN/conf:/ragflow-go/conf:ro" \
    -v /home/jo/rf/config_go/symbol_maps:/config/symbol_maps:ro \
    -v "$WT/internal/forkquery/labdata:/internal/forkquery/labdata:ro" \
    -v "$WT/internal/forkquery/testdata:/internal/forkquery/testdata:ro" \
    -v "$WT/internal/ingestion/forkindex/testdata:/internal/ingestion/forkindex/testdata:ro" \
    -v "$WT/internal/pyvalue/testdata:/internal/pyvalue/testdata:ro" \
    -v "$WT/internal/forkeval/abstain/testdata:/internal/forkeval/abstain/testdata:ro" \
    --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -e PYTHONDONTWRITEBYTECODE=1 \
    --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B -m unittest -v "$m" > "$OUT/$m.txt" 2>&1
  echo "$m rc=$? $(grep -E '^(Ran |OK|FAILED)' "$OUT/$m.txt" | tr '\n' ' ')"
done
