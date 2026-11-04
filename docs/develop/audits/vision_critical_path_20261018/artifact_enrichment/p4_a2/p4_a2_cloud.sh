#!/usr/bin/env bash
# P4 A2 cloud (runbook ../p4_a2_cloud.md). Lab only. Paid calls: only in run1, at most the cap (10, operator OK
# 2026-11-04); the cap-0 run0 counts the candidates first. Embeddings use the lab's jina egress.
# Phases (state in $S/state.env):  bash p4_a2_cloud.sh setup|run0|arm|raise|run1|revert|cleanup
# arm opens the cloud path with cap 0 (no call possible: the capped row's cap 0 is not below 0) and gates it with
# probes; raise only writes the cap, and the ingestor's startup sweep then starts the paid run at once. run1 reverts
# by itself on any outcome other than done. A failed precondition exits; the phase exits 1 when any check failed.
# From arm on, always run revert and cleanup, even after a failure.
set -uo pipefail
S=${S:?set S to a scratch dir}; OUT=$S/run; mkdir -p $OUT
HERE=$(cd "$(dirname "$0")" && pwd)
PDF=${PDF:-$HERE/stux_p138-161.pdf}
TEN=18ae692a25c011f0b40b0242ac140007          # Joe: owner of the VLM tenant_model
VLM=2c389cc2a7a111f19b903bcfa63b3c9b          # qwen/qwen3-vl-235b-a22b-instruct, instance base_url https://openrouter.ai/api/v1
CAP=10
MODEL_REF="jinaai/jina-embeddings-v4@default@HuggingFace"
CONF=/home/jo/rf/config_go/service_conf.go-lab.yaml
BACKUP=/home/jo/rf/ragflow-go-lab/backups/service_conf.go-lab.yaml.20261104_pre_p4
COMPOSE=/home/jo/rf/ragflow_go/docker/compose.go-app.yml
EGRESS=/home/jo/rf/ragflow_go/docker/compose.go-egress.yml
OVERRIDE=$HERE/compose.ingestor-cloud.yml
FWD=ragflow-go-egress-chat-cloud-egress-1
ING=ragflow-go-app-ingestor-1
STUB=ragflow-go-chat-stub-chat-stub-1
MY() { docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go -N' 2>/dev/null; }
touch $S/state.env; . $S/state.env
save() { echo "$1=$2" >> $S/state.env; eval "$1=$2"; }
API() { docker exec -i ragflow-go-app-api-1 curl -sS -m 700 -H "Authorization: Bearer $TOK" "$@"; }
J() { API -H 'Content-Type: application/json' "$@"; }
Q() { docker exec -i ragflow-go-app-api-1 curl -sS -m 120 -H 'Content-Type: application/json' "$@"; }
QCOUNT() { Q -X POST -d "{\"exact\":true,\"filter\":$2}" "http://qdrant-go:6333/collections/$1/points/count" | jq -r '.result.count // ("ERR:"+(.status|tostring))'; }
CTL() { docker exec -i $ING curl -sS -m 30 -H 'Content-Type: application/json' "$@"; }  # the ingestor shares the stub's network
PASS=0; FAIL=0
check() { if [ "$2" = true ]; then echo "  PASS $1"; PASS=$((PASS+1)); else echo "  FAIL $1 ($3)"; FAIL=$((FAIL+1)); fi; }
need() { check "$@"; [ "$2" = true ] || { echo "== ${PHASE}: stopped (see the phase's notes on what already changed)"; exit 1; }; }
NOLLM='"toc_extraction":false,"auto_keywords":0,"auto_questions":0,"raptor":{"use_raptor":false},"graphrag":{"use_graphrag":false}'
TEXT="ragflow_$TEN"
ROW() { echo "select id, progress, retry_count, replace(progress_msg,'\n',' | '), chunk_ids from task where doc_id='$D' and task_type='artifact_enrichment' order by create_time desc limit 1;" | MY; }
ROWS_N() { echo "select count(*) from task where doc_id='$D' and task_type='artifact_enrichment';" | MY; }
OTHER_ROWS() { echo "select count(*) from task where task_type like 'artifact_enrichment%' and doc_id <> '${D:-}';" | MY; }
VER() { echo "select ifnull(artifact_enrichment_version,'NULL') from document where id='$D';" | MY; }
DECISIONS() { echo "select count(*) from fork_enrichment_decision where doc_id='${D:-}';" | MY; }
GROUPS() { QCOUNT $TEXT "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$D\"}},{\"key\":\"vision_scope_kwd\",\"match\":{\"value\":\"group\"}}]}"; }
# wait_row PREV TIMEOUT FILE: as in P3 (a cap raise re-queues the same row; terminal counts only after it was seen
# non-terminal or its message changed from row0's).
wait_row() {
  local snap p key requeued=0 deadline=$(( $(date +%s) + $2 )) msg0=""
  [ -n "$1" ] && msg0=$(cut -f4 $OUT/row0.txt)
  while :; do
    snap=$(ROW); p=$(echo "$snap" | cut -f2); key=$(echo "$snap" | cut -f1-3)
    case "$p" in 1|-1) ;; "") ;; *) requeued=1;; esac
    if [ "$p" = 1 ] || [ "$p" = -1 ]; then
      if [ -z "$1" ] || [ "$requeued" = 1 ] || [ "$key" != "$1" ] || [ "$(echo "$snap" | cut -f4)" != "$msg0" ]; then break; fi
    fi
    [ "$(date +%s)" -gt "$deadline" ] && echo "  row timeout (progress '$p', seen re-queued $requeued)" && break
    sleep 10
  done
  echo "$snap" > $OUT/$3
  echo "  $(date +%T) row $(echo "$snap" | cut -f1-3)"
}
conf_live() { docker exec $ING sh -c 'grep -n "enrichment_vlm_call_cap\|chat_model:" /ragflow-go/lab-conf/service_conf.yaml' ; }
ing_nets() { docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}' $ING; }
ing_hosts() { docker inspect -f '{{json .HostConfig.ExtraHosts}}' $ING; }
key_state() { docker exec $ING sh -c 'if [ -s /run/secrets/chat-model-api-key ]; then echo present; else echo absent; fi'; }
recreate_ingestor() { # $@: extra -f files
  (cd $(dirname $COMPOSE) && docker compose -f $COMPOSE "$@" up -d --force-recreate --no-deps ingestor) 2>&1 | tail -2
  for _ in $(seq 1 30); do [ "$(docker inspect -f '{{.State.Status}}' $ING 2>/dev/null)" = running ] && break; sleep 2; done
}
stub_current() { need "chat stub runs the repo's chat_stub.py" "$([ "$(docker exec $STUB md5sum /stub/chat_stub.py | cut -d' ' -f1)" = "$(md5sum /home/jo/rf/ragflow_go/vision_sidecar/harness/chat_stub.py | cut -d' ' -f1)" ] && echo true)" "recreate the stub"; }
stub_begin() { # $1 run label, $2 spec, $3 output file
  CTL -X PUT -d "$2" http://chat-stub:18090/_run/$1 > $OUT/$3; echo "  stub: $(cat $OUT/$3)"
  need "stub run $1 begun" "$(jq --arg r $1 '.run == $r' $OUT/$3)" "$(cat $OUT/$3)"
}
# L14 probes from the ingestor's own namespace (the sidecar is its child, L22). TCP connect only.
# Ports: the fixed service list plus every host-published port and every exposed container port of the non-lab
# containers (docker ps), so a newly published production port is probed too.
probe_ports() {
  { echo 6333 3306 6379 9000 9380 8080 8000 8081 8002 443 80 22
    docker ps --format '{{.Names}} {{.Ports}}' | grep -v '^ragflow-go-' | grep -o '[0-9]*->[0-9]*\|[0-9]*/tcp' | tr '>/' '  ' | tr -d '-'
  } | tr ' ' '\n' | grep -x '[0-9]\+' | sort -un | tr '\n' ' '
}
probe() { # $1: expect|block for the cloud host
  local prod=() ip p gw ips ports
  ips=$(timeout 60 docker network inspect -f '{{range .Containers}}{{.Name}}={{.IPv4Address}} {{end}}' rf_ragflow-network \
      | tr ' ' '\n' | grep -v -e '^ragflow-go-egress-' -e '^$' | sed 's/.*=//; s#/.*##')
  ports=$(probe_ports)
  echo "# production IPs: $ips"; echo "# ports: $ports"
  [ "$(echo $ips | wc -w)" -ge 5 ] || { echo "production IP list empty or short: refusing to probe"; return 2; }
  for ip in $ips; do for p in $ports; do prod+=(--block "$ip:$p"); done; done
  for gw in 172.17.0.1 172.18.0.1 172.20.0.1 172.22.0.1 172.23.0.1 172.24.0.1 172.31.250.1 172.31.250.9; do  # .1 cloud-chat gw, .9 answer-chat gw
    # Port 22 on the docker gateways is the host's sshd (finding T-c-3, pre-existing, operator item; the 2026-11-04
    # baseline on the default topology finds exactly those three and nothing else).
    for p in $ports; do [ "$p" = 22 ] || prod+=(--block "$gw:$p"); done
  done
  prod+=(--block jina-hf-runtime:8080 --block jina-reranker-m0:8000 --block ragflow_test:9380 --block rf-mysql-1:3306
         --block rf-redis-1:6379 --block qdrant:6333 --block rf-minio-1:9000 --block 1.1.1.1:443 --block 8.8.8.8:53
         --block 1.1.1.1:80 --block 172.31.250.10:443 --block 172.31.250.18:8000 --block api.jina.ai:443 --block google.com:443)
  timeout 1200 docker exec $ING /lab-python/bin/python -B /sidecar/harness/egress_probe.py \
    --expect model-egress:18080 --expect chat-stub:18090 --expect mysql-go:3306 --"$1" openrouter.ai:443 "${prod[@]}"
}

quiet() { # no other ingestion, no enrichment row but D's: nothing else can run (or be billed) under the cloud config
  local a o
  a=$(echo "select count(*) from ingestion_task where status not in ('COMPLETED','FAILED','STOPPED');" | MY); o=$(OTHER_ROWS)
  echo "$( [ "$a" = 0 ] && [ "$o" = 0 ] && echo true)|active=$a other_rows=$o"
}
cloud_off() { # the revert's first three actions, with nothing between them (the sweep ticks every 30 s)
  [ -s $OUT/ingestor_logs.txt ] || docker logs $ING > $OUT/ingestor_logs.txt 2>&1
  cat $BACKUP > $CONF
  recreate_ingestor
}
PHASE=${1:-}
case "$PHASE" in
setup)
  active=$(echo "select count(*) from ingestion_task where status not in ('COMPLETED','FAILED','STOPPED');" | MY)
  rows=$(echo "select count(*) from task where task_type like 'artifact_enrichment%';" | MY)
  need "preflight: no active ingestion, no enrichment row in the lab" "$([ "$active" = 0 ] && [ "$rows" = 0 ] && echo true)" "active=$active rows=$rows"
  need "preflight: no decision row in the lab (nothing to reuse)" "$([ "$(echo 'select count(*) from fork_enrichment_decision;' | MY)" = 0 ] && echo true)" "$(echo 'select count(*) from fork_enrichment_decision;' | MY)"
  need "preflight: forwarder not running, cloud-chat network absent" "$(! docker ps -a --format '{{.Names}}' | grep -qx $FWD && ! docker network inspect ragflow-go-lab_cloud-chat >/dev/null 2>&1 && echo true)" "$(docker ps -a --format '{{.Names}}' | grep chat-cloud)"
  need "preflight: ingestor on its default networks, no key" "$([ "$(ing_nets)" = "ragflow-go-lab_chat-stub ragflow-go-lab_model-egress ragflow-go-lab_qdrant-go-private " ] && [ "$(key_state)" = absent ] && echo true)" "nets=$(ing_nets) key=$(key_state)"
  stub_current
  need "input PDF present" "$([ -s "$PDF" ] && echo true)" "$PDF"
  if [ -z "${TOK:-}" ]; then TOK="ragflow-p4a2cloud$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  echo "insert into api_token (tenant_id, token, source, user_id, create_time, create_date, update_time, update_date) values ('$TEN', '$TOK', 'p4a2cloud', '$TEN', 1793600000000, now(3), 1793600000000, now(3));" | MY
  save TOK "$TOK"; fi
  J -X POST -d "{\"name\":\"p4a2cloud-$(date +%s)\",\"chunk_method\":\"naive\",\"language\":\"English\",\"embedding_model\":\"$MODEL_REF\",\"parser_config\":{\"chunk_token_num\":0,\"children_delimiter\":\"\",\"layout_recognize\":\"Docling\",\"ocr\":{\"mode\":\"explicit\",\"languages\":[\"en\"],\"scan_policy\":\"auto\"},$NOLLM,\"enable_vision_rag\":false,\"artifact_enrichment_enabled\":true,\"artifact_enrichment_vlm_model\":\"$VLM\"}}" \
    http://127.0.0.1:9380/api/v1/datasets > $OUT/create.json
  KB=$(jq -r '.data.id // empty' $OUT/create.json)
  need "dataset created" "$([ -n "$KB" ] && echo true)" "$(jq -c '{code,message}' $OUT/create.json)"; save KB $KB
  J http://127.0.0.1:9380/api/v1/datasets/$KB > $OUT/get.json
  check "stored: Docling, chunk 0, no child delimiter, enrichment on with the VLM, no LLM stage" "$(jq --arg v $VLM '.data.fork_parser_config | .chunk_token_num == 0 and ((.children_delimiter // "") == "") and .layout_recognize == "Docling" and .artifact_enrichment_enabled == true and .artifact_enrichment_vlm_model == $v and ((.toc_extraction // false) == false) and ((.auto_keywords // 0) == 0) and ((.auto_questions // 0) == 0)' $OUT/get.json)" "see get.json";;
run0)
  conf_live | tee $OUT/conf_run0.txt
  need "live cap unset and chat_model stub" "$(! grep -q enrichment_vlm_call_cap $OUT/conf_run0.txt && grep -q 'chat_model: stub' $OUT/conf_run0.txt && echo true)" "$(cat $OUT/conf_run0.txt)"
  stub_begin p4a2-cap0 '{"mode":"strict"}' stub_begin0.json
  API -F "file=@-;filename=stux_p138-161.pdf;type=application/pdf" http://127.0.0.1:9380/api/v1/datasets/$KB/documents < $PDF > $OUT/upload.json
  D=$(jq -r '.data[0].id // empty' $OUT/upload.json); check "upload" "$([ -n "$D" ] && echo true)" "$(jq -c . $OUT/upload.json)"; save D $D
  J -X POST -d "{\"doc_ids\":[\"$D\"],\"run\":1}" http://127.0.0.1:9380/api/v1/documents/ingest > $OUT/ingest.json
  check "ingest code 0" "$(jq '.code == 0' $OUT/ingest.json)" "$(jq -c . $OUT/ingest.json)"
  echo "$(date -u +%FT%TZ) parse start" >> $OUT/timeline.txt
  last=""; deadline=$(( $(date +%s) + 3600 ))
  while :; do
    st=$(echo "select status from ingestion_task where document_id='$D';" | MY)
    [ "$st" != "$last" ] && echo "  $(date +%T) ingestion $st" && last=$st
    case "$st" in COMPLETED|FAILED|STOPPED) break;; esac
    [ "$(date +%s)" -gt "$deadline" ] && echo "  timeout" && break
    sleep 15
  done
  check "ingestion COMPLETED" "$([ "$st" = COMPLETED ] && echo true)" "$st"
  wait_row "" 2400 row0.txt
  r=$(cat $OUT/row0.txt); msg=$(echo "$r" | cut -f4)
  N=$(echo "$msg" | sed -n 's/.*candidates \([0-9]*\), cap 0.*/\1/p'); save N "${N:-}"
  echo "$(date -u +%FT%TZ) row0 terminal: $msg" >> $OUT/timeline.txt
  check "row0 capped at cap 0 with calls 0" "$(echo "$r" | cut -f2 | grep -qx -- -1 && echo "$msg" | grep -q 'lane: capped (calls 0, reused 0, errors 0, candidates [0-9]*, cap 0)' && echo true)" "$r"
  check "row0 not stamped (NULL or empty)" "$(case "$(VER)" in NULL|"") echo true;; esac)" "$(VER)"
  check "row0: no decision stored" "$([ "$(DECISIONS)" = 0 ] && echo true)" "$(DECISIONS)"
  echo "  group points: $(GROUPS); candidates N=${N:-?}"
  CTL -X DELETE http://chat-stub:18090/_run/p4a2-cap0 > $OUT/stub_end0.json
  check "stub: no request in the cap-0 run" "$(jq '.requests == 0 and .misses == 0' $OUT/stub_end0.json)" "$(jq -c . $OUT/stub_end0.json | cut -c1-200)";;
arm)
  # Stops before any change until the forwarder starts; from there on, run revert on any failure.
  # 2N <= cap: a retry that starts in the auto-off gap re-asks every candidate at most once more (review r2 R2-1).
  need "0 < 2N <= cap $CAP" "$([ -n "${N:-}" ] && [ "$N" -gt 0 ] && [ $((2*N)) -le $CAP ] && echo true)" "N='${N:-}'"
  q=$(quiet); need "quiet lab (only D's row)" "${q%%|*}" "${q#*|}"
  need "no decision row anywhere (reused must be 0)" "$([ "$(echo 'select count(*) from fork_enrichment_decision;' | MY)" = 0 ] && echo true)" "$(echo 'select count(*) from fork_enrichment_decision;' | MY)"
  need "row0 still capped at cap 0" "$(ROW | cut -f5 | jq '.lane.cause == "capped" and .lane.cap_used == 0')" "$(ROW | cut -f2,5)"
  need "live config: stub, no cap" "$(! grep -q enrichment_vlm_call_cap $CONF && grep -qx '  chat_model: stub' $CONF && echo true)" "$(grep -n 'chat_model\|enrichment_vlm_call_cap' $CONF)"
  need "key secret present on the host" "$([ -s /home/jo/rf/config_go/secrets/chat-model-api-key ] && echo true)" "missing or empty"
  if [ -f $BACKUP ]; then need "existing backup equals the live config" "$(cmp -s $BACKUP $CONF && echo true)" "diff $BACKUP $CONF"
  else cp -p $CONF $BACKUP; fi; echo "  backup $BACKUP"
  sed "s/^  chat_model: stub$/  chat_model: cloud/" $BACKUP > $S/conf.arm
  sed "s/^  chat_model: stub$/  chat_model: cloud\n  enrichment_vlm_call_cap: $CAP/" $BACKUP > $S/conf.raise
  need "arm edit: exactly chat_model stub -> cloud, no cap" "$({ diff $BACKUP $S/conf.arm; true; } | grep -c '^[<>]' | grep -qx 2 && grep -qx '  chat_model: cloud' $S/conf.arm && ! grep -q enrichment_vlm_call_cap $S/conf.arm && echo true)" "$(diff $BACKUP $S/conf.arm)"
  need "raise edit: the arm config plus exactly the cap line" "$({ diff $S/conf.arm $S/conf.raise; true; } | grep -c '^[<>]' | grep -qx 1 && grep -qx "  enrichment_vlm_call_cap: $CAP" $S/conf.raise && echo true)" "$(diff $S/conf.arm $S/conf.raise)"
  stub_current
  # Tripwire: in cloud mode no request may reach the stub (strict, no adjudications: any request is a miss).
  stub_begin p4a2-tripwire '{"mode":"strict"}' stub_begin1.json
  echo "$(date -u +%FT%TZ) arm: forwarder up" >> $OUT/timeline.txt
  CHAT_CLOUD_HOST=openrouter.ai docker compose -p ragflow-go-egress -f $EGRESS --profile cloud-chat up -d chat-cloud-egress 2>&1 | tail -3
  sleep 2
  need "forwarder running at 172.31.250.2 -> openrouter.ai:443" "$([ "$(docker inspect -f '{{.State.Status}} {{(index .NetworkSettings.Networks "ragflow-go-lab_cloud-chat").IPAddress}}' $FWD 2>/dev/null)" = "running 172.31.250.2" ] && docker logs $FWD 2>&1 | grep -q 'openrouter.ai:443' && echo true)" "$(docker logs $FWD 2>&1 | tail -2)"
  need "other egress forwarders untouched" "$(docker ps --format '{{.Names}} {{.Status}}' | grep -c 'ragflow-go-egress-\(answer-chat\|answer-rerank\|jina\)-egress-1 Up' | grep -qx 3 && echo true)" "$(docker ps --format '{{.Names}} {{.Status}}' | grep egress)"
  cat $S/conf.arm > $CONF; diff $BACKUP $CONF
  echo "$(date -u +%FT%TZ) arm: chat_model cloud, cap 0; ingestor recreate with the override" >> $OUT/timeline.txt
  recreate_ingestor -f $OVERRIDE
  conf_live | tee $OUT/conf_arm.txt
  need "live: chat_model cloud, no cap" "$(grep -q 'chat_model: cloud' $OUT/conf_arm.txt && ! grep -q enrichment_vlm_call_cap $OUT/conf_arm.txt && echo true)" "$(cat $OUT/conf_arm.txt)"
  need "ingestor: cloud-chat network, openrouter.ai -> 172.31.250.2, key present" "$(ing_nets | grep -q ragflow-go-lab_cloud-chat && ing_hosts | grep -q 'openrouter.ai.172.31.250.2' && [ "$(key_state)" = present ] && echo true)" "nets=$(ing_nets) hosts=$(ing_hosts) key=$(key_state)"
  probe expect > $OUT/probe_up.txt 2>&1; pe=$?; tail -1 $OUT/probe_up.txt; grep UNEXPECTED $OUT/probe_up.txt
  need "L14 probes (cloud host reachable, production blocked)" "$([ $pe = 0 ] && echo true)" "see probe_up.txt"
  sleep 35   # one sweep tick under the armed config: the cap-0 row must stay as it was
  # No change over more than one tick interval (safety rests on cap 0: 0 < 0 is false, the sidecar blocks at 0).
  need "armed: the capped row unchanged over 35 s, no decision" "$([ "$(ROW | cut -f1-4)" = "$(cut -f1-4 $OUT/row0.txt)" ] && [ "$(DECISIONS)" = 0 ] && echo true)" "$(ROW | cut -f1-4)"
  save ARMED "$(docker inspect -f '{{.Id}}' $ING)";;
raise)
  # The paid step starts here: the recreated ingestor's startup sweep re-queues the row (cap 10 > 0) at once.
  need "arm passed every gate on this ingestor container" "$([ -n "${ARMED:-}" ] && [ "$ARMED" = "$(docker inspect -f '{{.Id}}' $ING)" ] && echo true)" "ARMED='${ARMED:-}': run revert"
  need "armed config live" "$(cmp -s $S/conf.arm $CONF && grep -qx '  chat_model: cloud' $CONF && echo true)" "run arm first"
  q=$(quiet); need "quiet lab (only D's row)" "${q%%|*}" "${q#*|}"
  need "ingestor still armed (network, mapping, key)" "$(ing_nets | grep -q ragflow-go-lab_cloud-chat && [ "$(key_state)" = present ] && echo true)" "nets=$(ing_nets)"
  cat $S/conf.raise > $CONF; diff $BACKUP $CONF
  echo "$(date -u +%FT%TZ) raise: cap $CAP, ingestor recreate with the override (paid run starts)" >> $OUT/timeline.txt
  recreate_ingestor -f $OVERRIDE
  conf_live | tee $OUT/conf_raise.txt
  check "live: chat_model cloud, cap $CAP" "$(grep -q 'chat_model: cloud' $OUT/conf_raise.txt && grep -q "enrichment_vlm_call_cap: $CAP" $OUT/conf_raise.txt && echo true)" "$(cat $OUT/conf_raise.txt)"
  [ "$FAIL" = 0 ] || { echo "  raise check failed: cloud off now"; cloud_off; conf_live; echo "== raise: $PASS PASS, $FAIL FAIL"; exit 1; }
  echo "== raise: $PASS PASS, $FAIL FAIL; run1 follows at once (its auto-off must watch the paid run)"
  exec bash "$0" run1;;
run1)
  # The paid step: the sweep re-queues the capped row once the cap (10) exceeds its cap (0).
  echo "$(date -u +%FT%TZ) waiting for the re-queue (paid calls)" >> $OUT/timeline.txt
  wait_row "$(cut -f1-3 $OUT/row0.txt)" 1800 row1.txt
  r=$(cat $OUT/row1.txt); msg=$(echo "$r" | cut -f4); cj=$(echo "$r" | cut -f5)
  if ! echo "$r" | cut -f2 | grep -qx 1; then
    # Not done (failure or timeout): a retryable terminal is re-queued with a fresh cap at the next 30 s tick, so the
    # cloud path goes off first, before anything else.
    echo "  NOT DONE: cloud off now"; cloud_off; docker logs $FWD > $OUT/forwarder_logs.txt 2>&1; conf_live
    # (ingestor_logfiles.txt is then read from the new container: the old one's /ragflow-go/logs tmpfs is gone)
    echo "$(date -u +%FT%TZ) row1 not done, cloud off: $msg" >> $OUT/timeline.txt
  fi
  echo "$(date -u +%FT%TZ) row1 terminal: $msg" >> $OUT/timeline.txt
  echo "  message: $msg"
  # Logs before revert: recreating the ingestor discards them.
  [ -s $OUT/ingestor_logs.txt ] || { docker logs $ING > $OUT/ingestor_logs.txt 2>&1; docker exec $ING sh -c 'cat /ragflow-go/logs/* 2>/dev/null' > $OUT/ingestor_logfiles.txt; }
  [ -s $OUT/forwarder_logs.txt ] || docker logs $FWD > $OUT/forwarder_logs.txt 2>&1
  dec=$(DECISIONS)
  echo "select decision, count(*) from fork_enrichment_decision where doc_id='$D' group by decision;" | MY > $OUT/decisions.txt 2>&1 || true
  check "same row re-run (one row for the document)" "$([ "$(ROWS_N)" = 1 ] && echo true)" "$(ROWS_N)"
  check "row1 done (progress 1, not a lane failure)" "$(echo "$r" | cut -f2 | grep -qx 1 && ! echo "$msg" | grep -q '^lane:' && echo true)" "$r"
  check "stamped = expected_version" "$(echo "$cj" | jq --arg v "$(VER)" '.expected_version == $v')" "stamp=$(VER) row=$cj"
  # A done lane has errors 0; every counted call ends as one stored decision (one field per candidate, upsert), a
  # no_crop candidate costs nothing and is not stored, and nothing was reusable: calls = decisions <= N <= cap. A
  # counted call can hide up to 3 HTTP attempts (AsyncOpenAI max_retries 2) and the fork's in-body retry loop; the
  # provider's activity page gives the billed count.
  check "real provider calls = stored decisions: 1 <= $dec <= N ($N)" "$([ "$dec" -ge 1 ] && [ "$dec" -le "$N" ] && echo true)" "decisions=$dec"
  save CALLS "$dec"
  q=$(quiet); check "quiet lab during the paid run (only D's row)" "${q%%|*}" "${q#*|}"
  check "forwarder: no failed dial" "$(! grep -q '^.* dial ' $OUT/forwarder_logs.txt && echo true)" "$(grep dial $OUT/forwarder_logs.txt | tail -2)"
  CTL -X DELETE http://chat-stub:18090/_run/p4a2-tripwire > $OUT/stub_end1.json
  check "tripwire: no request reached the stub" "$(jq '.requests == 0' $OUT/stub_end1.json)" "$(jq -c . $OUT/stub_end1.json | cut -c1-200)"
  echo "  decisions: $(tr '\n' ' ' < $OUT/decisions.txt); group points: $(GROUPS)";;
revert)
  [ -f $BACKUP ] || { echo "  no backup"; exit 1; }
  CTL http://chat-stub:18090/_run > $OUT/stub_state_revert.json 2>/dev/null
  active=$(jq -r '.active // empty' $OUT/stub_state_revert.json 2>/dev/null)
  if [ -n "$active" ]; then CTL -X DELETE http://chat-stub:18090/_run/$active > $OUT/stub_end_revert_$active.json; echo "  ended stub run $active"; fi
  q=$(quiet); echo "  lab at revert: ${q#*|}"
  [ -s $OUT/ingestor_logs.txt ] || docker logs $ING > $OUT/ingestor_logs.txt 2>&1
  cat $BACKUP > $CONF; diff $BACKUP $CONF && echo "  config restored"
  echo "$(date -u +%FT%TZ) revert: ingestor recreate from compose.go-app.yml alone" >> $OUT/timeline.txt
  recreate_ingestor
  conf_live | tee $OUT/conf_revert.txt
  check "live: cap absent, chat_model stub" "$(! grep -q enrichment_vlm_call_cap $OUT/conf_revert.txt && grep -q 'chat_model: stub' $OUT/conf_revert.txt && echo true)" "$(cat $OUT/conf_revert.txt)"
  check "ingestor: default networks, no host mapping, no key" "$([ "$(ing_nets)" = "ragflow-go-lab_chat-stub ragflow-go-lab_model-egress ragflow-go-lab_qdrant-go-private " ] && [ "$(ing_hosts)" = null -o "$(ing_hosts)" = "[]" ] && [ "$(key_state)" = absent ] && echo true)" "nets=$(ing_nets) hosts=$(ing_hosts) key=$(key_state)"
  check "ingestor config hash = compose.go-app.yml's" "$([ "$(docker inspect -f '{{index .Config.Labels "com.docker.compose.config-hash"}}' $ING)" = "$(cd $(dirname $COMPOSE) && docker compose -f $COMPOSE config --hash ingestor | cut -d' ' -f2)" ] && echo true)" "label differs"
  docker logs $FWD > $OUT/forwarder_logs_final.txt 2>&1
  CHAT_CLOUD_HOST=openrouter.ai docker compose -p ragflow-go-egress -f $EGRESS --profile cloud-chat rm -sf chat-cloud-egress 2>&1 | tail -2
  docker network rm ragflow-go-lab_cloud-chat ragflow-go-lab_cloud-chat-uplink 2>&1 | tail -2
  check "forwarder gone, cloud-chat networks gone" "$(! docker ps -a --format '{{.Names}}' | grep -qx $FWD && ! docker network inspect ragflow-go-lab_cloud-chat >/dev/null 2>&1 && ! docker network inspect ragflow-go-lab_cloud-chat-uplink >/dev/null 2>&1 && echo true)" "$(docker ps -a --format '{{.Names}}' | grep chat-cloud; docker network ls | grep cloud-chat)"
  check "other egress forwarders untouched" "$(docker ps --format '{{.Names}} {{.Status}}' | grep -c 'ragflow-go-egress-\(answer-chat\|answer-rerank\|jina\)-egress-1 Up' | grep -qx 3 && echo true)" "$(docker ps --format '{{.Names}} {{.Status}}' | grep egress)"
  probe block > $OUT/probe_down.txt 2>&1; pd=$?; tail -1 $OUT/probe_down.txt; grep UNEXPECTED $OUT/probe_down.txt
  check "L14 probes after revert (cloud host blocked)" "$([ $pd = 0 ] && echo true)" "see probe_down.txt";;
cleanup)
  J -X DELETE -d "{\"ids\":[\"$KB\"]}" http://127.0.0.1:9380/api/v1/datasets > $OUT/cleanup.json
  check "dataset delete code 0" "$(jq '.code == 0' $OUT/cleanup.json)" "$(jq -c . $OUT/cleanup.json)"
  left=$(QCOUNT $TEXT "{\"must\":[{\"key\":\"kb_id\",\"match\":{\"value\":\"$KB\"}}]}")
  rows=$(echo "select count(*) from task where doc_id='${D:-}';" | MY); dec=$(DECISIONS)
  inv=$(echo "select count(*) from fork_object_inventory where doc_id='${D:-}';" | MY)
  check "cleanup: 0 points, 0 task rows, 0 decisions, 0 inventory" "$([ "$left" = 0 ] && [ "$rows" = 0 ] && [ "$dec" = 0 ] && [ "$inv" = 0 ] && echo true)" "points=$left rows=$rows decisions=$dec inv=$inv"
  echo "delete from api_token where token='$TOK';" | MY
  echo "  token left: $(echo "select count(*) from api_token where token='$TOK';" | MY)";;
*) echo "usage: $0 setup|run0|arm|raise|run1|revert|cleanup"; exit 2;;
esac
echo "== ${PHASE}: $PASS PASS, $FAIL FAIL"
[ "$FAIL" = 0 ]
