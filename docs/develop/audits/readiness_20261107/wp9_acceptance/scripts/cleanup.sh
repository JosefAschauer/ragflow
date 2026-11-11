#!/usr/bin/env bash
# cleanup.sh OUT — delete the WP9 acceptance throwaways (chat sessions, chat, search app, document, dataset, the
# eval-store entries) and prove they are gone: DB rows, lab qdrant-go points (container IP), vision collection 404,
# MinIO prefix, eval-store listing, kvrocks keys, stub idle. No API token was created by this run.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc; . $W/lib.sh; O=$1; mkdir -p $O
QIP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' qdrant-go | awk '{print $1}')
COL=ragflow_$TEN; VCOL=${COL}_${KB}_vision; MINIO=ragflow-go-stack-minio-go-1
q() { timeout 30 curl -sS -X POST "http://$QIP:6333/collections/$COL/points/count" -H 'Content-Type: application/json' -d "{\"exact\":true,\"filter\":{\"must\":[{\"key\":\"kb_id\",\"match\":{\"value\":\"$KB\"}}]}}"; }
SIDS=$(SQL "select id from conversation where dialog_id='$CHAT'" | tr '\n' ' ')
{
echo "pre-delete $(date -u +%FT%TZ): qdrant $QIP; text points $(q); vision collection http $(timeout 30 curl -s -o /dev/null -w '%{http_code}' http://$QIP:6333/collections/$VCOL); minio xl.meta under $KB/ $(timeout 60 docker exec $MINIO sh -c "find /data/ragflow-go/$KB -name xl.meta 2>/dev/null | wc -l")"
echo "chat sessions: $SIDS"
echo "active ingestion_task for doc: $(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING') and document_id='$DOC'")"
echo "eval-store before removal:"; timeout 20 docker exec ragflow-go-app-api-1 sh -c 'cd /ragflow-go/eval-store && find . | sort'
} > $O/pre_delete.txt
python3 -I -c "import json,sys;json.dump({'ids':sys.argv[1].split()},open('$O/del_sessions_req.json','w'))" "$SIDS"
AJ DELETE /chats/$CHAT/sessions $O/del_sessions_req.json > $O/del_sessions.json
AJ DELETE /chats/$CHAT > $O/del_chat.json
AJ DELETE /searches/$SEARCH > $O/del_search.json
echo "{\"ids\":[\"$DOC\"]}" > $O/del_docs_req.json; AJ DELETE /datasets/$KB/documents $O/del_docs_req.json > $O/del_docs.json
echo "{\"ids\":[\"$KB\"]}" > $O/del_ds_req.json; AJ DELETE /datasets $O/del_ds_req.json > $O/del_ds.json
# The eval store was empty at the 09:13 deploy and at the start of this run: every entry in it is this run's.
timeout 20 docker exec ragflow-go-app-api-1 sh -c "cd /ragflow-go/eval-store && rm -f eval_citation_feedback.jsonl gold_sets/$KB.json gold_sets/$KB.lock artifact_gold/$KB.json artifact_gold/$KB.lock eval_runs/$KB/$TEN.json eval_runs/$KB/$TEN.json.lock && rmdir eval_runs/$KB eval_runs gold_sets artifact_gold" > $O/store_rm.txt 2>&1; echo "store rm exit $?" >> $O/store_rm.txt
sleep 5
{
echo "$(date -u +%FT%TZ)"
for t in "document where kb_id='$KB'" "document where id='$DOC'" "knowledgebase where id='$KB'" "fork_dataset_profile where kb_id='$KB'" "fork_document_config where kb_id='$KB'" "fork_document_config where doc_id='$DOC'" "fork_object_inventory where kb_id='$KB'" "task where doc_id='$DOC'" "ingestion_task where document_id='$DOC'" "file2document where document_id='$DOC'" "file where name='brennholt_ledger.pdf'" "dialog where id='$CHAT'" "conversation where dialog_id='$CHAT'" "api_4_conversation where dialog_id='$CHAT'" "search where id='$SEARCH'" "api_token where tenant_id='$TEN'"; do echo "rows $t: $(SQL "select count(*) from $t" 2>&1)"; done
for s in $SIDS; do echo "rows conversation_message where conversation_id='$s': $(SQL "select count(*) from conversation_message where conversation_id='$s'" 2>&1)"; done
echo "text points: $(q)"
echo "vision collection http: $(timeout 30 curl -s -o /dev/null -w '%{http_code}' http://$QIP:6333/collections/$VCOL)"
echo "minio xl.meta objects under $KB/: $(timeout 60 docker exec $MINIO sh -c "find /data/ragflow-go/$KB -name xl.meta 2>/dev/null | wc -l")"
echo "minio prefix dir: $(timeout 60 docker exec $MINIO ls -d /data/ragflow-go/$KB 2>&1)"
echo "eval-store after: $(timeout 20 docker exec ragflow-go-app-api-1 sh -c 'cd /ragflow-go/eval-store && find . | sort | tr "\n" " "')"
echo "kvrocks keys naming kb/doc/chat/search/sessions: $(for k in $KB $DOC $CHAT $SEARCH $SIDS; do timeout 20 docker exec ragflow-go-stack-kvrocks-go-1 sh -c "REDISCLI_AUTH=\$(cat /run/secrets/kvrocks-password) redis-cli -p 6379 --scan --pattern '*$k*'"; done | wc -l)"
echo "forkindex keys: $(timeout 20 docker exec ragflow-go-stack-kvrocks-go-1 sh -c 'REDISCLI_AUTH=$(cat /run/secrets/kvrocks-password) redis-cli -p 6379 --scan --pattern "*forkindex*"' | wc -l)"
echo "stub: $(ST $STUB/_run)"
} > $O/verify.txt
for f in del_sessions del_chat del_search del_docs del_ds; do echo "$f: $(cat $O/$f.json)"; done; cat $O/store_rm.txt $O/pre_delete.txt $O/verify.txt
