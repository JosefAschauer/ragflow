#!/usr/bin/env bash
# Gate D6 scenario 7b: kill the ingestor mid-run, restart it, observe redelivery and completion.
set -uo pipefail
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad
A=/home/jo/rf/ragflow_go/docs/develop/audits/go_applier_20261003
L=$S/d6-live; NAME=s7b; LOG=$L/$NAME.log
mkdir -p "$L"; exec >>"$LOG" 2>&1
ts() { date '+%F %T'; }
sql() { bash $S/labsql.sh "$1"; }
COMPOSE="docker compose -p ragflow-go-app -f /home/jo/rf/ragflow_go/docker/compose.go-app.yml"
trap '$COMPOSE up -d ingestor >/dev/null 2>&1; echo "$(ts) trap: ingestor up -d attempted"' EXIT
O2='history_/The Conquest Of Civilization -- James Henry Breasted -- 1938 -- d8bd47a0fb92098673ee123dc57f0b8f -- Anna’s Archive.pdf'
echo "$(ts) s7b start"
timeout 300 bash $S/lab6.sh dataset $NAME || { echo "dataset failed"; exit 1; }
KB=$(python3 -c "import json;print(json.load(open('$S/labwork/lab-state.json'))['datasets']['$NAME'])")
DOC=$(timeout 600 bash $S/lab6.sh upload $NAME /oracle/conquest.pdf "$O2" | tee /dev/stderr | awk '/^uploaded/{print $2}')
[ -n "$DOC" ] || { echo "upload failed"; exit 1; }
echo "$KB $DOC" > $L/$NAME.ids
python3 $A/d6_config.py $DOC $KB '{"layout_recognize":"DeepDOC","pages":[[97,133]]}' | $S/labsql-in.sh
TENANT=$(sql "SELECT tenant_id FROM knowledgebase WHERE id='$KB'")
echo "$(ts) kb=$KB doc=$DOC tenant=$TENANT"
timeout 300 bash $S/labpy.sh /work/d6_ctl.py parse $NAME $DOC || { echo "parse POST failed"; exit 1; }
echo "$(ts) parse started"

killed=0; end=$(( $(date +%s) + 2400 ))
while [ $(date +%s) -lt $end ]; do
  r1=$(sql "SELECT COUNT(*) FROM task WHERE doc_id='$DOC' AND task_type='' AND from_page=108")
  r0=$(sql "SELECT COUNT(*) FROM task WHERE doc_id='$DOC' AND task_type='' AND from_page=96 AND progress>=1")
  if [ "${r1:-0}" -ge 1 ] && [ "${r0:-0}" = "1" ]; then
    echo "$(ts) NATS before kill:"; bash $S/labpy.sh /audit/d6_nats.py
    docker kill ragflow-go-app-ingestor-1 && killed=1; KILLED_AT=$(date +%s); echo "$(ts) ingestor killed"; break
  fi
  st=$(sql "SELECT status FROM ingestion_task WHERE document_id='$DOC'")
  case "$st" in *FAILED*|*COMPLETED*|*STOPPED*) echo "$(ts) run ended ($st) before the kill"; break;; esac
  sleep 2
done
if [ $killed != 1 ]; then echo "S7B ACCEPTANCE: DISCARD ingestor was never killed"; bash $A/d6_audit.sh $DOC $S/labpy.sh > $L/$NAME-audit.txt 2>&1; exit 0; fi
echo "$(ts) ledger at kill:"; sql "SELECT from_page,progress FROM task WHERE doc_id='$DOC' AND task_type='' ORDER BY from_page"
$COMPOSE up -d ingestor; echo "$(ts) ingestor restarted (up -d), $(( $(date +%s) - KILLED_AT )) s after the kill"

status=""; end=$(( $(date +%s) + 1500 )); lastlog=0
while [ $(date +%s) -lt $end ]; do
  status=$(sql "SELECT status FROM ingestion_task WHERE document_id='$DOC'")
  if [ $(( $(date +%s) - lastlog )) -ge 30 ]; then echo "$(ts) status=$status ledger=$(sql "SELECT GROUP_CONCAT(CONCAT(from_page,':',progress) ORDER BY from_page) FROM task WHERE doc_id='$DOC' AND task_type=''")"; lastlog=$(date +%s); fi
  case "$status" in *COMPLETED*|*FAILED*|*STOPPED*) break;; esac
  sleep 5
done
echo "$(ts) final status: $status ($(( $(date +%s) - KILLED_AT )) s after the kill)"

# The consumer ack may lag completion; poll up to 60 s for ack_pending 0.
ackok=0
for i in 1 2 3 4 5 6; do
  nats=$(bash $S/labpy.sh /audit/d6_nats.py)
  if echo "$nats" | python3 -c 'import sys,json
rows=[json.loads(l) for l in sys.stdin if l.startswith("{") and "ack_pending" in l]
sys.exit(0 if rows and all(r["ack_pending"]==0 for r in rows) else 1)'; then ackok=1; break; fi
  sleep 10
done
echo "$(ts) NATS after:"; echo "$nats"

verdict=PASS; why=""
case "$status" in *COMPLETED*) ;; *) verdict=FAIL; why="$why; status '$status'";; esac
total=$(sql "SELECT COUNT(*) FROM task WHERE doc_id='$DOC' AND task_type=''"); done_=$(sql "SELECT COUNT(*) FROM task WHERE doc_id='$DOC' AND task_type='' AND progress>=1")
[ "$total" = "3" ] && [ "$done_" = "3" ] || { verdict=FAIL; why="$why; ledger rows $total, complete $done_ (want 3/3)"; }
cnt=$(sql "SELECT CONCAT_WS(' ', d.chunk_num, kb.chunk_num, (SELECT SUM(chunk_num) FROM document x WHERE x.kb_id=kb.id), kb.doc_num, (SELECT COUNT(*) FROM document x WHERE x.kb_id=kb.id), kb.token_num, (SELECT SUM(token_num) FROM document x WHERE x.kb_id=kb.id)) FROM document d JOIN knowledgebase kb ON kb.id=d.kb_id WHERE d.id='$DOC'")
npoints=$(bash $S/labpy.sh /work/d6_q.py count $TENANT $DOC)
echo "counts (doc.chunk kb.chunk sum.chunk kb.docs docs kb.tokens sum.tokens) / qdrant points: $cnt / $npoints"
set -- $cnt
{ [ "$1" = "$2" ] && [ "$2" = "$3" ] && [ "$4" = "$5" ] && [ "$6" = "$7" ] && [ "$1" = "$npoints" ] && [ "$1" != "0" ]; } || { verdict=FAIL; why="$why; counts inconsistent"; }
[ $ackok = 1 ] || { verdict=FAIL; why="$why; ack_pending not 0 at the end"; }
echo "S7B ACCEPTANCE: $verdict $why"
bash $A/d6_audit.sh $DOC $S/labpy.sh > $L/$NAME-audit.txt 2>&1
echo "$(ts) s7b done; audit written"
