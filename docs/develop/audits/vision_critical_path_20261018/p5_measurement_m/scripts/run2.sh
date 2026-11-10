#!/usr/bin/env bash
# run.sh STATE K C alone|loaded — one state of measurement M (lab only).
set -uo pipefail
M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/m
. $M/lib.sh
S=$1; K=$2; C=$3; LOAD=$4; O=$M/out/$S; mkdir -p $O; LIVE=/home/jo/rf/config_go/service_conf.go-lab.yaml
log() { echo "$(date -u +%FT%TZ) $*" | tee -a $O/timeline.txt; }
act=$(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')")
[ "$act" = 0 ] || { log "abort: $act active ingestion tasks"; SQL "select id,document_id,status from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')" | tee -a $O/timeline.txt; exit 1; }
python3 -I $M/setconf.py $M/service_conf.orig.yaml $LIVE $K $C
grep -n "canonical_" $LIVE > $O/conf_lines.txt; log "config K=$K C=$C: $(tr '\n' ' ' < $O/conf_lines.txt)"
cd /home/jo/rf/ragflow_go && timeout 300 docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --force-recreate --no-deps ingestor > $O/recreate.txt 2>&1; log "recreate rc=$?"
for i in $(seq 1 60); do rtk proxy docker logs ragflow-go-app-ingestor-1 2>&1 | grep -q '"key": "fork_sidecar"' && break; sleep 2; done
sleep 10
rtk proxy docker logs ragflow-go-app-ingestor-1 2>&1 | grep '"key": "fork_sidecar"' | head -1 | grep -o -E '"(canonical_parallel|canonical_lookahead_slots|index_slots|vision_slots)":[0-9]+' | tr '\n' ' ' > $O/conf_logged.txt
log "logged: $(cat $O/conf_logged.txt)"
START=$(date -u +%FT%TZ); echo $START > $O/start.txt
nohup timeout 14400 $M/sampler2.sh $O 14400 > $O/sampler.err 2>&1 &
sleep 6
if [ "$LOAD" = loaded ]; then IDS="\"$DMAIN\",\"$DO1\",\"$DO2\",\"$DO3\",\"$DO4\""; else IDS="\"$DMAIN\""; fi
echo "{\"doc_ids\":[$IDS],\"run\":1,\"delete\":true}" | J -X POST --data-binary @- $B/documents/ingest > $O/ingest.json; log "admitted: $(cat $O/ingest.json)"
DOCS=$(echo $IDS | tr -d '"'); INQ="'$(echo $DOCS | sed "s/,/','/g")'"
deadline=$(( $(date +%s) + 13800 )); last=""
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
rtk proxy docker logs --since $START ragflow-go-app-ingestor-1 > $O/ingestor-log-full.txt 2>&1
grep -E 'look-ahead|lookahead|warn|error|panic|traceback|byte drift' -i $O/ingestor-log-full.txt | cut -c1-600 > $O/ingestor-log-filtered.txt
timeout 20 docker exec ragflow-go-app-ingestor-1 sh -c 'ls -la /tmp /tmp/docling 2>&1; df -k /tmp' > $O/tmp_after.txt
log "done $st"
