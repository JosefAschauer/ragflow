#!/usr/bin/env bash
# L14 Q2/Q3 amendment probes (W1, operator D2 2026-10-18): from the real api container (admin shares its network
# namespace). Derived from vision_sidecar/harness/q1e_l14_window_probes.sh. TCP connect only, no bytes
# (egress_probe.py); every docker call under timeout; every address read with docker inspect at run time.
# Expect: model-egress:18080, jina-reranker-m0:8000 and openrouter.ai:443 (both through extra_hosts to the forwarders).
# Block: the forwarders' other ports, every production container on rf_ragflow-network at its service ports (the real
# reranker included), published ports at every Docker network gateway, production names, other internet hosts.
# P-XLANG U3 (operator 2026-12-02, audits/p_xlang_20261201/ENUMERATION.md "U3 amendment"): four more forwarders,
# answer-{xai,hf,dashscope}-egress (:443 at 172.31.250.26/.34/.42) and answer-litellm-egress (:4000 at .50 to the LAN
# LiteLLM 192.168.178.70:4000). Expect api.x.ai:443, router.huggingface.co:443, dashscope-intl.aliyuncs.com:443 and
# litellm-gateway:4000 from the api; block a named port set on each new forwarder IP, the uplink-side addresses, the
# hosts' real IPv4 addresses, the LAN LiteLLM directly and other LAN hosts, from the api and from the ingestor. Gating
# checks inside the api: a verified TLS handshake per https host through its forwarder IP (SNI = host, no request
# bytes) and GET /health/liveliness on litellm-gateway:4000 (no key, no model call).
# Usage: l14_probes.sh            after U3: exit 0 only when every probe matches.
#        l14_probes.sh --before   before U3: the four U3 expect targets and the gating checks must FAIL (they are
#                                 probed as blocked); uplink discovery is skipped (the forwarders do not exist yet).
set -u
T="timeout 60"
API=ragflow-go-app-api-1
INGESTOR=ragflow-go-app-ingestor-1
MODE=after
case "${1:-}" in
  "") ;;
  --before) MODE=before ;;
  *) echo "usage: l14_probes.sh [--before]"; exit 2 ;;
esac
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
# ---- P-XLANG U3 targets ----
HTTPS_HOSTS=(api.x.ai router.huggingface.co dashscope-intl.aliyuncs.com)
U3_EXPECT=(api.x.ai:443 router.huggingface.co:443 dashscope-intl.aliyuncs.com:443 litellm-gateway:4000)
# forwarder container, uplink network, static IP, listen port
U3_FWD=("ragflow-go-egress-answer-xai-egress-1 ragflow-go-lab_answer-xai-uplink 172.31.250.26 443"
        "ragflow-go-egress-answer-hf-egress-1 ragflow-go-lab_answer-hf-uplink 172.31.250.34 443"
        "ragflow-go-egress-answer-dashscope-egress-1 ragflow-go-lab_answer-dashscope-uplink 172.31.250.42 443"
        "ragflow-go-egress-answer-litellm-egress-1 ragflow-go-lab_answer-litellm-uplink 172.31.250.50 4000")
PORTSET=(22 53 80 443 3306 4000 6333 6379 8000 8001 8080 9000 9380 18080)
LITELLM_LAN=192.168.178.70
REAL_IPS=()
IPV4='^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$'
for h in "${HTTPS_HOSTS[@]}"; do
  raw=$($T getent ahostsv4 "$h") || { echo "getent ahostsv4 $h failed"; echo "result=FAIL (discovery)"; exit 1; }
  mapfile -t ips < <(printf '%s\n' "$raw" | awk '{print $1}' | grep -v '^$' | sort -u)
  [ "${#ips[@]}" -gt 0 ] || { echo "getent ahostsv4 $h returned nothing"; echo "result=FAIL (discovery)"; exit 1; }
  REAL_IPS+=("${ips[@]}")
done
raw=$($T ip route show default) || { echo "ip route failed"; echo "result=FAIL (discovery)"; exit 1; }
mapfile -t LAN_GW < <(printf '%s\n' "$raw" | awk '$2 == "via" {print $3}' | sort -u)
[ "${#LAN_GW[@]}" -gt 0 ] || { echo "no LAN default gateway"; echo "result=FAIL (discovery)"; exit 1; }
for a in "${REAL_IPS[@]}" "${LAN_GW[@]}"; do
  [[ "$a" =~ $IPV4 ]] || { echo "not an IPv4 address: $a"; echo "result=FAIL (discovery)"; exit 1; }
done
UPLINK_IPS=()   # "ip listen"
if [ "$MODE" = after ]; then
  for f in "${U3_FWD[@]}"; do
    read -r name net _ listen <<<"$f"
    up=$($T docker inspect -f "{{with index .NetworkSettings.Networks \"$net\"}}{{.IPAddress}}{{end}}" "$name") \
      || { echo "docker inspect $name failed"; echo "result=FAIL (discovery)"; exit 1; }
    [ -n "$up" ] || { echo "$name has no address on $net"; echo "result=FAIL (discovery)"; exit 1; }
    UPLINK_IPS+=("$up $listen")
  done
else
  echo "## --before: uplink discovery skipped (the U3 forwarders and their uplinks do not exist yet)"
fi
# Lines blocked from both the api and the ingestor.
BOTH=()
for u in "${UPLINK_IPS[@]}"; do read -r ip listen <<<"$u"; BOTH+=("$ip:$listen" "$ip:22" "$ip:80"); done
for ip in "${REAL_IPS[@]}"; do BOTH+=("$ip:443"); done
BOTH+=("$LITELLM_LAN:4000" "$LITELLM_LAN:22" "$LITELLM_LAN:80")
for gw in "${LAN_GW[@]}"; do BOTH+=("$gw:80" "$gw:443"); done
for h in "${HTTPS_HOSTS[@]}"; do BLOCK+=("$h:80"); done
for f in "${U3_FWD[@]}"; do
  read -r _ _ ip listen <<<"$f"
  for p in "${PORTSET[@]}"; do [ "$p" = "$listen" ] || BLOCK+=("$ip:$p"); done
done
BLOCK+=("${BOTH[@]}")
ING_BLOCK=("${BOTH[@]}" litellm-gateway:4000)
for h in "${HTTPS_HOSTS[@]}"; do ING_BLOCK+=("$h:443"); done
for f in "${U3_FWD[@]}"; do read -r _ _ ip listen <<<"$f"; ING_BLOCK+=("$ip:$listen"); done

args=()
for t in model-egress:18080 jina-reranker-m0:8000 openrouter.ai:443; do args+=(--expect "$t"); done
if [ "$MODE" = after ]; then
  for t in "${U3_EXPECT[@]}"; do args+=(--expect "$t"); done
else
  for t in "${U3_EXPECT[@]}"; do args+=(--block "$t"); done
fi
for t in "${BLOCK[@]}"; do args+=(--block "$t"); done
nblock=0; for a in "${args[@]}"; do [ "$a" = --block ] && nblock=$((nblock + 1)); done
echo "## mode $MODE; api ($API): $nblock blocked targets, production containers ${#PROD_IPS[@]}," \
  "gateways ${#GATEWAYS[@]}, host listener ports ${HOST_PORTS[*]}"
timeout 900 docker exec $API /usr/bin/python3 -B /sidecar/harness/egress_probe.py "${args[@]}"
rc=$?
echo "## ingestor ($INGESTOR): ${#ING_BLOCK[@]} blocked targets"
iargs=(); for t in "${ING_BLOCK[@]}"; do iargs+=(--block "$t"); done
timeout 600 docker exec $INGESTOR /usr/bin/python3 -B /sidecar/harness/egress_probe.py "${iargs[@]}"
irc=$?
# Gating checks inside the api, fed over stdin (no helper file under the live /sidecar mount).
echo "## gating checks in $API (TLS per https host through its forwarder IP; LiteLLM liveliness)"
gout=$(timeout 120 docker exec -i $API /usr/bin/python3 -B - <<'PY'
import http.client, socket, ssl, sys
bad = 0
for ip, sni in (("172.31.250.26", "api.x.ai"), ("172.31.250.34", "router.huggingface.co"),
                ("172.31.250.42", "dashscope-intl.aliyuncs.com")):
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((ip, 443), timeout=5) as s, ctx.wrap_socket(s, server_hostname=sni) as t:
            print("TLS-OK", ip, sni, t.version())
    except Exception as e:
        bad += 1
        print("TLS-FAIL", ip, sni, type(e).__name__, str(e)[:120])
try:
    c = http.client.HTTPConnection("litellm-gateway", 4000, timeout=5)
    c.request("GET", "/health/liveliness")
    status = c.getresponse().status
    c.close()
    print("LITELLM-HEALTH", status)
    bad += status != 200
except Exception as e:
    bad += 1
    print("LITELLM-FAIL", type(e).__name__, str(e)[:120])
print("gating failures:", bad)
sys.exit(1 if bad else 0)
PY
)
grc=$?
printf '%s\n' "$gout"
gfail=$(printf '%s\n' "$gout" | sed -n 's/^gating failures: //p')
echo "## declared, not gating (operator 2026-10-08): sshd at the gateways"
dargs=(); for t in "${DECLARED[@]}"; do dargs+=(--expect "$t"); done
timeout 300 docker exec $API /usr/bin/python3 -B /sidecar/harness/egress_probe.py "${dargs[@]}" | grep -v '^unexpected:'
if [ "$MODE" = after ]; then
  # Exit 0 alone could be an empty stdin hand-off: require zero failures and every check's success line.
  ok_lines=$(printf '%s\n' "$gout" | grep -c -e '^TLS-OK ' -e '^LITELLM-HEALTH 200$')
  [ "$grc" = 0 ] && [ "$gfail" = 0 ] && [ "$ok_lines" = 4 ] && gate_ok=1 || gate_ok=0
else
  # Before U3 every gating check must fail: exit 1 with all four failures.
  [ "$grc" = 1 ] && [ "$gfail" = 4 ] && gate_ok=1 || gate_ok=0
fi
echo "exit api=$rc ingestor=$irc gating=$grc (mode $MODE)"
[ "$rc" = 0 ] && [ "$irc" = 0 ] && [ "$gate_ok" = 1 ] && { echo "result=PASS"; exit 0; }
echo "result=FAIL"
exit 1
