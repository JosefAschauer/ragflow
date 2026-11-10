#!/usr/bin/env bash
# run3.sh STATE alone|staggered|loaded — one state of measurement M2 at K=2, C=1, B=5 (lab only).
# staggered: admit the four load documents, wait until all four RUNNING and a look-ahead is in flight
# (children_gpu > 4 running fork documents in two consecutive 1 s samples), then admit the measured document.
set -uo pipefail
M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/m2
. $M/lib.sh
S=$1; MODE=$2; O=$M/out/$S; mkdir -p $O; LIVE=/home/jo/rf/config_go/service_conf.go-lab.yaml
log() { echo "$(date -u +%FT%TZ) $*" | tee -a $O/timeline.txt; }
act=$(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')")
[ "$act" = 0 ] || { log "abort: $act active ingestion tasks"; SQL "select id,document_id,status from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')" | tee -a $O/timeline.txt; exit 1; }
log "precheck: 0 active ingestion tasks"
python3 -I $M/setconf2.py $M/service_conf.orig.yaml $LIVE 2 1 5
grep -n "canonical_" $LIVE > $O/conf_lines.txt; log "config: $(tr '\n' ' ' < $O/conf_lines.txt) mode $(stat -c %a $LIVE)"
cd /home/jo/rf/ragflow_go && timeout 300 docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --force-recreate --no-deps ingestor > $O/recreate.txt 2>&1; log "recreate rc=$?"
for i in $(seq 1 60); do rtk proxy docker logs ragflow-go-app-ingestor-1 2>&1 | grep -q '"key": "fork_sidecar"' && break; sleep 2; done
sleep 10
rtk proxy docker logs ragflow-go-app-ingestor-1 2>&1 | grep '"key": "fork_sidecar"' | head -1 | grep -o -E '"(canonical_parallel|canonical_lookahead_slots|canonical_lookahead_children|index_slots|vision_slots)":[0-9]+' | tr '\n' ' ' > $O/conf_logged.txt
log "logged: $(cat $O/conf_logged.txt)"
START=$(date -u +%FT%TZ); echo $START > $O/start.txt
nohup timeout 14400 $M/sampler2.sh $O 14400 > $O/sampler.err 2>&1 &
nohup timeout 14400 $M/sampler1s.sh $O 14400 > $O/sampler1s.err 2>&1 &
nohup timeout 14400 $M/watchdog3.sh $O > $O/watchdog.err 2>&1 &
log "samplers + watchdog (GPU > 23500 MiB, 1 s) armed"
sleep 6
ALL="\"$DMAIN\",\"$DO1\",\"$DO2\",\"$DO3\",\"$DO4\""; LOADIDS="\"$DO1\",\"$DO2\",\"$DO3\",\"$DO4\""
admit() { echo "{\"doc_ids\":[$1],\"run\":1,\"delete\":true}" | J -X POST --data-binary @- $B/documents/ingest > $O/ingest_$2.json; log "admitted $2 [$1]: $(cat $O/ingest_$2.json)"; }
case $MODE in
  alone) IDS="\"$DMAIN\""; admit "$IDS" main;;
  loaded) IDS="$ALL"; admit "$IDS" all;;
  staggered) IDS="$ALL"; admit "$LOADIDS" load4
    LQ="'$DO1','$DO2','$DO3','$DO4'"; ok=0; hits=0; lastts=""
    dl=$(( $(date +%s) + 900 ))
    until [ "$(date +%s)" -gt $dl ]; do
      nr=$(SQL "select count(*) from ingestion_task where document_id in ($LQ) and status='RUNNING'")
      l=$(tail -1 $O/samples1s.tsv); ts=$(echo "$l" | cut -f1); n=$(echo "$l" | cut -f5)
      if [ "$nr" = 4 ] && [ "$ts" != "$lastts" ] && [ "${n:-0}" -gt 4 ] 2>/dev/null; then hits=$((hits+1)); log "look-ahead sample: $l (running 4, hit $hits)"; else [ "$ts" != "$lastts" ] && hits=0; fi
      lastts=$ts
      [ $hits -ge 2 ] && { ok=1; break; }
      sleep 1
    done
    [ $ok = 1 ] || log "DEVIATION: no look-ahead detected within 900 s; admitting the fifth anyway"
    admit "\"$DMAIN\"" main;;
esac
DOCS=$(echo $IDS | tr -d '"'); INQ="'$(echo $DOCS | sed "s/,/','/g")'"
deadline=$(( $(date +%s) + 13000 )); last=""
while :; do
  st=$(SQL "select group_concat(status order by document_id) from ingestion_task where document_id in ($INQ)")
  [ "$st" != "$last" ] && log "status $st" && last=$st
  echo "$st" | grep -q -E 'CREATED|SCHEDULED|RUNNING|STOPPING' || break
  [ "$(date +%s)" -gt "$deadline" ] && log "deadline" && break
  sleep 15
done
touch $O/stop; sleep 7; END=$(date -u +%FT%TZ); echo $END > $O/end.txt
SQL "select doc_id,from_page,to_page,progress,create_time,update_time,update_date from task where doc_id in ($INQ) and task_type='' order by doc_id,from_page" > $O/ledger.tsv
SQL "select t.document_id,l.component,l.create_time,l.phase,l.event_type,replace(left(l.message,200),'\n',' ') from ingestion_task_log l join ingestion_task t on t.id=l.task_id where t.document_id in ($INQ) and l.pipeline_log_id=t.pipeline_log_id order by l.create_time" > $O/steps.tsv
SQL "select id,document_id,status,create_time,update_time from ingestion_task where document_id in ($INQ)" > $O/tasks.tsv
SQL "select id,chunk_num,token_num,progress,process_duration from document where id in ($INQ)" > $O/documents.tsv
SQL "select id,progress,replace(right(progress_msg,400),char(10),' ') from document where id in ($INQ)" > $O/document_msgs.tsv
rtk proxy docker logs --since $START ragflow-go-app-ingestor-1 > $O/ingestor-log-full.txt 2>&1
grep -E 'look-ahead|lookahead|warn|error|panic|traceback|byte drift|out of memory|cuda' -i $O/ingestor-log-full.txt | cut -c1-600 > $O/ingestor-log-filtered.txt
timeout 20 docker exec ragflow-go-app-ingestor-1 sh -c 'ls -la /tmp /tmp/docling 2>&1; df -k /tmp' > $O/tmp_after.txt
log "done $st"
