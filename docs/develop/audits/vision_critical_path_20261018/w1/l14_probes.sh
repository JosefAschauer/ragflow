#!/usr/bin/env bash
# L14 Q2/Q3 amendment probes (W1, operator D2 2026-10-18): from the real api container (admin shares its network
# namespace). Derived from vision_sidecar/harness/q1e_l14_window_probes.sh. TCP connect only, no bytes
# (egress_probe.py); every docker call under timeout; every address read with docker inspect at run time.
# Expect: model-egress:18080, jina-reranker-m0:8000 and openrouter.ai:443 (both through extra_hosts to the forwarders).
# Block: the forwarders' other ports, every production container on rf_ragflow-network at its service ports (the real
# reranker included), published ports at every Docker network gateway, production names, other internet hosts.
# Usage: l14_probes.sh            exit 0 only when every probe matches.
set -u
T="timeout 60"
API=ragflow-go-app-api-1
prod_raw=$($T docker network inspect -f '{{range .Containers}}{{.Name}}={{.IPv4Address}} {{end}}' rf_ragflow-network) \
  || { echo "production network inspect failed"; echo "result=FAIL (discovery)"; exit 1; }
nets=$($T docker network ls -q) || { echo "docker network ls failed"; echo "result=FAIL (discovery)"; exit 1; }
gw_raw=$($T docker network inspect -f '{{range .IPAM.Config}}{{.Gateway}} {{end}}' $nets) \
  || { echo "gateway network inspect failed"; echo "result=FAIL (discovery)"; exit 1; }
mapfile -t PROD_IPS < <(printf '%s' "$prod_raw" | tr ' ' '\n' | grep -v -e '^ragflow-go-egress-' -e '^$' | sed 's/.*=//; s#/.*##')
mapfile -t GATEWAYS < <(printf '%s' "$gw_raw" | tr ' ' '\n' | grep -v '^$' | sort -u)
[ "${#PROD_IPS[@]}" -gt 0 ] || { echo "no production container found"; echo "result=FAIL (discovery)"; exit 1; }
[ "${#GATEWAYS[@]}" -gt 0 ] || { echo "no Docker network gateway found"; echo "result=FAIL (discovery)"; exit 1; }
# Host listeners: every non-loopback TCP listen port of the host, read at run time, probed at every gateway. Port 22
# (sshd, authenticated) is declared reachable by the operator (2026-10-08: "ssh you do not need to block") and is
# probed without gating.
host_raw=$($T ss -Hltn) || { echo "ss failed"; echo "result=FAIL (discovery)"; exit 1; }
mapfile -t HOST_PORTS < <(printf '%s\n' "$host_raw" | awk '{print $4}' | grep -v -E '^127\.|^\[::1\]' | sed 's/.*://' \
  | sort -un)
[ "${#HOST_PORTS[@]}" -gt 0 ] || { echo "no host listener found"; echo "result=FAIL (discovery)"; exit 1; }
BLOCK=()
DECLARED=()
for ip in "${PROD_IPS[@]}"; do for p in 6333 3306 6379 9000 9380 8080 8000; do BLOCK+=("$ip:$p"); done; done
for gw in "${GATEWAYS[@]}"; do for p in "${HOST_PORTS[@]}"; do
  if [ "$p" = 22 ]; then DECLARED+=("$gw:$p"); else BLOCK+=("$gw:$p"); fi
done; done
BLOCK+=(jina-hf-runtime:8080 ragflow_test:9380 rf-mysql-1:3306 rf-redis-1:6379 qdrant:6333 rf-minio-1:9000
        172.31.250.10:80 172.31.250.10:8000 172.31.250.18:22 172.31.250.18:443 jina-reranker-m0:8001
        openrouter.ai:80 1.1.1.1:443 8.8.8.8:53 1.1.1.1:80 140.82.121.4:443)
args=()
for t in model-egress:18080 jina-reranker-m0:8000 openrouter.ai:443; do args+=(--expect "$t"); done
for t in "${BLOCK[@]}"; do args+=(--block "$t"); done
echo "## api ($API): ${#BLOCK[@]} blocked targets, production containers ${#PROD_IPS[@]}, gateways ${#GATEWAYS[@]}," \
  "host listener ports ${HOST_PORTS[*]}"
timeout 900 docker exec $API /usr/bin/python3 -B /sidecar/harness/egress_probe.py "${args[@]}"
rc=$?
echo "## declared, not gating (operator 2026-10-08): sshd at the gateways"
dargs=(); for t in "${DECLARED[@]}"; do dargs+=(--expect "$t"); done
timeout 300 docker exec $API /usr/bin/python3 -B /sidecar/harness/egress_probe.py "${dargs[@]}" | grep -v '^unexpected:'
echo "exit=$rc"
[ "$rc" = 0 ] && echo "result=PASS" || echo "result=FAIL"
exit $rc
