#!/usr/bin/env bash
# Gate D6 scenario 4: failure in range ordinal 1 (egress forwarder stopped after ordinal 0 completes).
set -uo pipefail
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad
A=/home/jo/rf/ragflow_go/docs/develop/audits/go_applier_20261003
L=$S/d6-live; NAME=s4; LOG=$L/$NAME.log; FWD=ragflow-go-egress-jina-egress-1
mkdir -p "$L"; exec >>"$LOG" 2>&1
ts() { date '+%F %T'; }
restore() { docker start "$FWD" >/dev/null 2>&1; echo "$(ts) trap: forwarder start attempted"; }
trap restore EXIT
sql() { bash $S/labsql.sh "$1"; }
O2='history_/The Conquest Of Civilization -- James Henry Breasted -- 1938 -- d8bd47a0fb92098673ee123dc57f0b8f -- Anna’s Archive.pdf'
echo "$(ts) s4 start"
docker start "$FWD" >/dev/null 2>&1   # known-good starting state
timeout 300 bash $S/lab6.sh dataset $NAME || { echo "dataset failed"; exit 1; }
KB=$(python3 -c "import json;print(json.load(open('$S/labwork/lab-state.json'))['datasets']['$NAME'])")
DOC=$(timeout 600 bash $S/lab6.sh upload $NAME /oracle/conquest.pdf "$O2" | tee /dev/stderr | awk '/^uploaded/{print $2}')
[ -n "$DOC" ] || { echo "upload failed"; exit 1; }
echo "$KB $DOC" > $L/$NAME.ids
python3 $A/d6_config.py $DOC $KB '{"layout_recognize":"Docling","pages":[[97,133]]}' | $S/labsql-in.sh
echo "$(ts) kb=$KB doc=$DOC config written"
timeout 300 bash $S/labpy.sh /work/d6_ctl.py parse $NAME $DOC || { echo "parse POST failed"; exit 1; }
echo "$(ts) parse started"

# Poll every 2 s (bounded 40 min) until ledger ordinal 0 (from_page 96) has progress 1, then cut egress at once.
cut=0; end=$(( $(date +%s) + 2400 ))
while [ $(date +%s) -lt $end ]; do
  n=$(sql "SELECT COUNT(*) FROM task WHERE doc_id='$DOC' AND task_type='' AND from_page=96 AND progress>=1")
  if [ "${n:-0}" = "1" ]; then docker stop "$FWD" >/dev/null; cut=1; echo "$(ts) ordinal 0 complete; forwarder stopped"; break; fi
  st=$(sql "SELECT status FROM ingestion_task WHERE document_id='$DOC'")
  case "$st" in *FAILED*|*COMPLETED*|*STOPPED*) echo "$(ts) run ended ($st) before the cut"; break;; esac
  sleep 2
done
if [ $cut != 1 ]; then echo "DISCARD: forwarder was never stopped (ordinal 0 did not complete first)"; bash $A/d6_audit.sh $DOC $S/labpy.sh > $L/$NAME-audit.txt 2>&1; exit 0; fi

# Wait (bounded 30 min) for FAILED; keep the last non-empty ledger snapshot because the purge sweep may clear it.
LEDGER_LAST=$(sql "SELECT from_page,progress FROM task WHERE doc_id='$DOC' AND task_type='' ORDER BY from_page")
status=""; end=$(( $(date +%s) + 1800 ))
while [ $(date +%s) -lt $end ]; do
  status=$(sql "SELECT status FROM ingestion_task WHERE document_id='$DOC'")
  cur=$(sql "SELECT from_page,progress FROM task WHERE doc_id='$DOC' AND task_type='' ORDER BY from_page")
  [ -n "$cur" ] && LEDGER_LAST=$cur
  case "$status" in *FAILED*) break;; *COMPLETED*|*STOPPED*) break;; esac
  sleep 3
done
echo "$(ts) ingestion status: $status"
echo "ledger (from_page progress), last non-empty snapshot:"; echo "$LEDGER_LAST"
MSGS=$(sql "SELECT REPLACE(REPLACE(l.message,CHAR(10),' '),CHAR(13),' ') FROM ingestion_task_log l JOIN ingestion_task t ON t.id=l.task_id WHERE t.document_id='$DOC' ORDER BY l.id")
echo "task log messages:"; echo "$MSGS" | cut -c1-600
docker start "$FWD" >/dev/null && echo "$(ts) forwarder started"

# Acceptance (plan v3.1 N5)
verdict=PASS; reason=""
case "$status" in *FAILED*) ;; *) verdict=DISCARD; reason="ingestion status is '$status', not FAILED";; esac
p0=$(echo "$LEDGER_LAST" | awk '$1==96{print $2}'); p1=$(echo "$LEDGER_LAST" | awk '$1==108{print $2}')
[ "${p0:-}" = "1" ] || { verdict=DISCARD; reason="$reason; ordinal 0 progress='${p0:-missing}', want 1"; }
if [ -n "${p1:-}" ] && [ "$p1" != "0" ]; then verdict=DISCARD; reason="$reason; ordinal 1 (from_page 108) progress='$p1', want 0"; fi
line=$(echo "$MSGS" | grep -E 'range 108-120: index: .*runtime_failure:[A-Za-z_]+:[A-Za-z_.]+' | head -1)
if [ -z "$line" ]; then verdict=DISCARD; reason="$reason; no task-log message matches the range 108-120 runtime_failure regex"
elif echo "$line" | grep -q 'runtime_failure:unknown:unknown'; then verdict=DISCARD; reason="$reason; failure message is runtime_failure:unknown:unknown"; fi
echo "S4 ACCEPTANCE: $verdict $reason"
echo "$(ts) waiting 60 s for the purge sweep"; sleep 60
bash $A/d6_audit.sh $DOC $S/labpy.sh > $L/$NAME-audit.txt 2>&1
echo "$(ts) s4 done; audit written"
