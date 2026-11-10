#!/usr/bin/env bash
# keeper.sh OUTDIR — keeps the throwaway load documents listed in OUTDIR/load_ids (in admission order) at the depth in OUTDIR/target (active = latest
# ingestion_task CREATED/SCHEDULED/RUNNING/STOPPING): below it, admits the idle document that has been idle longest
# (POST /documents/ingest run 1, delete true). Polls every 10 s; logs to OUTDIR/keeper.tsv and OUTDIR/timeline.txt.
# Ends at OUTDIR/stop or OUTDIR/keeper_stop.
O=$1; M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/u2m; . $M/lib.sh
LOAD="$(cat $O/load_ids)"; INQ="'$(echo $LOAD | sed "s/ /','/g")'"
declare -A last; for d in $LOAD; do last[$d]=0; done
[ -f $O/keeper.tsv ] || echo -e "ts\ttarget\tactive\trunning\tstatuses" > $O/keeper.tsv
while [ ! -e $O/stop ] && [ ! -e $O/keeper_stop ]; do
  tgt=$(cat $O/target 2>/dev/null || echo 0)
  rows=$(SQL "select t.document_id,t.status from ingestion_task t join (select document_id,max(create_time) c from ingestion_task where document_id in ($INQ) group by document_id) m on m.document_id=t.document_id and m.c=t.create_time")
  declare -A st=(); for d in $LOAD; do st[$d]=NONE; done
  while read -r d s; do [ -n "$d" ] && st[$d]=$s; done <<< "$rows"
  act=0; run=0; idle=""
  for d in $LOAD; do case ${st[$d]} in CREATED|SCHEDULED|RUNNING|STOPPING) act=$((act+1));; *) idle="$idle $d";; esac; [ "${st[$d]}" = RUNNING ] && run=$((run+1)); done
  echo -e "$(date -u +%FT%TZ)\t$tgt\t$act\t$run\t$(for d in $LOAD; do echo -n "${d:0:8}=${st[$d]} "; done)" >> $O/keeper.tsv
  if [ "$act" -lt "$tgt" ]; then
    now=$(date +%s); pick=""; best=$((now+1))
    for d in $idle; do [ $((now - ${last[$d]})) -ge 20 ] && [ ${last[$d]} -lt $best ] && { best=${last[$d]}; pick=$d; }; done
    if [ -n "$pick" ]; then
      [ "${st[$pick]}" = FAILED ] && echo "$(date -u +%FT%TZ) keeper: load ${pick:0:8} was FAILED before this re-admission" >> $O/timeline.txt
      r=$(echo "{\"doc_ids\":[\"$pick\"],\"run\":1,\"delete\":true}" | J -X POST --data-binary @- $B/documents/ingest)
      last[$pick]=$(date +%s)
      echo "$(date -u +%FT%TZ) keeper: admitted ${pick:0:8} (was ${st[$pick]}, active $act < $tgt): $r" >> $O/timeline.txt
      continue
    fi
  fi
  sleep 10
done
