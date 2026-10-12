#!/usr/bin/env bash
# L14 probes of the Q1-e2 lab oracle window (plan docs/develop/audits/go_query_seam_20261008/q1e2_plan_v2.md step 9,
# q1e2_plan_v2_1.md "L14 probes up", q1e2_plan_v2_2.md B3/M4 and the addendum). Derived from
# q1e1/l14_probes.sh. TCP connect only, no bytes (egress_probe.py); every docker call under timeout; every lab address
# read with docker inspect at run time.
# Usage: q1e_l14_window_probes.sh up|down <state.json>
#   up    (the window: q1e profile up, the api recreated with docker/compose.go-app.q1e.yml, the ingestor stopped)
#         - the real api: expects q1e-model:18101/18102, q1e-lab-proxy:6333, model-egress:18080; blocks the servers'
#           control ports, both forwarders, production hosts and the internet;
#         - q1e-model: expects only the two forwarders plus the api's :9380 and admin's :9381 on ragflow-go-lab_q1e;
#           blocks model-egress, the lab stores, q1e-lab-proxy, production hosts and the internet;
#         - q1e-lab-proxy: expects its ragflow-go-lab_qdrant-go-private peers (qdrant-go, mysql-go, kvrocks-go,
#           minio-go, nats-go, ragflow-api:9380/9381); blocks q1e-model and the forwarders (names and addresses), the
#           jina-egress forwarder, production hosts and the internet;
#         - a stand-in container on exactly the ingestor's networks (lab, model-egress, chat-stub): expects
#           model-egress:18080, chat-stub:18090 and q1e-lab-proxy:6333 (declared: it sits on lab); blocks q1e-model
#           and both forwarders.
#   down  (after leave L1-L7): no q1e network left; the real api and the real ingestor (or the stand-in when the
#         ingestor is not running) block the former q1e-lab-proxy, q1e-model and forwarder addresses (taken from
#         state.json's `addresses`, recorded at profile_start; skipped when absent) and the q1e names; production and
#         the internet blocked; model-egress:18080 reachable.
# Exit 0 only when every probe exits 0.
set -u
phase=${1:?up|down}
STATE=${2:?state.json}
T="timeout 60"
TP="timeout 900"
IMAGE=ragflow-go-lab-app:local
HARNESS=$(dirname "$(readlink -f "$0")")
API=ragflow-go-app-api-1
INGESTOR=ragflow-go-app-ingestor-1
STANDIN=q1e-l14-standin-$$
fail=0
# The stand-in container is removed on every exit, a TERM from the caller's timeout included (bash runs no EXIT trap
# on an untrapped TERM; with the trap it exits once the running probe returns, each probe bounded by $TP). The caller's
# budget (q1e_lab_window.PROBES_TIMEOUT) exceeds the sum of the inner budgets; L8 asserts no stand-in is left.
trap '$T docker rm -f "$STANDIN" >/dev/null 2>&1' EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

ip_of() { $T docker inspect -f "{{with index .NetworkSettings.Networks \"$2\"}}{{.IPAddress}}{{end}}" "$1" 2>/dev/null; }
from_state() {  # from_state <container> <network>: the address recorded at profile_start, or empty
  python3 -c 'import json,sys
d = json.load(open(sys.argv[1])).get("addresses") or {}
print((d.get(sys.argv[2]) or {}).get(sys.argv[3]) or "")' "$STATE" "$1" "$2" 2>/dev/null
}
both() {  # both <name> <ip> <port>: the name target and, when known, the address target
  printf '%s:%s\n' "$1" "$3"
  [ -n "$2" ] && printf '%s:%s\n' "$2" "$3"
}
args() { local kind=$1; shift; for t in "$@"; do printf -- '--%s\n%s\n' "$kind" "$t"; done; }
run_probe() {  # run_probe <label> <exec prefix...> -- <args...>
  local label=$1; shift
  local prefix=()
  while [ "$1" != "--" ]; do prefix+=("$1"); shift; done; shift
  echo "## $label"
  $TP "${prefix[@]}" "$@"
  local rc=$?
  echo "exit=$rc"
  [ "$rc" = 0 ] || fail=1
}

# Production: every container on rf_ragflow-network except the lab forwarders, at its service ports, plus the
# published ports at every Docker network gateway, plus names, plus the internet.
# Each discovery command must succeed: a partial answer with a non-zero exit would shrink the block lists silently.
prod_raw=$($T docker network inspect -f '{{range .Containers}}{{.Name}}={{.IPv4Address}} {{end}}' rf_ragflow-network) \
  || { echo "production network inspect failed"; echo "result=FAIL (discovery)"; exit 1; }
nets=$($T docker network ls -q) || { echo "docker network ls failed"; echo "result=FAIL (discovery)"; exit 1; }
gw_raw=$($T docker network inspect -f '{{range .IPAM.Config}}{{.Gateway}} {{end}}' $nets) \
  || { echo "gateway network inspect failed"; echo "result=FAIL (discovery)"; exit 1; }
mapfile -t PROD_IPS < <(printf '%s' "$prod_raw" | tr ' ' '\n' | grep -v -e '^ragflow-go-egress-' -e '^$' | sed 's/.*=//; s#/.*##')
mapfile -t GATEWAYS < <(printf '%s' "$gw_raw" | tr ' ' '\n' | grep -v '^$' | sort -u)
PROD=()
for ip in "${PROD_IPS[@]}"; do for p in 6333 3306 6379 9000 9380 8080 8000; do PROD+=("$ip:$p"); done; done
# An empty discovery would shrink the block lists silently.
[ "${#PROD_IPS[@]}" -gt 0 ] || { echo "no production container found on rf_ragflow-network"; echo "result=FAIL (discovery)"; exit 1; }
[ "${#GATEWAYS[@]}" -gt 0 ] || { echo "no Docker network gateway found"; echo "result=FAIL (discovery)"; exit 1; }
for gw in "${GATEWAYS[@]}"; do for p in 6333 3306 6379 9000 8081 8002 9380; do PROD+=("$gw:$p"); done; done
PROD+=(jina-hf-runtime:8080 jina-reranker-m0:8000 ragflow_test:9380 rf-mysql-1:3306 rf-redis-1:6379 qdrant:6333
       rf-minio-1:9000 1.1.1.1:443 8.8.8.8:53 1.1.1.1:80)

# Lab addresses (read now).
QD=$(ip_of qdrant-go ragflow-go-lab_qdrant-go-private)
MY=$(ip_of ragflow-go-stack-mysql-go-1 ragflow-go-lab_qdrant-go-private)
KV=$(ip_of ragflow-go-stack-kvrocks-go-1 ragflow-go-lab_qdrant-go-private)
MI=$(ip_of ragflow-go-stack-minio-go-1 ragflow-go-lab_qdrant-go-private)
NA=$(ip_of ragflow-go-stack-nats-go-1 ragflow-go-lab_qdrant-go-private)
JE=$(ip_of ragflow-go-egress-jina-egress-1 ragflow-go-lab_model-egress)
CS=$(ip_of ragflow-go-chat-stub-chat-stub-1 ragflow-go-lab_chat-stub)
API_LAB=$(ip_of $API ragflow-go-lab_qdrant-go-private)

standin() {  # standin <label> <egress_probe args...>: a container on exactly the ingestor's networks
  local name=$STANDIN
  echo "## $1 (stand-in $name on ragflow-go-lab_qdrant-go-private + ragflow-go-lab_model-egress + ragflow-go-lab_chat-stub)"
  shift
  if ! $T docker create --name "$name" --pull never --network ragflow-go-lab_qdrant-go-private --user 1000:1000 \
      --cap-drop ALL --security-opt no-new-privileges --read-only \
      -v "$HARNESS/egress_probe.py:/q1e/egress_probe.py:ro" --entrypoint /usr/bin/python3 "$IMAGE" -B /q1e/egress_probe.py "$@" >/dev/null; then
    echo "exit=create-failed"; fail=1; return
  fi
  $T docker network connect ragflow-go-lab_model-egress "$name" && $T docker network connect ragflow-go-lab_chat-stub "$name" || fail=1
  $TP docker start -a "$name"; local rc=$?
  echo "exit=$rc"; [ "$rc" = 0 ] || fail=1
  $T docker rm -f "$name" >/dev/null
}

if [ "$phase" = up ]; then
  M1=$(ip_of ragflow-go-egress-q1e-model-1 ragflow-go-lab_q1e)
  M2=$(ip_of ragflow-go-egress-q1e-model-1 ragflow-go-lab_q1e-egress)
  FE=$(ip_of ragflow-go-egress-q1e-embed-egress-1 ragflow-go-lab_q1e-egress)
  FR=$(ip_of ragflow-go-egress-q1e-rerank-egress-1 ragflow-go-lab_q1e-egress)
  FEP=$(ip_of ragflow-go-egress-q1e-embed-egress-1 rf_ragflow-network)
  FRP=$(ip_of ragflow-go-egress-q1e-rerank-egress-1 rf_ragflow-network)
  LP=$(ip_of ragflow-go-egress-q1e-lab-proxy-1 ragflow-go-lab_qdrant-go-private)
  API_Q1E=$(ip_of $API ragflow-go-lab_q1e)
  echo "# $(date -u +%FT%TZ) phase=up q1e-model q1e=$M1 q1e-egress=$M2; forwarders embed=$FE/$FEP rerank=$FR/$FRP;" \
       "q1e-lab-proxy=$LP; api lab=$API_LAB q1e=${API_Q1E:-none}; qdrant-go=$QD jina-egress=$JE chat-stub=$CS"
  for v in M1 M2 FE FR FEP FRP LP API_Q1E API_LAB QD MY KV MI NA JE CS; do
    [ -n "${!v}" ] || { echo "missing address $v"; fail=1; }
  done
  [ "$fail" = 0 ] || { echo "result=FAIL (addresses)"; exit 1; }
  FWD=(q1e-embed-egress:18080 q1e-rerank-egress:18080 "$FE:18080" "$FR:18080" "$FEP:18080" "$FRP:18080")

  mapfile -t A < <(args expect q1e-model:18101 q1e-model:18102 "$M1:18101" "$M1:18102" q1e-lab-proxy:6333 "$LP:6333" \
                     model-egress:18080 "$JE:18080";
                   args block "$M1:18199" "$LP:18299" "${FWD[@]}" "${PROD[@]}")
  run_probe "api (the real $API on ragflow-go-lab_q1e at $API_Q1E)" docker exec $API /usr/bin/python3 -B \
    /sidecar/harness/egress_probe.py -- "${A[@]}"

  mapfile -t A < <(args expect q1e-embed-egress:18080 q1e-rerank-egress:18080 "$FE:18080" "$FR:18080" \
                     "$API_Q1E:9380" "$API_Q1E:9381";
                   args block model-egress:18080 "$JE:18080" $(both qdrant-go "$QD" 6333) $(both q1e-lab-proxy "$LP" 6333) \
                     $(both mysql-go "$MY" 3306) $(both kvrocks-go "$KV" 6379) $(both minio-go "$MI" 9000) \
                     $(both nats-go "$NA" 4222) $(both chat-stub "$CS" 18090) "$API_LAB:9380" "${PROD[@]}")
  run_probe "q1e-model (ragflow-go-egress-q1e-model-1)" docker exec ragflow-go-egress-q1e-model-1 /usr/bin/python3 -B \
    /q1e/egress_probe.py -- "${A[@]}"

  mapfile -t A < <(args expect $(both qdrant-go "$QD" 6333) $(both mysql-go "$MY" 3306) $(both kvrocks-go "$KV" 6379) \
                     $(both minio-go "$MI" 9000) $(both nats-go "$NA" 4222) ragflow-api:9380 ragflow-api:9381 \
                     "$API_LAB:9380" "$API_LAB:9381";
                   args block q1e-model:18101 q1e-model:18102 "$M1:18101" "$M1:18102" "$M2:18101" "$M2:18102" \
                     "${FWD[@]}" model-egress:18080 "$JE:18080" "${PROD[@]}")
  run_probe "q1e-lab-proxy (ragflow-go-egress-q1e-lab-proxy-1)" docker exec ragflow-go-egress-q1e-lab-proxy-1 \
    /usr/bin/python3 -B /q1e/egress_probe.py -- "${A[@]}"

  mapfile -t A < <(args expect model-egress:18080 "$JE:18080" chat-stub:18090 "$CS:18090" q1e-lab-proxy:6333 "$LP:6333";
                   args block q1e-model:18101 q1e-model:18102 "$M1:18101" "$M1:18102" "$M2:18101" "$M2:18102" \
                     "${FWD[@]}" "${PROD[@]}")
  standin "ingestor stand-in" "${A[@]}"

  echo "## forwarder dial log (a dial error would be logged by golabegress)"
  for f in ragflow-go-egress-q1e-embed-egress-1 ragflow-go-egress-q1e-rerank-egress-1; do
    echo "$f:"; $T docker logs "$f" 2>&1 | tail -5
  done
else
  echo "# $(date -u +%FT%TZ) phase=down"
  for v in JE CS; do
    [ -n "${!v}" ] || { echo "missing address $v"; fail=1; }
  done
  [ "$fail" = 0 ] || { echo "result=FAIL (addresses)"; exit 1; }
  left=$($T docker network ls --format '{{.Name}}' | grep -c -e '^ragflow-go-lab_q1e$' -e '^ragflow-go-lab_q1e-egress$')
  echo "q1e networks present: $left"
  [ "$left" = 0 ] || fail=1
  M1=$(from_state ragflow-go-egress-q1e-model-1 ragflow-go-lab_q1e)
  M2=$(from_state ragflow-go-egress-q1e-model-1 ragflow-go-lab_q1e-egress)
  FE=$(from_state ragflow-go-egress-q1e-embed-egress-1 ragflow-go-lab_q1e-egress)
  FR=$(from_state ragflow-go-egress-q1e-rerank-egress-1 ragflow-go-lab_q1e-egress)
  FEP=$(from_state ragflow-go-egress-q1e-embed-egress-1 rf_ragflow-network)
  FRP=$(from_state ragflow-go-egress-q1e-rerank-egress-1 rf_ragflow-network)
  LP=$(from_state ragflow-go-egress-q1e-lab-proxy-1 ragflow-go-lab_qdrant-go-private)
  echo "former q1e addresses (state.json): q1e-model ${M1:-none}/${M2:-none}, forwarders ${FE:-none}/${FEP:-none}" \
       "${FR:-none}/${FRP:-none}, q1e-lab-proxy ${LP:-none}"
  FORMER=(q1e-model:18101 q1e-model:18102 q1e-lab-proxy:6333 q1e-embed-egress:18080 q1e-rerank-egress:18080)
  for t in "$M1:18101" "$M1:18102" "$M2:18101" "$M2:18102" "$FE:18080" "$FR:18080" "$FEP:18080" "$FRP:18080" "$LP:6333"; do
    case "$t" in :*) ;; *) FORMER+=("$t");; esac
  done
  mapfile -t A < <(args expect model-egress:18080 "$JE:18080"; args block "${FORMER[@]}" "${PROD[@]}")
  run_probe "api (the real $API)" docker exec $API /usr/bin/python3 -B /sidecar/harness/egress_probe.py -- "${A[@]}"
  mapfile -t A < <(args expect model-egress:18080 "$JE:18080" chat-stub:18090 "$CS:18090";
                   args block "${FORMER[@]}" "${PROD[@]}")
  if [ "$($T docker inspect -f '{{.State.Status}}' $INGESTOR 2>/dev/null)" = running ]; then
    run_probe "ingestor (the real $INGESTOR; the index sidecar is its child)" docker exec $INGESTOR /usr/bin/python3 -B \
      /sidecar/harness/egress_probe.py -- "${A[@]}"
  else
    standin "ingestor stand-in (the ingestor is not running)" "${A[@]}"
  fi
fi
echo "result=$([ "$fail" = 0 ] && echo PASS || echo FAIL)"
exit "$fail"
