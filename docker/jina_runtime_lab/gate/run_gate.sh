#!/usr/bin/env bash
# Run the U0b equivalence gate: native instance (ragflow-go-jina-native) against production's jina-hf-runtime
# through the lab egress (model-egress:18080 on ragflow-go-lab_model-egress, docker/compose.go-egress.yml).
# The gate container joins both networks; production is only read (its /embed, /pooling, /score, /health).
# Needs the operator's GPU slot: the reference requests run on production's GPU, the candidate on the instance.
# Usage: docker/jina_runtime_lab/gate/run_gate.sh <out dir> [extra u0b_gate.py args, e.g. --allow-batch-mismatch]
set -euo pipefail
gate_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
out="${1:?usage: run_gate.sh <out dir> [gate args]}"
shift
mkdir -p "$out"
out="$(cd "$out" && pwd)"
name="ragflow-go-jina-native-gate"
docker rm -f "$name" >/dev/null 2>&1 || true
docker create --name "$name" --network ragflow-go-jina-native-net --memory 4g \
  -u "$(id -u):$(id -g)" -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$gate_dir":/gate:ro -v "$out":/out \
  --entrypoint python ragflow-go-jina-native:local -B /gate/u0b_gate.py \
  --native http://ragflow-go-jina-native:8080 --reference http://model-egress:18080 \
  --fixtures /gate --out /out "$@" >/dev/null
docker network connect ragflow-go-lab_model-egress "$name"
status=0
timeout 3600 docker start -a "$name" || status=$?
docker rm -f "$name" >/dev/null
exit "$status"
