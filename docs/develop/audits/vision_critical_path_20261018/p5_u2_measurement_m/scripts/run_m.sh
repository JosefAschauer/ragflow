#!/usr/bin/env bash
# run_m.sh — U2 measurement M (lab only): control (four ordinary throwaway documents of load_ids RUNNING, 25 min) then the large
# TCM document f9478b05 re-parsed with the load kept 5 deep (4 RUNNING beside it + 1 queued). One continuous sampler
# stream; phase marks in OUTDIR/phases.tsv. No config change, no recreate.
set -uo pipefail
M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/u2m; . $M/lib.sh
O=$M/out/m-mixed; mkdir -p $O; echo "$DL1 $DL4 $DL5 $DL6 $DL7" > $O/load_ids; LIVE=/home/jo/rf/config_go/service_conf.go-lab.yaml
LG=f9478b05a1cf759d821e6dc2856ab2d4; TCM=415b04a62bad11f1b4cf95d41b044d0b
log() { echo "$(date -u +%FT%TZ) $*" | tee -a $O/timeline.txt; }
mark() { echo -e "$1\t$(date +%s%3N)\t$(date -u +%FT%TZ)" >> $O/phases.tsv; log "mark $1"; }
act=$(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')")
[ "$act" = 0 ] || { log "abort: $act active ingestion tasks"; exit 1; }
sha=$(sha256sum $LIVE | cut -c1-64); log "precheck: 0 active ingestion tasks; config sha256 $sha"
[ "${sha:0:8}" = 88bf101e ] || { log "abort: config sha changed"; exit 1; }
C=ragflow-go-app-ingestor-1; CG=/sys/fs/cgroup/system.slice/docker-$(docker inspect -f '{{.Id}}' $C).scope
log "ingestor started $(docker inspect -f '{{.State.StartedAt}}' $C); pids.events $(tr '\n' ' ' < $CG/pids.events); oom_kill $(awk '$1=="oom_kill"{print $2}' $CG/memory.events); procs $(wc -l < $CG/cgroup.procs); GPU $(nvidia-smi --query-gpu=memory.used --format=csv,noheader)"
rtk proxy docker logs $C 2>&1 | grep '"key": "fork_sidecar"' | head -1 | grep -o -E '"(canonical_parallel|canonical_lookahead_slots|canonical_lookahead_children|index_slots|vision_slots)":[0-9]+' | tr '\n' ' ' > $O/conf_logged.txt
log "startup dump: $(cat $O/conf_logged.txt)"
date -u +%FT%TZ > $O/start.txt; START=$(cat $O/start.txt)
$M/start_samplers.sh $O 86400
nohup $M/watchdog.sh $O - > $O/watchdog.err 2>&1 &
WD=$!
echo 4 > $O/target; nohup $M/keeper.sh $O > $O/keeper.err 2>&1 &
mark control_admit
LQ="'$(sed "s/ /','/g" $O/load_ids)'"
dl=$(( $(date +%s) + 900 )); ok=0
until [ "$(date +%s)" -gt $dl ]; do
  n=$(SQL "select count(*) from ingestion_task where document_id in ($LQ) and status='RUNNING'"); [ "$n" -ge 4 ] && { ok=1; break; }; sleep 10
done
[ $ok = 1 ] || log "DEVIATION: 4 load documents not RUNNING within 900 s"
mark control_start
sleep 1500
mark control_end
[ -e $O/watchdog_stage1 ] && { log "abort: watchdog fired during the control"; touch $O/stop; exit 1; }
A=$(grep control_start $O/phases.tsv | cut -f2); Z=$(grep control_end $O/phases.tsv | cut -f2)
cpk=$(awk -F'\t' -v a=$A -v z=$Z 'NR>1 && $1>=a && $1<=z && $10>m {m=$10} END {print m+0}' $O/mem200.tsv)
log "control non-reclaimable peak $cpk B"
[ "$cpk" -gt 17179869184 ] && { log "abort: control peak above 16 GiB; M fails by construction; large not admitted"; echo 0 > $O/target; touch $O/keeper_stop; exit 1; }
kill $WD 2>/dev/null; nohup $M/watchdog.sh $O $LG > $O/watchdog2.err 2>&1 &
echo 5 > $O/target
r=$(echo "{\"doc_ids\":[\"$LG\"],\"run\":1,\"delete\":true}" | J -X POST --data-binary @- $B/documents/ingest); echo "$r" > $O/ingest_large.json
mark large_admitted; log "large admission: $r"
echo "$r" | grep -q '"code":0' || { log "abort: large admission refused"; echo 0 > $O/target; touch $O/keeper_stop; exit 1; }
deadline=$(( $(date +%s) + 14*3600 )); last=""; oomc=0
while :; do
  st=$(SQL "select status from ingestion_task where document_id='$LG' order by create_time desc limit 1")
  [ "$st" != "$last" ] && log "large status $st" && last=$st
  case $st in COMPLETED|FAILED|STOPPED|CANCELED|CANCELLED) break;; esac
  c=$(rtk proxy docker logs --since $START $C 2>&1 | grep -c -i 'CUDA out of memory'); [ "$c" != "$oomc" ] && log "CUDA OOM lines in ingestor log: $c" && oomc=$c
  [ "$(date +%s)" -gt $deadline ] && { log "deadline"; break; }
  sleep 60
done
mark large_terminal
echo 0 > $O/target; touch $O/keeper_stop
r=$(echo "{\"document_ids\":[\"$(sed "s/ /\\\",\\\"/g" $O/load_ids)\"]}" | J -X POST --data-binary @- $B/datasets/$KB/documents/stop); log "load stop: $r"
dl=$(( $(date +%s) + 900 ))
until [ "$(date +%s)" -gt $dl ]; do
  a=$(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')"); [ "$a" = 0 ] && break; sleep 10
done
mark load_stopped; sleep 20
touch $O/stop; sleep 3; date -u +%FT%TZ > $O/end.txt
ALL="'$LG',$LQ"
SQL "select doc_id,from_page,to_page,progress,create_time,update_time from task where doc_id in ($ALL) and task_type='' order by doc_id,from_page" > $O/ledger.tsv
SQL "select t.document_id,l.component,l.create_time,l.phase,l.event_type,replace(left(l.message,300),'\n',' ') from ingestion_task_log l join ingestion_task t on t.id=l.task_id where t.document_id in ($ALL) and t.create_time >= $(head -1 $O/phases.tsv | cut -f2) - 60000 order by l.create_time" > $O/steps.tsv
SQL "select id,document_id,status,create_time,update_time from ingestion_task where document_id in ($ALL) order by create_time" > $O/tasks.tsv
SQL "select id,chunk_num,token_num,progress,process_duration from document where id in ($ALL)" > $O/documents.tsv
SQL "select id,progress,replace(right(progress_msg,600),char(10),' ') from document where id in ($ALL)" > $O/document_msgs.tsv
rtk proxy docker logs --since $START $C > $O/ingestor-full.txt 2>&1
grep -E 'large-source|look-ahead|lookahead|warn|error|panic|traceback|byte drift|out of memory|cuda' -i $O/ingestor-full.txt | cut -c1-600 > $O/ingestor-filtered.txt
log "pids.events $(tr '\n' ' ' < $CG/pids.events); oom_kill $(awk '$1=="oom_kill"{print $2}' $CG/memory.events)"
log "done: large $st"
