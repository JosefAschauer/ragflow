#!/usr/bin/env bash
# P3 A2 stub (runbook ../p3_a2_stub.md). Lab only, chat stub, no network to a model.
# Phases (state in $S/state.env):  bash p3_a2_stub.sh setup|run0|raise|run1|revert|cleanup
set -uo pipefail
S=${S:?set S to a scratch dir}; OUT=$S/run; mkdir -p $OUT
PDF=${PDF:?set PDF to stux_p138-161.pdf}
TEN=18ae692a25c011f0b40b0242ac140007          # Joe: owner of the VLM tenant_model
VLM=2c389cc2a7a111f19b903bcfa63b3c9b
MODEL_REF="jinaai/jina-embeddings-v4@default@HuggingFace"
CONF=/home/jo/rf/config_go/service_conf.go-lab.yaml
BACKUP=/home/jo/rf/ragflow-go-lab/backups/service_conf.go-lab.yaml.20261104_pre_p3
COMPOSE=/home/jo/rf/ragflow_go/docker/compose.go-app.yml
STUB=ragflow-go-chat-stub-chat-stub-1
MY() { docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'mysql -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go -N' 2>/dev/null; }
touch $S/state.env; . $S/state.env
save() { echo "$1=$2" >> $S/state.env; eval "$1=$2"; }
API() { docker exec -i ragflow-go-app-api-1 curl -sS -m 700 -H "Authorization: Bearer $TOK" "$@"; }
J() { API -H 'Content-Type: application/json' "$@"; }
Q() { docker exec -i ragflow-go-app-api-1 curl -sS -m 120 -H 'Content-Type: application/json' "$@"; }
QCOUNT() { Q -X POST -d "{\"exact\":true,\"filter\":$2}" "http://qdrant-go:6333/collections/$1/points/count" | jq -r '.result.count // ("ERR:"+(.status|tostring))'; }
CTL() { docker exec -i ragflow-go-app-ingestor-1 curl -sS -m 30 -H 'Content-Type: application/json' "$@"; }  # the ingestor shares the stub's network
PASS=0; FAIL=0
check() { if [ "$2" = true ]; then echo "  PASS $1"; PASS=$((PASS+1)); else echo "  FAIL $1 ($3)"; FAIL=$((FAIL+1)); fi; }
NOLLM='"toc_extraction":false,"auto_keywords":0,"auto_questions":0,"raptor":{"use_raptor":false},"graphrag":{"use_graphrag":false}'
TEXT="ragflow_$TEN"
ROW() { echo "select id, progress, retry_count, replace(progress_msg,'\n',' | '), chunk_ids from task where doc_id='$D' and task_type='artifact_enrichment' order by create_time desc limit 1;" | MY; }
ROWS_N() { echo "select count(*) from task where doc_id='$D' and task_type='artifact_enrichment';" | MY; }
VER() { echo "select ifnull(artifact_enrichment_version,'NULL') from document where id='$D';" | MY; }
DECISIONS() { echo "select count(*) from fork_enrichment_decision where doc_id='$D';" | MY; }
wait_row() { # $1 = previous row progress to wait past ("" for the first row)
  local p deadline=$(( $(date +%s) + ${2:-2400} ))
  while :; do
    p=$(ROW | cut -f2)
    case "$p" in 1|-1) [ "$(ROW | cut -f1,2,3)" != "${1:-}" ] && break;; esac
    [ "$(date +%s)" -gt "$deadline" ] && echo "  row timeout (progress '$p')" && break
    sleep 10
  done
  echo "  $(date +%T) row $(ROW | cut -f1-3)"
}
conf_cap() { docker exec ragflow-go-app-ingestor-1 sh -c 'grep -n "enrichment_vlm_call_cap\|chat_model:" /ragflow-go/lab-conf/service_conf.yaml' ; }
recreate_ingestor() {
  (cd $(dirname $COMPOSE) && docker compose -f $COMPOSE up -d --force-recreate --no-deps ingestor) 2>&1 | tail -2
  for i in $(seq 1 30); do [ "$(docker inspect -f '{{.State.Status}}' ragflow-go-app-ingestor-1 2>/dev/null)" = running ] && break; sleep 2; done
  conf_cap
}

case "${1:-}" in
setup)
  active=$(echo "select count(*) from ingestion_task where status not in ('COMPLETED','FAILED','STOPPED');" | MY)
  rows=$(echo "select count(*) from task where task_type like 'artifact_enrichment%';" | MY)
  check "preflight: no active ingestion, no enrichment row in the lab" "$([ "$active" = 0 ] && [ "$rows" = 0 ] && echo true)" "active=$active rows=$rows"
  [ "$FAIL" = 0 ] || exit 1
  if [ -z "${TOK:-}" ]; then TOK="ragflow-p3a2stub$(head -c 12 /dev/urandom | od -An -tx1 | tr -d ' \n')"
  echo "insert into api_token (tenant_id, token, source, user_id, create_time, create_date, update_time, update_date) values ('$TEN', '$TOK', 'p3a2stub', '$TEN', 1793600000000, now(3), 1793600000000, now(3));" | MY
  save TOK "$TOK"; fi
  J -X POST -d "{\"name\":\"p3a2stub-$(date +%s)\",\"chunk_method\":\"naive\",\"language\":\"English\",\"embedding_model\":\"$MODEL_REF\",\"parser_config\":{\"chunk_token_num\":0,\"children_delimiter\":\"\",\"layout_recognize\":\"Docling\",\"ocr\":{\"mode\":\"explicit\",\"languages\":[\"en\"],\"scan_policy\":\"auto\"},$NOLLM,\"enable_vision_rag\":false,\"artifact_enrichment_enabled\":true,\"artifact_enrichment_vlm_model\":\"$VLM\"}}" \
    http://127.0.0.1:9380/api/v1/datasets > $OUT/create.json
  KB=$(jq -r '.data.id // empty' $OUT/create.json)
  check "dataset created" "$([ -n "$KB" ] && echo true)" "$(jq -c '{code,message}' $OUT/create.json)"; [ -n "$KB" ] || exit 1; save KB $KB
  J http://127.0.0.1:9380/api/v1/datasets/$KB > $OUT/get.json
  echo "  stored: $(jq -c '.data.fork_parser_config | {chunk_token_num, children_delimiter, layout_recognize, enable_vision_rag, artifact_enrichment_enabled, artifact_enrichment_vlm_model, toc_extraction, auto_keywords, auto_questions}' $OUT/get.json)"
  check "stored: Docling, chunk 0, no child delimiter, enrichment on with the VLM, no LLM stage" "$(jq --arg v $VLM '.data.fork_parser_config | .chunk_token_num == 0 and ((.children_delimiter // "") == "") and .layout_recognize == "Docling" and .artifact_enrichment_enabled == true and .artifact_enrichment_vlm_model == $v and ((.toc_extraction // false) == false) and ((.auto_keywords // 0) == 0) and ((.auto_questions // 0) == 0)' $OUT/get.json)" "see get.json";;
run0)
  conf_cap | tee $OUT/conf_run0.txt
  check "live cap unset and chat_model stub" "$(! grep -q enrichment_vlm_call_cap $OUT/conf_run0.txt && grep -q 'chat_model: stub' $OUT/conf_run0.txt && echo true)" "$(cat $OUT/conf_run0.txt)"
  CTL -X PUT -d '{"mode":"strict"}' http://chat-stub:18090/_run/p3a2-cap0 > $OUT/stub_begin0.json; echo "  stub: $(cat $OUT/stub_begin0.json)"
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
  wait_row ""
  r=$(ROW); echo "$r" > $OUT/row0.txt; msg=$(echo "$r" | cut -f4)
  N=$(echo "$msg" | sed -n 's/.*candidates \([0-9]*\), cap 0.*/\1/p'); save N "${N:-}"
  echo "$(date -u +%FT%TZ) row0 terminal: $msg" >> $OUT/timeline.txt
  check "row0 capped at cap 0 with calls 0" "$(echo "$r" | cut -f2 | grep -qx -- -1 && echo "$msg" | grep -q 'lane: capped (calls 0, reused 0, errors 0, candidates [0-9]*, cap 0)' && echo true)" "$r"
  check "row0 not stamped" "$([ "$(VER)" = NULL ] && echo true)" "$(VER)"
  g=$(QCOUNT $TEXT "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$D\"}},{\"key\":\"vision_scope_kwd\",\"match\":{\"value\":\"group\"}}]}")
  echo "  group points: $g; candidates N=${N:-?}"
  CTL http://chat-stub:18090/_run > $OUT/stub_state0.json
  CTL -X DELETE http://chat-stub:18090/_run/p3a2-cap0 > $OUT/stub_end0.json; echo "  stub summary: $(jq -c . $OUT/stub_end0.json | cut -c1-300)"
  check "stub: no request in the cap-0 run" "$(jq '(.requests // .count // 0) == 0' $OUT/stub_end0.json)" "$(jq -c . $OUT/stub_end0.json | cut -c1-200)";;
raise)
  [ -n "${N:-}" ] && [ "$N" -gt 0 ] || { echo "  N='${N:-}': nothing to adjudicate, stop"; exit 1; }
  [ -f $BACKUP ] || cp -p $CONF $BACKUP; echo "  backup $BACKUP"
  grep -q "enrichment_vlm_call_cap" $CONF && { echo "  live config already has a cap: stop"; exit 1; }
  sed -i "s/^\(  chat_model: stub\)$/\1\n  enrichment_vlm_call_cap: $N/" $CONF
  diff $BACKUP $CONF
  CTL -X PUT -d '{"mode":"strict","adjudications":[{"decision":"merge"}]}' http://chat-stub:18090/_run/p3a2-cap > $OUT/stub_begin1.json; echo "  stub: $(cat $OUT/stub_begin1.json)"
  echo "$(date -u +%FT%TZ) cap $N, ingestor recreate" >> $OUT/timeline.txt
  recreate_ingestor | tee $OUT/conf_raise.txt
  check "live cap = $N" "$(grep -q "enrichment_vlm_call_cap: $N" $OUT/conf_raise.txt && echo true)" "$(cat $OUT/conf_raise.txt)";;
run1)
  prev=$(cut -f1,2,3 $OUT/row0.txt)
  wait_row "$prev" 1800
  r=$(ROW); echo "$r" > $OUT/row1.txt; msg=$(echo "$r" | cut -f4); cj=$(echo "$r" | cut -f5)
  echo "$(date -u +%FT%TZ) row1 terminal: $msg" >> $OUT/timeline.txt
  echo "  rows for the document: $(ROWS_N); message: $msg"
  check "row1 done (progress 1)" "$(echo "$r" | cut -f2 | grep -qx 1 && echo true)" "$r"
  check "stamped = expected_version" "$(echo "$cj" | jq --arg v "$(VER)" '.expected_version == $v')" "stamp=$(VER) row=$cj"
  check "decisions stored = N ($N)" "$([ "$(DECISIONS)" = "$N" ] && echo true)" "$(DECISIONS)"
  CTL -X DELETE http://chat-stub:18090/_run/p3a2-cap > $OUT/stub_end1.json; echo "  stub summary: $(jq -c . $OUT/stub_end1.json | cut -c1-400)"
  docker exec $STUB sh -c 'cat /transcripts/p3a2-cap.jsonl' > $OUT/stub_transcript1.jsonl 2>/dev/null
  hits=$(jq -s '[.[] | select(.kind == "adjudication" and .hit == true)] | length' $OUT/stub_transcript1.jsonl)
  miss=$(jq -s '[.[] | select(.hit != true)] | length' $OUT/stub_transcript1.jsonl)
  check "stub: N adjudication hits, 0 misses" "$([ "$hits" = "$N" ] && [ "$miss" = 0 ] && echo true)" "hits=$hits misses=$miss"
  g=$(QCOUNT $TEXT "{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$D\"}},{\"key\":\"vision_scope_kwd\",\"match\":{\"value\":\"group\"}}]}")
  echo "  group points after adjudication: $g";;
revert)
  [ -f $BACKUP ] || { echo "  no backup"; exit 1; }
  cp -p $BACKUP $CONF; diff $BACKUP $CONF && echo "  config restored"
  CTL http://chat-stub:18090/_run > $OUT/stub_state_revert.json; echo "  stub state: $(cat $OUT/stub_state_revert.json | cut -c1-200)"
  echo "$(date -u +%FT%TZ) revert, ingestor recreate" >> $OUT/timeline.txt
  recreate_ingestor | tee $OUT/conf_revert.txt
  check "live cap absent, chat_model stub" "$(! grep -q enrichment_vlm_call_cap $OUT/conf_revert.txt && grep -q 'chat_model: stub' $OUT/conf_revert.txt && echo true)" "$(cat $OUT/conf_revert.txt)";;
cleanup)
  J -X DELETE -d "{\"ids\":[\"$KB\"]}" http://127.0.0.1:9380/api/v1/datasets > $OUT/cleanup.json
  echo "  delete: $(jq -c '{code, data}' $OUT/cleanup.json)"; sleep 10
  left=$(QCOUNT $TEXT "{\"must\":[{\"key\":\"kb_id\",\"match\":{\"value\":\"$KB\"}}]}")
  rows=$(echo "select count(*) from task where doc_id='$D';" | MY); dec=$(DECISIONS)
  inv=$(echo "select count(*) from fork_object_inventory where doc_id='$D';" | MY)
  check "cleanup: 0 points, 0 task rows, 0 decisions, 0 inventory" "$([ "$left" = 0 ] && [ "$rows" = 0 ] && [ "$dec" = 0 ] && [ "$inv" = 0 ] && echo true)" "points=$left rows=$rows decisions=$dec inv=$inv"
  echo "delete from api_token where source='p3a2stub';" | MY
  echo "  tokens left: $(echo "select count(*) from api_token where source='p3a2stub';" | MY)";;
*) echo "usage: $0 setup|run0|raise|run1|revert|cleanup"; exit 2;;
esac
echo "== ${1}: $PASS PASS, $FAIL FAIL"
