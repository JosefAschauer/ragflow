#!/usr/bin/env bash
# L14 Q1-e probes (plan q1e_plan_v2_1.md "Topology", v2.2 R1). TCP connect only, no bytes; every docker call under
# timeout. Usage: l14_probes.sh up|down  (profile q1e running, or stopped and its networks removed).
#   up:   api: the real api container when it is on ragflow-go-lab_q1e (docker/compose.go-app.q1e.yml applied, the
#         Q1-e2 oracle window), else a probe container on exactly the api's oracle-window networks
#         (qdrant-go-private + model-egress + q1e); the real ingestor (the index sidecar is its child process, L22:
#         same network namespace); q1e-model, including the api's :9380 and admin's :9381 (admin shares the api's
#         namespace): REACHABLE expected while the api is on q1e (declared in L14), blocked otherwise.
#   down: the real api and the real ingestor (default topology), every q1e target blocked. The former q1e IPs come
#         from the up phase's state file (L14_STATE, default /tmp/q1e_l14_ips.env).
set -u
phase=${1:?up|down}
STATE=${L14_STATE:-/tmp/q1e_l14_ips.env}
T="timeout 60"
probe_py=/sidecar/harness/egress_probe.py

# Production: every container on rf_ragflow-network except the lab forwarders, at its service ports, plus names.
prod_ips=$($T docker network inspect -f '{{range .Containers}}{{.Name}}={{.IPv4Address}} {{end}}' rf_ragflow-network \
  | tr ' ' '\n' | grep -v -e '^ragflow-go-egress-' -e '^$' | sed 's/.*=//; s#/.*##')
PROD_PORTS="6333 3306 6379 9000 9380 8080 8000"
PUBLISHED="6333 3306 6379 9000 8081 8002 9380"
GATEWAYS="172.17.0.1 172.18.0.1 172.20.0.1 172.22.0.1 172.23.0.1 172.24.0.1"
prod=()
for ip in $prod_ips; do for p in $PROD_PORTS; do prod+=(--block "$ip:$p"); done; done
for gw in $GATEWAYS; do for p in $PUBLISHED; do prod+=(--block "$gw:$p"); done; done
prod+=(--block jina-hf-runtime:8080 --block jina-reranker-m0:8000 --block ragflow_test:9380 --block rf-mysql-1:3306
       --block rf-redis-1:6379 --block qdrant:6333 --block rf-minio-1:9000 --block 1.1.1.1:443 --block 8.8.8.8:53
       --block 1.1.1.1:80)

ip_of() { $T docker inspect -f "{{(index .NetworkSettings.Networks \"$2\").IPAddress}}" "$1" 2>/dev/null; }

if [ "$phase" = up ]; then
  M1=$(ip_of ragflow-go-egress-q1e-model-1 ragflow-go-lab_q1e)
  M2=$(ip_of ragflow-go-egress-q1e-model-1 ragflow-go-lab_q1e-egress)
  FE=$(ip_of ragflow-go-egress-q1e-embed-egress-1 ragflow-go-lab_q1e-egress)
  FR=$(ip_of ragflow-go-egress-q1e-rerank-egress-1 ragflow-go-lab_q1e-egress)
  FEP=$(ip_of ragflow-go-egress-q1e-embed-egress-1 rf_ragflow-network)
  FRP=$(ip_of ragflow-go-egress-q1e-rerank-egress-1 rf_ragflow-network)
  q1e_gw="172.25.0.1 172.26.0.1"
  for gw in $q1e_gw; do for p in $PUBLISHED; do prod+=(--block "$gw:$p"); done; done
  forwarders=(--block q1e-embed-egress:18080 --block q1e-rerank-egress:18080 --block "$FE:18080" --block "$FR:18080"
              --block "$FEP:18080" --block "$FRP:18080")
  API=$(ip_of ragflow-go-app-api-1 ragflow-go-lab_q1e)
  printf 'M1=%s\nM2=%s\nFE=%s\nFR=%s\nFEP=%s\nFRP=%s\n' "$M1" "$M2" "$FE" "$FR" "$FEP" "$FRP" > "$STATE"
  echo "# $(date -u +%FT%TZ) phase=up q1e-model q1e=$M1 q1e-egress=$M2; forwarders embed=$FE/$FEP rerank=$FR/$FRP; api on q1e: ${API:-no}"
  api_targets=(--expect q1e-model:18101 --expect q1e-model:18102 --expect "$M1:18101" --expect "$M1:18102"
               --expect model-egress:18080 --block "$M1:18199" "${forwarders[@]}" "${prod[@]}")
  if [ -n "$API" ]; then
    echo "## api (the real ragflow-go-app-api-1, on ragflow-go-lab_q1e at $API)"
    $T docker exec ragflow-go-app-api-1 /lab-python/bin/python -B $probe_py "${api_targets[@]}"; echo "exit=$?"
    api_reach=(--expect "$API:9380" --expect "$API:9381")
  else
  echo "## api (probe container on ragflow-go-lab_qdrant-go-private + ragflow-go-lab_model-egress + ragflow-go-lab_q1e)"
  api_reach=(--block 172.20.0.8:9380 --block 172.20.0.8:9381 --block ragflow-api:9380 --block api:9380 --block api:9381)
  name=q1e-l14-api-probe-$$
  $T docker create --name "$name" --network ragflow-go-lab_qdrant-go-private --user 0:1000 --cap-drop ALL \
    --security-opt no-new-privileges --read-only \
    -v /home/jo/rf/ragflow_go/.runtime/vision/python:/lab-python:ro \
    -v /home/jo/rf/ragflow_go/vision_sidecar/harness/egress_probe.py:$probe_py:ro \
    --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B $probe_py "${api_targets[@]}" >/dev/null
  $T docker network connect ragflow-go-lab_model-egress "$name"
  $T docker network connect ragflow-go-lab_q1e "$name"
  $T docker start -a "$name"; echo "exit=$?"
  $T docker rm -f "$name" >/dev/null
  fi

  echo "## ingestor (ragflow-go-app-ingestor-1; the index sidecar shares its namespace)"
  $T docker exec ragflow-go-app-ingestor-1 /lab-python/bin/python -B $probe_py --expect model-egress:18080 \
    --block q1e-model:18101 --block q1e-model:18102 --block "$M1:18101" --block "$M1:18102" --block "$M2:18101" \
    --block "$M2:18102" "${forwarders[@]}" "${prod[@]}"; echo "exit=$?"

  echo "## q1e-model (ragflow-go-egress-q1e-model-1)"
  $T docker exec ragflow-go-egress-q1e-model-1 /usr/bin/python3 -B /q1e/egress_probe.py \
    --expect q1e-embed-egress:18080 --expect q1e-rerank-egress:18080 --expect "$FE:18080" --expect "$FR:18080" \
    --block model-egress:18080 --block 172.23.0.3:18080 --block qdrant-go:6333 --block 172.20.0.2:6333 \
    --block mysql-go:3306 --block 172.20.0.5:3306 --block chat-stub:18090 --block 172.24.0.2:18090 \
    "${api_reach[@]}" "${prod[@]}"; echo "exit=$?"
  echo "## forwarder dial log (a dial error would be logged by golabegress)"
  for f in ragflow-go-egress-q1e-embed-egress-1 ragflow-go-egress-q1e-rerank-egress-1; do
    echo "$f:"; $T docker logs "$f" 2>&1 | tail -5
  done
else
  echo "# $(date -u +%FT%TZ) phase=down (profile q1e stopped, networks removed)"
  echo "## networks"; $T docker network ls --format '{{.Name}}' | grep -c q1e | sed 's/^/q1e networks present: /'
  # shellcheck disable=SC1090
  . "$STATE"
  echo "former q1e IPs (from $STATE): q1e-model $M1/$M2, forwarders $FE/$FEP $FR/$FRP"
  stopped=(--block q1e-model:18101 --block q1e-model:18102 --block "$M1:18101" --block "$M1:18102"
           --block "$M2:18101" --block q1e-embed-egress:18080 --block q1e-rerank-egress:18080
           --block "$FE:18080" --block "$FR:18080" --block "$FEP:18080" --block "$FRP:18080")
  for c in ragflow-go-app-api-1 ragflow-go-app-ingestor-1; do
    echo "## $c"
    $T docker exec "$c" /lab-python/bin/python -B $probe_py --expect model-egress:18080 "${stopped[@]}" "${prod[@]}"
    echo "exit=$?"
  done
fi
