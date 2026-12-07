#!/bin/bash
# gen.sh <sidecar dir> <out file>: run the fork-settings golden generator in the lab image, offline.
src=$1; out=$2
timeout 600 docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
  -v "$src:/sidecar:ro" --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar \
  -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONHASHSEED=0 \
  --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B harness/gen_fork_settings_golden.py > "$out" 2> "$out.err"
echo "rc=$?"
