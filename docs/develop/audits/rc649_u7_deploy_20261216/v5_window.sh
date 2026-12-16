#!/usr/bin/env bash
# RC-649 U7 deploy window (plan V5): ff is done in V4; this stops the app, re-checks the queues, dumps, installs the
# binary, runs --migrate (U7a's last_queue_position), checks the counter, starts and checks the containers.
# Stops at the first failed step. Usage: v5_window.sh <expected new sha256>
set -uo pipefail
M=/home/jo/rf/ragflow_go
NEW=/home/jo/rf/ragflow-go-lab/build-wp17/bin-rc649u7/ragflow_server
LIVE=/home/jo/rf/ragflow-go-lab/build/bin/ragflow_server
BK=/home/jo/rf/ragflow-go-lab/backups
TIP=${TIP:?TIP (the merge commit M) is required}
WANT=${1:?expected sha256 of the new binary}
TS=$(date -u +%Y%m%dT%H%M%SZ); TSI=$(date -u +%FT%TZ)
EV=/home/jo/rf/ragflow-go-lab/build-wp17/u7deploy-evidence/v5; mkdir -p $EV
DC="docker compose -p ragflow-go-app -f $M/docker/compose.go-app.yml"
stop() { echo "STOP step=$1: $2"; exit 1; }
# stderr is kept (MYSQL_PWD instead of -p, so no password warning); a failed call stops the window (R2-F4)
SQLR() { timeout 60 docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat $MYSQL_ROOT_PASSWORD_FILE)" mysql -uroot ragflow_go -N -e "$0"' "$1" || stop sql "failed: ${1:0:80}"; }
num() { [[ "$2" =~ ^[0-9]+$ ]] || stop sql "$1 is not a number: '$2'"; }
ORPH_B="FROM knowledge_compile_docs_backlog b WHERE NOT EXISTS (SELECT 1 FROM knowledge_compile_docs k WHERE k.dataset_id=b.dataset_id) AND NOT EXISTS (SELECT 1 FROM knowledgebase kb WHERE kb.id=b.dataset_id)"
ORPH_I="FROM knowledge_compile_docs_inflight b WHERE NOT EXISTS (SELECT 1 FROM knowledge_compile_docs k WHERE k.dataset_id=b.dataset_id) AND NOT EXISTS (SELECT 1 FROM knowledgebase kb WHERE kb.id=b.dataset_id)"
BEHIND="SELECT COUNT(*) FROM knowledge_compile_docs WHERE last_queue_position < (SELECT CASE WHEN MAX(b.queue_position) > 0 THEN MAX(b.queue_position) ELSE 0 END FROM knowledge_compile_docs_backlog b WHERE b.dataset_id = knowledge_compile_docs.dataset_id)"

echo "start $TS"
# 1 preflight (running)
act=$(SQLR "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')")
enr=$(SQLR "select count(*) from task where task_type<>'' and task_type<>'visual_graph_due' and progress>=0 and progress<1")
dirty=$(SQLR "select count(*) from wiki_document_dirty")
num act "$act"; num enr "$enr"; num dirty "$dirty"
echo "preflight active_ingestion=$act running_task_rows=$enr wiki_dirty=$dirty"
[ "$act" = 0 ] && [ "$enr" = 0 ] || stop preflight "active work"
[ "$(git -C $M rev-parse --abbrev-ref HEAD)" = spike/go-qdrant-rc1 ] || stop branch "main checkout not on the spike"
[ "$(git -C $M rev-parse HEAD)" = "$(git -C $M rev-parse "$TIP")" ] || stop branch "trunk is not at $TIP"
[ "$(sha256sum < $NEW | cut -c1-64)" = "$WANT" ] || stop binary "new binary hash"
# 2 dump
timeout 600 docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat $MYSQL_ROOT_PASSWORD_FILE)" mysqldump -uroot --single-transaction --routines --triggers ragflow_go' \
  | gzip > $BK/ragflow_go.pre-rc649u7-$TS.sql.gz || stop dump "mysqldump"
[ "$(gzip -dc $BK/ragflow_go.pre-rc649u7-$TS.sql.gz | tail -1 | grep -c 'Dump completed')" = 1 ] || stop dump "dump incomplete"
echo "dump $BK/ragflow_go.pre-rc649u7-$TS.sql.gz $(du -h $BK/ragflow_go.pre-rc649u7-$TS.sql.gz | cut -f1)"
# 3 stop
$DC stop api ingestor admin || stop compose-stop "stop failed"
for c in api ingestor admin; do
  [ "$(docker inspect -f '{{.State.Running}}' ragflow-go-app-$c-1)" = false ] || stop compose-stop "$c still running"
done
# 4 in-window queue check (nothing appends now); orphans are in the step-2 dump
ob=$(SQLR "SELECT COUNT(*) $ORPH_B"); oi=$(SQLR "SELECT COUNT(*) $ORPH_I")
tb=$(SQLR "select count(*) from knowledge_compile_docs_backlog"); ti=$(SQLR "select count(*) from knowledge_compile_docs_inflight")
nokb=$(SQLR "select count(*) from knowledge_compile_docs k where not exists (select 1 from knowledgebase kb where kb.id=k.dataset_id)")
num ob "$ob"; num oi "$oi"; num tb "$tb"; num ti "$ti"; num nokb "$nokb"
echo "queues backlog=$tb inflight=$ti orphan_backlog=$ob orphan_inflight=$oi kc_rows_without_kb=$nokb (recorded, kept)"
if [ "$ob" != 0 ] || [ "$oi" != 0 ]; then
  SQLR "SELECT 'backlog', b.* $ORPH_B" > $EV/orphans_backlog_$TS.tsv || stop orphans "save backlog orphans"
  SQLR "SELECT 'inflight', b.* $ORPH_I" > $EV/orphans_inflight_$TS.tsv || stop orphans "save inflight orphans"
  echo "orphan rows saved to $EV/orphans_*_$TS.tsv"
  SQLR "DELETE b $ORPH_B"
  SQLR "DELETE b $ORPH_I"
  ob=$(SQLR "SELECT COUNT(*) $ORPH_B"); oi=$(SQLR "SELECT COUNT(*) $ORPH_I")
  echo "orphans deleted; now backlog=$ob inflight=$oi"
  [ "$ob" = 0 ] && [ "$oi" = 0 ] || stop orphans "orphans remain"
fi
# 5 binary swap
cp -p $LIVE $BK/ragflow_server.pre-rc649u7-$TS || stop backup "binary backup"
echo "old binary $(sha256sum < $BK/ragflow_server.pre-rc649u7-$TS | cut -c1-16) backed up"
cp $NEW $LIVE.new && mv -f $LIVE.new $LIVE || stop install "binary install"
[ "$(sha256sum < $LIVE | cut -c1-64)" = "$WANT" ] || stop install "installed hash"
# 6 migrate, app stopped
timeout 600 $DC run --rm --no-deps api --migrate -f /ragflow-go/lab-conf/service_conf.yaml > $EV/migrate_$TS.log 2>&1
rc=$?; echo "migrate exit=$rc (log $EV/migrate_$TS.log)"; tail -5 $EV/migrate_$TS.log
[ "$rc" = 0 ] || stop migrate "exit $rc"
col=$(SQLR "select count(*) from information_schema.columns where table_schema='ragflow_go' and table_name='knowledge_compile_docs' and column_name='last_queue_position'")
beh=$(SQLR "$BEHIND"); num col "$col"; num beh "$beh"
echo "counter column=$col behind=$beh"
[ "$col" = 1 ] && [ "$beh" = 0 ] || stop counter "column or counter check"
# 7 start
$DC up -d --no-deps --pull never --force-recreate api ingestor admin || stop compose-up "up failed"
for i in $(seq 1 30); do
  run=0; for c in api ingestor admin; do [ "$(docker inspect -f '{{.State.Running}}' ragflow-go-app-$c-1)" = true ] && run=$((run+1)); done
  [ $run = 3 ] && break; sleep 3
done
sleep 15
for c in api ingestor admin; do
  n=ragflow-go-app-$c-1
  r=$(docker inspect -f '{{.RestartCount}} {{.State.Status}}' $n) || stop check "inspect $c"
  [ "${r%% *}" = 0 ] && [ "${r#* }" = running ] || stop check "$c restart/state $r (a start-check refusal exits the container: docker logs $n)"
  h=$(docker exec $n sha256sum /ragflow-go/bin/ragflow_server | cut -c1-64) || stop check "sha in $c"
  echo "$c bin=${h:0:16} restart/state=$r"
  [ "$h" = "$WANT" ] || stop check "$c runs another binary"
done
echo "WINDOW_DONE $(date -u +%FT%TZ) backup=$BK/ragflow_server.pre-rc649u7-$TS dump=$BK/ragflow_go.pre-rc649u7-$TS.sql.gz"
