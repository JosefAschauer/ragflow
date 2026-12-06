#!/usr/bin/env bash
# run_suite.sh <repo dir> <out dir> [modules...]  (one module per process, README "Lab-runtime test suite")
set -u
R=$1; out=$2; shift 2; mkdir -p "$out"
mods=("$@"); [ ${#mods[@]} -gt 0 ] || mods=($(cd "$R/vision_sidecar" && ls test_*.py | sed 's/\.py$//'))
for m in "${mods[@]}"; do
  timeout 1800 docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
    -v "$R/vision_sidecar:/sidecar:ro" \
    -v /home/jo/rf/config_go/symbol_maps:/config/symbol_maps:ro \
    -v "$R/internal/forkquery/labdata:/internal/forkquery/labdata:ro" \
    -v "$R/internal/forkquery/testdata:/internal/forkquery/testdata:ro" \
    -v "$R/internal/ingestion/forkindex/testdata:/internal/ingestion/forkindex/testdata:ro" \
    -v "$R/internal/pyvalue/testdata:/internal/pyvalue/testdata:ro" \
    -v "$R/internal/forkeval/abstain/testdata:/internal/forkeval/abstain/testdata:ro" \
    -v "$R/internal/deepdoc/parser/pdf/layout:/internal/deepdoc/parser/pdf/layout:ro" \
    --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -e PYTHONDONTWRITEBYTECODE=1 \
    --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B -m unittest -v "$m" > "$out/$m.log" 2>&1
  echo "$m exit $? $(grep -E '^(Ran|OK|FAILED)' "$out/$m.log" | tr '\n' ' ')" >> "$out/summary.txt"
done
echo DONE >> "$out/summary.txt"
