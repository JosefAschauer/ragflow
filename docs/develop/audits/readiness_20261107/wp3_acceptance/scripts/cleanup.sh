#!/usr/bin/env bash
# cleanup.sh OUT — delete the WP3 acceptance throwaways (canvas, search app, API/beta token, document, dataset) and prove
# they are gone: DB rows, lab qdrant-go points (container IP), vision collection 404, MinIO prefix, api_token rows.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp3acc; . $W/lib.sh; O=$1; mkdir -p $O
QIP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' qdrant-go | awk '{print $1}')
COL=ragflow_$TEN; VCOL=${COL}_${KB}_vision; MINIO=ragflow-go-stack-minio-go-1
TOKEN=$(python3 -I -c "import json;print(json.load(open('$W/beta_token.secret.json'))['data']['token'])")
BETAP=$(python3 -I -c "import json;print(json.load(open('$W/beta_token.secret.json'))['data']['beta'][:6])")
q() { timeout 30 curl -sS -X POST "http://$QIP:6333/collections/$COL/points/count" -H 'Content-Type: application/json' -d "{\"exact\":true,\"filter\":{\"must\":[{\"key\":\"kb_id\",\"match\":{\"value\":\"$KB\"}}]}}"; }
{
echo "pre-delete $(date -u +%FT%TZ): qdrant $QIP; text points $(q); vision collection http $(timeout 30 curl -s -o /dev/null -w '%{http_code}' http://$QIP:6333/collections/$VCOL); minio xl.meta under $KB/ $(timeout 60 docker exec $MINIO sh -c "find /data/ragflow-go/$KB -name xl.meta 2>/dev/null | wc -l")"
echo "active ingestion_task for doc: $(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING') and document_id='$DOC'")"
} > $O/pre_delete.txt
AJ DELETE /agents/$CANVAS > $O/del_canvas.json
AJ DELETE /searches/$SEARCH > $O/del_search.json
printf 'Bearer %s\n%s\n' "$(sed 's/^Bearer //' /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token)" "$TOKEN" | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; read -r K; curl -sS -m 50 -X DELETE -H \"Authorization: \$T\" \"$B/system/tokens/\$K\"" > $O/del_token.json
echo "{\"ids\":[\"$DOC\"]}" > $O/del_docs_req.json; AJ DELETE /datasets/$KB/documents $O/del_docs_req.json > $O/del_docs.json
echo "{\"ids\":[\"$KB\"]}" > $O/del_ds_req.json; AJ DELETE /datasets $O/del_ds_req.json > $O/del_ds.json
sleep 5
{
echo "$(date -u +%FT%TZ)"
for t in "document where kb_id='$KB'" "document where id='$DOC'" "knowledgebase where id='$KB'" "fork_dataset_profile where kb_id='$KB'" "fork_document_config where kb_id='$KB'" "fork_document_config where doc_id='$DOC'" "fork_object_inventory where kb_id='$KB'" "task where doc_id='$DOC'" "ingestion_task where document_id='$DOC'" "file2document where document_id='$DOC'" "user_canvas where id='$CANVAS'" "user_canvas_version where user_canvas_id='$CANVAS'" "api_4_conversation where dialog_id='$CANVAS'" "search where id='$SEARCH'" "api_token where beta like '$BETAP%'" "api_token where tenant_id='$TEN'"; do echo "rows $t: $(SQL "select count(*) from $t" 2>&1)"; done
echo "text points: $(q)"
echo "vision collection http: $(timeout 30 curl -s -o /dev/null -w '%{http_code}' http://$QIP:6333/collections/$VCOL)"
echo "minio xl.meta objects under $KB/: $(timeout 60 docker exec $MINIO sh -c "find /data/ragflow-go/$KB -name xl.meta 2>/dev/null | wc -l")"
echo "minio prefix dir: $(timeout 60 docker exec $MINIO ls -d /data/ragflow-go/$KB 2>&1)"
} > $O/verify.txt
for f in del_canvas del_search del_token del_docs del_ds; do echo "$f: $(cat $O/$f.json)"; done; cat $O/pre_delete.txt $O/verify.txt
