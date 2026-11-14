#!/usr/bin/env bash
# driver.sh [--preflight-only] — the P5 U2 exclusive large re-parse queue (lab only; design
# p5_u2_exclusive_large_design.md sections 5, E5, E6; operator go 2026-11-11). Replaces M's run_m.sh: no load, no keeper.
# For each document in order, one at a time:
#   preflight (0 active ingestion_task, 0 typed task rows other than visual_graph_due with 0 <= progress < 1, 0 sidecar
#   children in the ingestor cgroup, no --fork-abstain process; polled every 60 s, at most 6 h, never admits over
#   activity) -> fresh OUTDIR -> samplers + watchdog -> POST /documents/ingest {run 1, delete true} -> wait for the
#   parse task's terminal state (at most 20 h; past it the document is stopped) -> wait for this run's
#   artifact_enrichment row to be terminal (progress 1 or -1; a row must appear within 10 min, terminal within 8 h)
#   -> stop samplers -> collect -> analyze_u2m.py + summarize_window.py -> gates.py -> result.json.
# A RED verdict (or any failure state) stops the queue: no further admission, the reason in status.txt.
# Never restarts a container, never edits config, touches only the four documents below.
set -u
. "$(dirname "$(readlink -f "$0")")/lib.sh"
QUEUE=(
  "1 99569ec47e0911f1acc2755379fdd7ca $TCM"
  "2 c804462fa9da19bbc863ab4f3c847288 $TCM"
  "3 a6b6a296b2a511f181271de208d4ec14 $PSY"
)
# Restart after a RED: QUEUE_ONLY="2 3" runs only those entries; ATTEMPT=N (> 1) suffixes OUTDIR and verdict tag.
QUEUE_ONLY=${QUEUE_ONLY:-}
ATTEMPT=${ATTEMPT:-1}
PREFLIGHT_MAX=360      # polls of 60 s = 6 h
ROW_MAX=600            # s for the admission to create this run's ingestion_task row
PARSE_MAX=72000        # s = 20 h (prediction 9.6 h for the largest)
ENRICH_APPEAR_MAX=600  # s after the parse terminal for this run's enrichment row to appear
ENRICH_MAX=28800       # s = 8 h (f9478b05's took 1.5 h)
SAMPLER_MAX=122400     # s = 34 h, above every bound combined
QT=$EV/queue_timeline.txt
log() { echo "$(date -u +%FT%TZ) $*" >> $QT; [ -n "${O:-}" ] && echo "$(date -u +%FT%TZ) $*" >> $O/timeline.txt; }
status() {
  { echo "updated $(date -u +%FT%TZ)"; echo "driver_pid $$"; echo "current ${CUR:-none}"; echo "outdir ${O:-}"
    echo "state $1"; echo "detail ${2:-}"; echo "verdicts:"; cat $EV/verdicts.txt 2>/dev/null; } > $EV/status.txt.tmp
  mv $EV/status.txt.tmp $EV/status.txt
}
halt() { log "QUEUE STOPPED: $1"; status "STOPPED_RED" "$1"; exit 1; }

CG=$(cgroup_dir) || { echo "no ingestor container"; exit 1; }
if [ "${1:-}" = --preflight-only ]; then preflight $CG; echo "preflight rc=$?"; exit 0; fi

# one driver at a time
if [ -f $EV/driver.pid ]; then
  op=$(cat $EV/driver.pid); case "$(ps -p "$op" -o args= 2>/dev/null)" in *driver.sh*) echo "driver $op already running"; exit 1;; esac
fi
echo $$ > $EV/driver.pid
log "driver start pid $$; only '${QUEUE_ONLY:-all}' attempt $ATTEMPT; queue: $(for q in "${QUEUE[@]}"; do echo -n "${q#* } | "; done)"

stop_doc() { # DOC DS reason: the one stop this driver issues (deadline); retried every 1 s, at most 300 times
  local r i; for i in $(seq 1 300); do
    r=$(AJ POST /datasets/$2/documents/stop "{\"document_ids\":[\"$1\"]}" 2>&1)
    log "stop $1 ($3) attempt $i: $(printf '%s' "$r" | head -c 300)"
    case "$r" in *'"code":0'*) return 0;; esac; sleep 1
  done; return 1
}

for q in "${QUEUE[@]}"; do
  read -r N DOC DS <<< "$q"
  if [ -n "$QUEUE_ONLY" ]; then case " $QUEUE_ONLY " in *" $N "*) ;; *) continue;; esac; fi
  CUR=$DOC; O=""
  SHORT=${DOC:0:8}
  # sanity: the document is in this dataset, and nothing else is touched
  kb=$(SQL "select kb_id from document where id='$DOC'")
  [ "$kb" = "$DS" ] || halt "$SHORT: document kb_id '$kb' is not dataset $DS"
  status PREFLIGHT "$SHORT: waiting for an idle ingestor"
  ok=0; last=""
  for i in $(seq 1 $PREFLIGHT_MAX); do
    [ -d $CG ] || halt "$SHORT: ingestor cgroup $CG vanished (container recreated) before admission"
    pf=$(preflight $CG) && { ok=1; break; }
    [ "$pf" != "$last" ] && log "$SHORT preflight not clean, waiting: $pf"; last=$pf
    status PREFLIGHT "$SHORT: not clean ($pf), poll $i of $PREFLIGHT_MAX"
    sleep 60
  done
  [ $ok = 1 ] || halt "$SHORT: preflight not clean within 6 h: $pf"
  O=$EV/r${N}_${SHORT}; TAG=r$N
  [ "$ATTEMPT" != 1 ] && { O=${O}_a$ATTEMPT; TAG=r${N}a$ATTEMPT; }
  [ -e $O ] && halt "$SHORT: OUTDIR $O already exists (a fresh OUTDIR per document)"
  mkdir -p $O
  log "$SHORT preflight clean: $pf"
  CID=$(timeout 20 docker inspect -f '{{.Id}}' $C); OOM0=$(oom_kill $CG)
  SRC=$(SQL "select size from document where id='$DOC'")
  { echo "DOC=$DOC"; echo "DS=$DS"; echo "SRC=$SRC"; echo "CID_BEFORE=$CID"; echo "OOM_BEFORE=$OOM0"; } > $O/meta.env
  log "$SHORT ingestor started $(timeout 20 docker inspect -f '{{.State.StartedAt}}' $C); memory.events $(tr '\n' ' ' < $CG/memory.events); GPU $(timeout 5 nvidia-smi --query-gpu=memory.used --format=csv,noheader)"
  bash $S/start_samplers.sh $O $CG $SAMPLER_MAX
  nohup bash $S/watchdog.sh $O $DOC $DS $CG > $O/watchdog.err 2>&1 &
  echo $! > $O/watchdog_pid
  for i in $(seq 1 30); do [ -s $O/mem200.tsv ] && [ -s $O/samples1s.tsv ] && break; sleep 1; done
  # admission
  ADMIT_MS=$(date +%s%3N); ADMIT_ISO=$(date -u -d @$((ADMIT_MS/1000)) +%FT%TZ); echo "ADMIT_MS=$ADMIT_MS" >> $O/meta.env
  status ADMITTING "$SHORT"
  r=$(AJ POST /documents/ingest "{\"doc_ids\":[\"$DOC\"],\"run\":1,\"delete\":true}" 2>&1); echo "$r" > $O/ingest.json
  log "$SHORT admission (run 1, delete true): $(head -c 300 $O/ingest.json)"
  case "$r" in *'"code":0'*) ;; *) touch $O/stop; halt "$SHORT: admission refused: $(head -c 200 $O/ingest.json)";; esac
  # parse
  T0=$(date +%s); st=""; gate_seen=0; running_seen=0; dberr=0; oth_max=0; TID=""
  while :; do
    now=$(date +%s)
    [ -d $CG ] || { touch $O/stop; halt "$SHORT: ingestor cgroup vanished during the parse (container recreated)"; }
    row=$(SQL "select id,status,create_time from ingestion_task where document_id='$DOC' order by create_time desc limit 1")
    if [ -z "$row" ]; then dberr=$((dberr+1)); [ $dberr -ge 30 ] && { touch $O/stop; halt "$SHORT: 30 consecutive empty task reads"; }
    else
      dberr=0; read -r TID st ct <<< "$row"
      if [ "$ct" -lt "$ADMIT_MS" ] 2>/dev/null; then
        st="OLD"; [ $((now - T0)) -gt $ROW_MAX ] && { touch $O/stop; halt "$SHORT: no ingestion_task row of this run within $ROW_MAX s"; }
      fi
    fi
    [ "$st" = RUNNING ] && [ $running_seen = 0 ] && { running_seen=1; log "$SHORT RUNNING (task $TID)"; }
    if [ $gate_seen = 0 ] && [ "$st" != OLD ]; then
      gl=$(timeout 120 docker logs --since $ADMIT_ISO $C 2>&1 | grep 'large source waits for the large-source gate' | grep -m1 "$DOC")
      [ -n "$gl" ] && { gate_seen=1; log "$SHORT gate line: $(echo "$gl" | cut -c1-300)"; }
    fi
    oth=$(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING') and document_id<>'$DOC'")
    if [ -n "$oth" ] && [ "$oth" != 0 ]; then
      [ "$oth" -gt "$oth_max" ] && oth_max=$oth
      SQL "select now(3), t.document_id, t.status, d.size from ingestion_task t join document d on d.id=t.document_id where t.status in ('CREATED','SCHEDULED','RUNNING','STOPPING') and t.document_id<>'$DOC'" >> $O/others.tsv
    fi
    status PARSE "$SHORT task ${st:-?} since $(( (now - T0) / 60 )) min; gate line $gate_seen; others active $oth; watchdog $(ls $O | grep -E '^watchdog_(stage2|stop_failed)$' | tr '\n' ' ')"
    case "$st" in COMPLETED|FAILED|STOPPED|CANCELED|CANCELLED) break;; esac
    if [ $((now - T0)) -gt $PARSE_MAX ]; then
      log "$SHORT parse deadline $PARSE_MAX s passed (status $st): stopping the document"
      stop_doc $DOC $DS deadline || log "$SHORT deadline stop failed"
      touch $O/stop $O/watchdog_off; echo "STATUS=DEADLINE_$st" >> $O/meta.env; halt "$SHORT: parse not terminal within $PARSE_MAX s"
    fi
    sleep 30
  done
  TERMINAL_MS=$(date +%s%3N); touch $O/watchdog_off
  echo "STATUS=$st" >> $O/meta.env; echo "TERMINAL_MS=$TERMINAL_MS" >> $O/meta.env
  SQL "select id,document_id,status,create_time,update_time from ingestion_task where document_id='$DOC' order by create_time" > $O/tasks.tsv
  log "$SHORT parse terminal: $st ($(cut -f3-5 $O/tasks.tsv | tr '\t\n' '  '))"
  # enrichment of this run
  ENRICH=skipped; EEND=$TERMINAL_MS
  if [ "$st" = COMPLETED ]; then
    T1=$(date +%s); ENRICH=none
    while :; do
      now=$(date +%s)
      [ -d $CG ] || { ENRICH=cgroup_vanished; break; }
      er=$(SQL "select id,progress,create_time from task where doc_id='$DOC' and task_type='artifact_enrichment' and create_time>=$ADMIT_MS")
      if [ -z "$er" ]; then
        [ $((now - T1)) -gt $ENRICH_APPEAR_MAX ] && { ENRICH=none; log "$SHORT no enrichment row of this run within $ENRICH_APPEAR_MAX s"; break; }
      else
        open=$(SQL "select count(*) from task where doc_id='$DOC' and task_type='artifact_enrichment' and progress>=0 and progress<1")
        [ "$open" = 0 ] && { ENRICH=terminal; break; }
        [ $((now - T1)) -gt $ENRICH_MAX ] && { ENRICH=timeout; log "$SHORT enrichment not terminal within $ENRICH_MAX s: $er"; break; }
      fi
      status ENRICHMENT "$SHORT enrichment ${er:-not yet created} since $(( (now - T1) / 60 )) min"
      sleep 60
    done
    EEND=$(date +%s%3N)
    SQL "select id,progress,create_time,update_time,retry_count,replace(left(progress_msg,300),char(10),' '),chunk_ids from task where doc_id='$DOC' and task_type='artifact_enrichment' order by create_time" > $O/enrichment.tsv
    log "$SHORT enrichment: $ENRICH ($(cut -f1-4 $O/enrichment.tsv | tr '\t\n' '  '))"
  fi
  echo "ENRICH=$ENRICH" >> $O/meta.env; echo "ENRICH_END_MS=$EEND" >> $O/meta.env
  echo "ENRICH_ROWS=$(cut -f1,2 $O/enrichment.tsv 2>/dev/null | tr '\t\n' ': ')" >> $O/meta.env
  # stop samplers and collect
  status COLLECTING "$SHORT"
  touch $O/stop
  for i in $(seq 1 30); do alive=0; for p in $(cat $O/sampler_pids) $(cat $O/watchdog_pid); do ps -p $p > /dev/null 2>&1 && alive=1; done; [ $alive = 0 ] && break; sleep 1; done
  CID2=$(timeout 20 docker inspect -f '{{.Id}}' $C); OOM1=$(oom_kill $CG 2>/dev/null)
  wdv=none; [ -e $O/watchdog_stage2 ] && wdv=stage2_stopped; [ -e $O/watchdog_stop_failed ] && wdv=stage2_stop_failed
  timeout 300 docker logs --since $ADMIT_ISO $C > $O/ingestor-full.txt 2>&1
  timeout 300 docker logs --since $ADMIT_ISO $A > $O/api-full.txt 2>&1
  li=$(grep -c -i -E 'byte drift|traceback|panic' $O/ingestor-full.txt); la=$(grep -c -i -E 'byte drift|traceback|panic' $O/api-full.txt)
  grep -i -E 'byte drift|traceback|panic' $O/ingestor-full.txt $O/api-full.txt | cut -c1-600 > $O/logscan_hits.txt
  grep -E 'large-source|fork admission|look-ahead|lookahead|warn|error|panic|traceback|byte drift|out of memory|cuda' -i $O/ingestor-full.txt | cut -c1-600 > $O/ingestor-filtered.txt
  { echo "CID_AFTER=$CID2"; echo "OOM_AFTER=$OOM1"; echo "WATCHDOG=$wdv"; echo "LOGSCAN_INGESTOR=$li"; echo "LOGSCAN_API=$la"
    echo "CUDA_OOM=$(grep -c -i 'CUDA out of memory' $O/ingestor-full.txt)"
    echo "CHILD_WAIT_LINES=$(grep -c 'fork admission: child waits' $O/ingestor-full.txt)"
    echo "DRAIN_LINES=$(grep -c 'fork admission: no progress' $O/ingestor-full.txt)"
    for k in 'cold child runs alone' 'child admitted' 'child reaped' 'child refused' 'released a waiter' 'signal unreadable' 'does not fit alone'; do
      echo "ADM_$(echo $k | tr ' a-z' '_A-Z')=$(grep -c "fork admission: $k" $O/ingestor-full.txt)"; done
    echo "OTHER_ACTIVE_MAX=$oth_max"; echo "MEMORY_EVENTS_AFTER=$(tr '\n' ' ' < $CG/memory.events 2>/dev/null)"; } >> $O/meta.env
  SQL "select doc_id,from_page,to_page,progress,create_time,update_time from task where doc_id='$DOC' and task_type='' order by from_page" > $O/ledger.tsv
  SQL "select t.document_id,l.component,l.create_time,l.phase,l.event_type,replace(left(l.message,300),'\n',' ') from ingestion_task_log l join ingestion_task t on t.id=l.task_id where t.document_id='$DOC' and l.create_time>=$ADMIT_MS-1000 order by l.create_time" > $O/steps.tsv
  SQL "select id,chunk_num,token_num,progress,process_duration from document where id='$DOC'" > $O/documents.tsv
  SQL "select id,progress,replace(right(progress_msg,600),char(10),' ') from document where id='$DOC'" > $O/document_msgs.tsv
  python3 -I -B $S/analyze_u2m.py $O $DOC $SRC > $O/analysis.json 2> $O/analysis.err
  [ "$EEND" -gt "$TERMINAL_MS" ] && python3 -I -B $S/summarize_window.py $O $TERMINAL_MS $EEND > $O/enrich_window.json 2> $O/enrich_window.err
  v=$(python3 -I -B $S/gates.py $O 2> $O/gates.err) || v="RED gates.py failed: $(head -c 300 $O/gates.err)"
  echo "$TAG $SHORT $(date -u +%FT%TZ) $v" >> $EV/verdicts.txt
  log "$SHORT verdict: $v"
  case "$v" in GREEN*) ;; *) halt "$SHORT: $v";; esac
done
CUR=none; O=""
log "queue done: all four GREEN"; status QUEUE_DONE "all four documents GREEN"
