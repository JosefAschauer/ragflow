#!/usr/bin/env bash
# Gate D6 scenario 5: rerun-with-delete of a COMPLETED document. Usage: s5.sh <label> (reads d6-live/<label>.ids).
set -uo pipefail
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/ec147f0b-133f-4446-8e4c-53167835751f/scratchpad
A=/home/jo/rf/ragflow_go/docs/develop/audits/go_applier_20261003
LABEL=${1:?label}; L=$S/d6-live; NAME=s5; LOG=$L/$NAME.log; W=$L/s5-work; mkdir -p "$W"
exec >>"$LOG" 2>&1
ts() { date '+%F %T'; }
sql() { bash $S/labsql.sh "$1"; }
read -r KB DOC < $L/$LABEL.ids
TENANT=$(sql "SELECT tenant_id FROM knowledgebase WHERE id='$KB'")
echo "$(ts) s5 label=$LABEL kb=$KB doc=$DOC tenant=$TENANT"
minio_keys() { docker exec ragflow-go-stack-minio-go-1 sh -c 'export HOME=/tmp MC_CONFIG_DIR=/tmp/.mc$$; mc alias set lab http://127.0.0.1:9000 "$(cat /run/secrets/minio-user)" "$(cat /run/secrets/minio-password)" >/dev/null 2>&1 && mc ls --recursive lab/ragflow-go/$0; rm -rf $MC_CONFIG_DIR' "$KB" | awk '{print $NF}' | grep -v '\.pdf$' | sort; }  # host-side awk; the dataset's source PDF is not a run object
capture() { # tag
  bash $S/labpy.sh /work/d6_q.py snap $TENANT $DOC > $W/$1.points 2>>"$LOG"
  sql "SELECT id FROM task WHERE doc_id='$DOC' AND task_type='' ORDER BY id" > $W/$1.ledger
  sql "SELECT object_key FROM fork_object_inventory WHERE doc_id='$DOC' ORDER BY object_key" > $W/$1.inv
  minio_keys > $W/$1.minio
  sql "SELECT id FROM ingestion_task WHERE document_id='$DOC' ORDER BY id" > $W/$1.itasks
  sql "SELECT COUNT(*) FROM fork_document_config WHERE doc_id='$DOC'" > $W/$1.cfg
  cut -f2 $W/$1.points | sort > $W/$1.hashes
  echo "$(ts) $1: points=$(wc -l < $W/$1.points) ledger=$(wc -l < $W/$1.ledger) inventory=$(wc -l < $W/$1.inv) minio=$(wc -l < $W/$1.minio) config_rows=$(cat $W/$1.cfg)"
}
st=$(sql "SELECT status FROM ingestion_task WHERE document_id='$DOC'")
case "$st" in *COMPLETED*) ;; *) echo "DISCARD: document is not COMPLETED ($st)"; exit 1;; esac
capture before

# Trigger: POST /api/v1/documents/ingest {"doc_ids":[doc],"run":1,"delete":true,"apply_kb":false}
timeout 300 bash $S/labpy.sh /work/d6_ctl.py rerun-delete $LABEL $DOC || { echo "rerun POST failed"; exit 1; }
echo "$(ts) rerun-with-delete accepted; waiting (bounded 2 h) for a NEW ingestion task to be COMPLETED"
final=""; end=$(( $(date +%s) + 7200 ))
while [ $(date +%s) -lt $end ]; do
  ids=$(sql "SELECT id FROM ingestion_task WHERE document_id='$DOC'" | grep -vxFf $W/before.itasks)
  if [ -n "$ids" ]; then
    final=$(sql "SELECT status FROM ingestion_task WHERE document_id='$DOC' AND id NOT IN ($(sed "s/.*/'&'/" $W/before.itasks | paste -sd, -))")
    case "$final" in *COMPLETED*|*FAILED*|*STOPPED*) break;; esac
  fi
  sleep 15
done
echo "$(ts) new ingestion task status: ${final:-none}"
capture after

verdict=PASS; why=""
case "$final" in *COMPLETED*) ;; *) verdict=FAIL; why="$why; rerun status '${final:-none}'";; esac
[ -s $W/before.hashes ] || { verdict=FAIL; why="$why; no points before"; }
cmp -s $W/before.hashes $W/after.hashes || { verdict=FAIL; why="$why; chunk content-hash multiset differs"; }
cmp -s <(cut -f1 $W/before.points | sort) <(cut -f1 $W/after.points | sort) && echo "info: payload chunk ids identical before/after" || echo "info: payload chunk ids differ before/after"
[ -s $W/after.ledger ] || { verdict=FAIL; why="$why; no ledger after"; }
if grep -qxFf $W/before.ledger $W/after.ledger; then verdict=FAIL; why="$why; an old ledger id remains"; fi
cmp -s $W/after.inv <(sort $W/after.minio) || { verdict=FAIL; why="$why; inventory keys != MinIO keys"; }
cmp -s $W/before.cfg $W/after.cfg || { verdict=FAIL; why="$why; fork_document_config rows $(cat $W/before.cfg) -> $(cat $W/after.cfg)"; }
cnt=$(sql "SELECT CONCAT_WS(' ', d.chunk_num, kb.chunk_num, (SELECT SUM(chunk_num) FROM document x WHERE x.kb_id=kb.id), kb.doc_num, (SELECT COUNT(*) FROM document x WHERE x.kb_id=kb.id), kb.token_num, (SELECT SUM(token_num) FROM document x WHERE x.kb_id=kb.id)) FROM document d JOIN knowledgebase kb ON kb.id=d.kb_id WHERE d.id='$DOC'")
echo "counts (doc.chunk kb.chunk sum.chunk kb.docs docs kb.tokens sum.tokens): $cnt"
set -- $cnt
npoints=$(wc -l < $W/after.points)
{ [ "$1" = "$2" ] && [ "$2" = "$3" ] && [ "$4" = "$5" ] && [ "$6" = "$7" ] && [ "$1" = "$npoints" ]; } || { verdict=FAIL; why="$why; counts inconsistent"; }
echo "S5 ACCEPTANCE: $verdict $why"
bash $A/d6_audit.sh $DOC $S/labpy.sh > $L/$NAME-audit.txt 2>&1
echo "$(ts) s5 done; audit written"
