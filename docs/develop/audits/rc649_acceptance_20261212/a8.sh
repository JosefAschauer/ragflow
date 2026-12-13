#!/usr/bin/env bash
# A8 (design §4, U6) per a6_a8_scenario.md: new document d5 in W; two clean calibration parses (positive controls);
# a bounded sweep of stop offsets; each attempt classified by its runTask path. Run after a6.sh.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
ING=ragflow-go-app-ingestor-1; API=ragflow-go-app-api-1
P=$O/a8; mkdir -p "$P"; R=$P/result.txt
now() { date -u +%Y-%m-%dT%H:%M:%S.%3NZ; }
log() { echo "$*" | tee -a "$R"; }
die() { log "ABORT: $*"; exit 1; }
row() { SQL "SELECT state,claim_attempts,(SELECT COUNT(*) FROM knowledge_compile_docs_backlog b WHERE b.dataset_id=d.dataset_id),(SELECT COUNT(*) FROM knowledge_compile_docs_inflight i WHERE i.dataset_id=d.dataset_id) FROM knowledge_compile_docs d WHERE dataset_id='$KB_W'" | tail -1 | tr '\t' ' '; }
active() { SQL "SELECT COUNT(*) FROM ingestion_task WHERE status IN ('CREATED','SCHEDULED','RUNNING','STOPPING')" | tail -1; }
settle() { sleep 2; s_() { [ "$(row)" = "completed 0 0 0" ]; }; waitfor 240 s_ || die "W did not settle: $(row)"; }
task() { SQL "SELECT id,status FROM ingestion_task WHERE document_id='$DOC_D5' ORDER BY create_time DESC LIMIT 1" | tail -1; }
# run <X|none>: parse request, then (unless none) sleep X s and a stop request, all inside the api container
run() { { _tok; } | timeout 120 docker exec -i $API sh -c "read -r T
  t0=\$(date -u +%s.%N); curl -sS -m 60 -X POST -H \"Authorization: \$T\" -H 'Content-Type: application/json' -d '{\"document_ids\":[\"$DOC_D5\"]}' '$B/datasets/$KB_W/chunks' -o /tmp/a8p.json
  t1=\$(date -u +%s.%N); echo \"parse t0=\$t0 t1=\$t1 \$(cat /tmp/a8p.json)\"
  if [ '$1' != none ]; then sleep $1; t2=\$(date -u +%s.%N)
    curl -sS -m 60 -X POST -H \"Authorization: \$T\" -H 'Content-Type: application/json' -d '{\"document_ids\":[\"$DOC_D5\"]}' '$B/datasets/$KB_W/documents/stop' -o /tmp/a8s.json
    t3=\$(date -u +%s.%N); echo \"stop t2=\$t2 t3=\$t3 \$(cat /tmp/a8s.json)\"; fi"; }
# attempt <label> <X|none>: one run, wait terminal, classify
attempt() { local A=$(now); sleep 0.01; local out; out=$(run "$2"); log "[$1] start $A X=$2"; log "  $out"
  t_() { case "$(task | cut -f2)" in COMPLETED|STOPPED|FAILED) return 0;; esac; return 1; }
  waitfor 120 t_ || die "[$1] task not terminal: $(task)"
  sleep 3; settle
  local tid st; tid=$(task | cut -f1); st=$(task | cut -f2)
  local L; L=$(timeout 30 docker logs --since "$A" $ING 2>&1 | grep -a "Task $tid")
  local pub; pub=$(timeout 30 docker logs --since "$A" $ING 2>&1 | grep -a "published backlog entry" | grep -a "$DOC_D5" | grep -ac '"doc_completed"')
  local clm; clm=$(ilog "$A" | grep -a "claimed dataset batch" | grep -a "$DOC_D5" | grep -ac "doc_completed")
  local cr; cr=$(curl -s -X POST http://172.20.0.2:6333/collections/chunks_ragflow_18ae692a25c011f0b40b0242ac140007_$KB_W/points/count -H 'Content-Type: application/json' -d "{\"exact\":true,\"filter\":{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$DOC_D5\"}},{\"key\":\"compile_kwd\",\"match\":{\"value\":\"wiki\"}}]}}" | python3 -I -c 'import json,sys;print(json.load(sys.stdin)["result"]["count"])')
  local path=other
  if echo "$L" | grep -aq "Task $tid completed"; then
    if [ "$st" = STOPPED ]; then [ "$cr" -gt 0 ] && path=U6 || path=settle_nocompile; else path=done; fi; fi
  echo "$L" | grep -aqE "Task $tid cancelled" && path=cancel
  echo "$L" | grep -aq "cancelled during pipeline" && path=cancel
  echo "$L" | grep -aq "update status failed" && path=nack
  local runlog; runlog=$(SQL "SELECT operation_status, run_count, LEFT(REPLACE(progress_msg,'\n',' '),60) FROM pipeline_operation_log WHERE document_id='$DOC_D5' ORDER BY update_time DESC LIMIT 1" 2>/dev/null | tail -1 | tr '\t' ' ')
  # elapsed: the "completed" line minus the parse request's return (t1); empty without a completed line
  local ct; ct=$(echo "$L" | grep -a "Task $tid completed" | head -1 | cut -c1-23)
  local el=""; [ -n "$ct" ] && el=$(python3 -I -c "import datetime,re,sys;t1=float(re.search(r't1=([0-9.]+)',sys.argv[2]).group(1));print(round(datetime.datetime.strptime(sys.argv[1],'%Y-%m-%d %H:%M:%S.%f').replace(tzinfo=datetime.timezone.utc).timestamp()-t1,3))" "$ct" "$out")
  echo "$el" > "$P/last_el"
  local v=FAIL
  case $path in U6|cancel|nack|settle_nocompile) [ "$pub" = 0 ] && [ "$clm" = 0 ] && v=PASS;; done) [ "$pub" = 1 ] && v=PASS;; esac
  log "  task $tid status=$st path=$path doc_completed_published=$pub claimed=$clm compiled_rows=$cr runlog=[$runlog] elapsed=$el -> $v"
  echo "$L" | cut -c1-160 | sed 's/^/    /' >> "$R"
  echo "$path" > "$P/last_path"; }

T0=$(now); echo "$T0" > "$P/t0.txt"; log "a8 start $T0"
[ "$(active)" = 0 ] || die "active ingestion tasks"
[ "$(row)" = "completed 0 0 0" ] || die "W not idle: $(row)"
STUB begin rc649a8 "$(cat "$D/stub_script_v2.json")" | tee -a "$R"
# upload d5
if [ -z "${DOC_D5:-}" ]; then
  { cat /home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/smoke_wiki/kestrel.txt; printf '\nThis is copy 5 of the Kestrel note.\n'; } > "$D/kestrel_d5.txt"
  { _tok; cat "$D/kestrel_d5.txt"; } | timeout 60 docker exec -i $API sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=kestrel_d5.txt' '$B/datasets/$KB_W/documents'" > "$P/upload_d5.json"
  DOC_D5=$(J "$P/upload_d5.json" "d['data'][0]['id']"); echo "DOC_D5=$DOC_D5" >> "$O/ids.env"; log "DOC_D5=$DOC_D5"
fi
# 1. calibration (positive controls)
attempt cal1 none; C1=$(cat "$P/last_el"); attempt cal2 none; C2=$(cat "$P/last_el")
log "calibration: request return -> completed line: $C1 s, $C2 s"
[ -n "$C1" ] && [ -n "$C2" ] || die "calibration incomplete"
CAL=$(python3 -I -c "import sys;print(min(float(a) for a in sys.argv[1:]))" "$C1" "$C2")
# 2. sweep: the last 700 ms before the completed line, 100 ms steps; then 4 repeats around the first U6 hit
HIT=""; n=0
for k in 7 6 5 4 3 2 1 0; do
  X=$(python3 -I -c "print(max(0,round($CAL-$k*0.1,2)))"); n=$((n+1)); attempt sw$n "$X"
  [ "$(cat "$P/last_path")" = U6 ] && [ -z "$HIT" ] && HIT=$X
done
if [ -n "$HIT" ]; then for j in 1 2 3 4; do n=$((n+1)); attempt sw$n "$HIT"; done; fi
log "U6 hits: $(grep -c 'path=U6' "$R"), cancel: $(grep -c 'path=cancel' "$R"), done: $(grep -c 'path=done' "$R"), nack: $(grep -c 'path=nack' "$R"), settle_nocompile: $(grep -c 'path=settle_nocompile' "$R"), other: $(grep -c 'path=other' "$R")"
# 4. end: final clean parse (positive control)
attempt final none
STUB end rc649a8 > "$P/stub_end.json"; log "stub: $(cat "$P/stub_end.json")"
log "final row: $(row); d5: $(SQL "SELECT status,progress,chunk_num FROM document WHERE id='$DOC_D5'" | tail -1 | tr '\t' ' ')"
for c in $ING $API ragflow-go-app-admin-1; do
  log "$c since T0: errlvl=$(timeout 30 docker logs --since "$T0" $c 2>&1 | grep -ac $'\terror\t') panic/traceback/drift=$(timeout 30 docker logs --since "$T0" $c 2>&1 | grep -aciE 'panic|traceback|byte drift')"
done
timeout 30 docker logs --since "$T0" $ING > "$P/ingestor_log.txt" 2>&1
log "a8 end $(now)"
