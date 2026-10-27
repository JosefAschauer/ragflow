#!/usr/bin/env bash
# Lab deploy smoke (same as the r34 deploys): wait for 4 fork workers, 4 retrievals, log scan. Usage: smoke.sh <since-UTC>
SINCE=$1
for i in $(seq 1 60); do n=$(rtk proxy docker logs --since $SINCE ragflow-go-app-api-1 2>&1 | grep -c "fork worker ready"); [ "$n" -ge 4 ] && break; sleep 5; done; echo "ready $n"
T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) ;; *) T="Bearer $T";; esac
run() { printf '%s\n' "$T" | timeout 320 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -s -m 300 -w '\nHTTP %{http_code} %{time_total}s\n' -H \"Authorization: \$T\" -H 'Content-Type: application/json' -d '$2' http://127.0.0.1:9380/api/v1/retrieval" | python3 -I -c "
import sys,json
raw=sys.stdin.read(); body,tail=raw.rsplit('\nHTTP',1)
d=json.loads(body); ch=(d.get('data') or {}).get('chunks') or []
print('$1','HTTP'+tail.strip(),'code',d.get('code'),'chunks',len(ch),'top',[round(c.get('similarity',0),4) for c in ch[:3]])"; }
run TCM '{"question":"Which acupoints treat insomnia?","dataset_ids":["415b04a62bad11f1b4cf95d41b044d0b"]}'
run Psychology '{"question":"What is cognitive dissonance?","dataset_ids":["119fa2d4b2a511f181271de208d4ec14"]}'
run music '{"question":"How is a major scale built?","dataset_ids":["fb3d6b9e7c4811f1b87fb7e4956d8186"]}'
run TCM-rerank '{"question":"Which acupoints treat insomnia?","dataset_ids":["415b04a62bad11f1b4cf95d41b044d0b"],"rerank_id":"jinaai/jina-reranker-m0@default@VLLM"}'
unset T
for c in ragflow-go-app-api-1 ragflow-go-app-admin-1 ragflow-go-app-ingestor-1; do echo "$c $(rtk proxy docker logs --since $SINCE $c 2>&1 | grep -ciE 'byte drift|traceback|panic')"; done
