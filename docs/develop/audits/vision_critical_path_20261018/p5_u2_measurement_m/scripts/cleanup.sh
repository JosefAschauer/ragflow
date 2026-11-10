#!/usr/bin/env bash
# cleanup.sh OUTDIR — delete the throwaway dataset (its documents first) and prove it is gone: 0 rows in document,
# knowledgebase, fork_dataset_profile, fork_document_config, fork_object_inventory, task, ingestion_task; 0 text points
# in the tenant collection (lab qdrant-go via its container IP), vision collection 404, 0 MinIO objects.
set -uo pipefail
O=$1; M=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/u2m; . $M/lib.sh; mkdir -p $O
IDS="$DL1 $DL2 $DL3 $DL4 $DL5 $DL6 $DL7"; INQ="'$(echo $IDS | sed "s/ /','/g")'"
QIP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' qdrant-go | awk '{print $1}')
COL=ragflow_$TEN; VCOL=${COL}_${KB}_vision
MINIO=ragflow-go-stack-minio-go-1
q() { timeout 30 curl -sS -X POST "http://$QIP:6333/collections/$COL/points/count" -H 'Content-Type: application/json' -d "{\"exact\":true,\"filter\":{\"must\":[{\"key\":\"kb_id\",\"match\":{\"value\":\"$KB\"}}]}}"; }
{
echo "pre-delete $(date -u +%FT%TZ): qdrant $QIP; text points $(q); vision collection points $(timeout 30 curl -sS -X POST http://$QIP:6333/collections/$VCOL/points/count -H 'Content-Type: application/json' -d '{"exact":true}'); minio xl.meta under $KB/ $(timeout 60 docker exec $MINIO sh -c "find /data/ragflow-go/$KB -name xl.meta 2>/dev/null | wc -l")"
} > $O/pre_delete.txt
SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING') and document_id in ($INQ)" >> $O/pre_delete.txt
echo "{\"ids\":[\"$(echo $IDS | sed 's/ /","/g')\"]}" | J -X DELETE --data-binary @- $B/datasets/$KB/documents > $O/del_docs.json
echo "{\"ids\":[\"$KB\"]}" | J -X DELETE --data-binary @- $B/datasets > $O/del_ds.json
sleep 5
{
echo "$(date -u +%FT%TZ)"
for t in "document where kb_id='$KB'" "document where id in ($INQ)" "knowledgebase where id='$KB'" "fork_dataset_profile where kb_id='$KB'" "fork_document_config where kb_id='$KB'" "fork_document_config where doc_id in ($INQ)" "fork_object_inventory where kb_id='$KB'" "task where doc_id in ($INQ)" "ingestion_task where document_id in ($INQ)"; do echo "rows $t: $(SQL "select count(*) from $t")"; done
echo "text points: $(q)"
echo "vision collection http: $(timeout 30 curl -s -o /dev/null -w '%{http_code}' http://$QIP:6333/collections/$VCOL)"
echo "minio xl.meta objects under $KB/: $(timeout 60 docker exec $MINIO sh -c "find /data/ragflow-go/$KB -name xl.meta 2>/dev/null | wc -l")"
echo "minio prefix dir: $(timeout 60 docker exec $MINIO ls -d /data/ragflow-go/$KB 2>&1)"
} > $O/verify.txt
cat $O/del_docs.json $O/del_ds.json; echo; cat $O/pre_delete.txt $O/verify.txt
