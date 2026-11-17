#!/usr/bin/env bash
# The U0b equivalence gate (needs the operator's GPU slot):
#   1. the native instance at HF_RUNTIME_MAX_BATCH_SIZE=1 (production's batch size) against production: the verdict;
#   2. the instance restarted at 8 (padded model batches) against production, --allow-batch-mismatch: a recorded
#      measurement, not a pass condition (production serves at batch size 1; bf16 attention over padded batches
#      rounds differently from singletons);
# then `u0b_gate.py combine` writes <out>/u0b_overall.json with the singleton run's verdict and the measurement.
# Production (jina-hf-runtime) is reached read-only through the lab egress (model-egress:18080 on
# ragflow-go-lab_model-egress, docker/compose.go-egress.yml). Before the runs, production's StartedAt and the host
# cache's refs/main are recorded (read-only docker inspect and a file read): production loads unpinned main.
# The instance is stopped on exit.
# Usage: docker/jina_runtime_lab/gate/run_gate.sh <out dir>
# Exit code: the overall verdict, 0 PASS, 1 JinaDrift, 2 GateInvalid, 3 GateError.
set -euo pipefail
gate_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
compose_file="$gate_dir/../compose.jina-native.yml"
out="${1:?usage: run_gate.sh <out dir>}"
mkdir -p "$out"
out="$(cd "$out" && pwd)"
image="ragflow-go-jina-native:local"
instance="ragflow-go-jina-native"
gate_name="ragflow-go-jina-native-gate"
refs_main_file="/home/jo/rf/.cache/hub/models--jinaai--jina-embeddings-v4/refs/main"
compose=(docker compose -p ragflow-go-jina-native -f "$compose_file")

free -g
nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv

started_at="$(docker inspect jina-hf-runtime --format '{{.State.StartedAt}}')"
refs_main="$(cat "$refs_main_file")"
refs_main_mtime="$(stat -c %y "$refs_main_file")"
printf '{"container": "jina-hf-runtime", "started_at": "%s", "refs_main": "%s", "refs_main_mtime": "%s", "native_revision": "853c867b65b749f3c3c72a06868140d842e04f06"}\n' \
  "$started_at" "$refs_main" "$refs_main_mtime" > "$out/production_facts.json"
cat "$out/production_facts.json"

cleanup() {
  docker rm -f "$gate_name" >/dev/null 2>&1 || true
  "${compose[@]}" down >/dev/null 2>&1 || true
}
trap cleanup EXIT

start_instance() {
  JINA_NATIVE_MAX_BATCH_SIZE="$1" "${compose[@]}" up -d --force-recreate
  local deadline=$((SECONDS + 900))
  until docker logs "$instance" 2>&1 | grep -q "Application startup complete"; do
    if [[ "$(docker inspect "$instance" --format '{{.State.Running}}')" != "true" ]]; then
      docker logs --tail 50 "$instance" >&2
      echo "instance exited during startup" >&2
      return 1
    fi
    if (( SECONDS > deadline )); then
      echo "instance did not start within 900 s" >&2
      return 1
    fi
    sleep 5
  done
}

run_gate() {  # <run dir name> [gate args]
  local run="$1"
  shift
  mkdir -p "$out/$run"
  docker rm -f "$gate_name" >/dev/null 2>&1 || true
  docker create --name "$gate_name" --network ragflow-go-jina-native-net --memory 4g \
    -u "$(id -u):$(id -g)" -e PYTHONDONTWRITEBYTECODE=1 \
    -v "$gate_dir":/gate:ro -v "$out":/out \
    --entrypoint python "$image" -B /gate/u0b_gate.py \
    --native "http://$instance:8080" --reference http://model-egress:18080 \
    --fixtures /gate --out "/out/$run" --production-facts /out/production_facts.json "$@" >/dev/null
  docker network connect ragflow-go-lab_model-egress "$gate_name"
  local status=0
  timeout 3600 docker start -a "$gate_name" || status=$?
  docker rm -f "$gate_name" >/dev/null
  echo "run $run: exit $status"
}

for batch in 1 8; do
  extra=()
  [[ "$batch" == 8 ]] && extra=(--allow-batch-mismatch)
  if start_instance "$batch"; then
    run_gate "batch$batch" "${extra[@]}"
  else
    mkdir -p "$out/batch$batch"
    printf '{"verdict": "GateError", "error": "native instance did not start (batch %s)"}\n' "$batch" \
      > "$out/batch$batch/u0b_gate_report.json"
  fi
done

docker run --rm --network none -u "$(id -u):$(id -g)" -v "$gate_dir":/gate:ro -v "$out":/out \
  --entrypoint python "$image" -B /gate/u0b_gate.py combine /out/batch1 /out/batch8 /out/u0b_overall.json
