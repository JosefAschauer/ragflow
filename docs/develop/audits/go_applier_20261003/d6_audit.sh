#!/usr/bin/env bash
# Gate D6 audit of one document (plan v3.1): SQL rows and counters, ledger,
# inventory, run and task logs, Qdrant text points and metadata point, MinIO
# objects, the Kvrocks run-lease key and the NATS consumer. Read-only; prints
# no secrets. Usage: d6_audit.sh <doc_id> <lab driver wrapper>
set -euo pipefail
DOC=$1 PY=$2
sql() { docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql --default-character-set=utf8mb4 -ugolab ragflow_go -N -e "$0"' "$1"; }
KB=$(sql "SELECT kb_id FROM document WHERE id='$DOC'")
[ -z "$KB" ] && KB=$(sql "SELECT kb_id FROM pipeline_operation_log WHERE document_id='$DOC' LIMIT 1")
TENANT=$(sql "SELECT tenant_id FROM knowledgebase WHERE id='$KB'")
echo "doc=$DOC kb=$KB tenant=$TENANT"
echo "-- document (status progress chunk_num token_num process_duration)"
sql "SELECT status, progress, chunk_num, token_num, ROUND(process_duration,1) FROM document WHERE id='$DOC'"
echo "-- knowledge base counters vs sums (doc_num chunk_num token_num | docs chunks tokens)"
sql "SELECT kb.doc_num, kb.chunk_num, kb.token_num, (SELECT COUNT(*) FROM document d WHERE d.kb_id=kb.id), (SELECT COALESCE(SUM(chunk_num),0) FROM document d WHERE d.kb_id=kb.id), (SELECT COALESCE(SUM(token_num),0) FROM document d WHERE d.kb_id=kb.id) FROM knowledgebase kb WHERE kb.id='$KB'"
echo "-- ingestion task"
sql "SELECT status FROM ingestion_task WHERE document_id='$DOC'"
echo "-- ledger (from_page to_page progress)"
sql "SELECT from_page, to_page, progress FROM task WHERE doc_id='$DOC' AND task_type='' ORDER BY from_page"
echo "-- inventory rows / document config rows"
sql "SELECT (SELECT COUNT(*) FROM fork_object_inventory WHERE doc_id='$DOC'), (SELECT COUNT(*) FROM fork_document_config WHERE doc_id='$DOC')"
echo "-- run log (operation_status progress_msg)"
sql "SELECT operation_status, LEFT(COALESCE(progress_msg,''),200) FROM pipeline_operation_log WHERE document_id='$DOC'"
echo "-- task log (event phase message)"
sql "SELECT l.event_type, l.phase, LEFT(l.message,240) FROM ingestion_task_log l JOIN ingestion_task t ON t.id=l.task_id WHERE t.document_id='$DOC' ORDER BY l.id"
echo "-- qdrant text points / metadata point / metadata keys"
bash "$PY" -c "
import json, urllib.request as u
def post(path, body):
    r = u.Request('http://qdrant-go:6333' + path, data=json.dumps(body).encode(), headers={'Content-Type': 'application/json'}, method='POST')
    try:
        return json.loads(u.urlopen(r, timeout=60).read())['result']
    except Exception as e:
        return {'count': 'missing: %s' % getattr(e, 'code', e)}
print(post('/collections/ragflow_$TENANT/points/count', {'exact': True, 'filter': {'must': [{'key': 'doc_id', 'match': {'value': '$DOC'}}]}})['count'],
      post('/collections/ragflow_doc_meta_$TENANT/points/count', {'exact': True, 'filter': {'must': [{'key': 'id', 'match': {'value': '$DOC'}}]}})['count'])
meta = post('/collections/ragflow_doc_meta_$TENANT/points/scroll', {'limit': 1, 'with_payload': True, 'filter': {'must': [{'key': 'id', 'match': {'value': '$DOC'}}]}})
for p in meta.get('points', []):
    fields = p['payload'].get('meta_fields') or {}
    if isinstance(fields, str):
        fields = json.loads(fields)
    print('meta keys', sorted(fields), 'outline', json.dumps(fields.get('outline'), ensure_ascii=False)[:300])"
echo "-- minio objects of the inventory (key size sha256); the lab stores logical bucket B under ragflow-go/B/"
for key in $(sql "SELECT CONCAT(bucket,'/',object_key) FROM fork_object_inventory WHERE doc_id='$DOC' ORDER BY object_key"); do
  docker exec ragflow-go-stack-minio-go-1 sh -c 'export HOME=/tmp MC_CONFIG_DIR=/tmp/.mc$$; mc alias set lab http://127.0.0.1:9000 "$(cat /run/secrets/minio-user)" "$(cat /run/secrets/minio-password)" >/dev/null 2>&1 && printf "%s %s %s\n" "$0" "$(mc cat lab/ragflow-go/$0 | wc -c)" "$(mc cat lab/ragflow-go/$0 | sha256sum | cut -c1-64)"; rm -rf $MC_CONFIG_DIR' "$key"
done
echo "-- minio bucket prefix ragflow-go/$KB/ (every object: INVENTORIED for this document, INVENTORIED-OTHER for another document of the dataset, SOURCE for a document's stored source, else UNACCOUNTED; key size sha256)"
INVENTORY=$(sql "SELECT CONCAT(bucket,'/',object_key) FROM fork_object_inventory WHERE doc_id='$DOC'")
DATASET_INVENTORY=$(sql "SELECT CONCAT(bucket,'/',object_key) FROM fork_object_inventory WHERE kb_id='$KB'")
SOURCES=$(sql "SELECT CONCAT(kb_id,'/',location) FROM document WHERE kb_id='$KB'")
mc_in_minio() { docker exec ragflow-go-stack-minio-go-1 sh -c 'export HOME=/tmp MC_CONFIG_DIR=/tmp/.mc$$; mc alias set lab http://127.0.0.1:9000 "$(cat /run/secrets/minio-user)" "$(cat /run/secrets/minio-password)" >/dev/null 2>&1 && '"$1"'; rc=$?; rm -rf $MC_CONFIG_DIR; exit $rc' "${@:2}"; }
LISTING=$(mc_in_minio 'mc ls --recursive --json "lab/ragflow-go/$0/"' "$KB")
KEYS=$(printf '%s\n' "$LISTING" | python3 -c '
import json, sys
for line in sys.stdin:
    if line.strip():
        row = json.loads(line)
        if row.get("status") == "success" and row.get("type", "file") == "file":
            print(row["key"])')
UNACCOUNTED=0 LISTED=0
while IFS= read -r key; do
  [ -z "$key" ] && continue
  size=$(mc_in_minio 'mc cat "lab/ragflow-go/$0" | wc -c' "$KB/$key")
  sha=$(mc_in_minio 'mc cat "lab/ragflow-go/$0" | sha256sum | cut -c1-64' "$KB/$key")
  if printf '%s\n' "$INVENTORY" | grep -Fxq -- "$KB/$key"; then mark=INVENTORIED
  elif printf '%s\n' "$DATASET_INVENTORY" | grep -Fxq -- "$KB/$key"; then mark=INVENTORIED-OTHER
  elif printf '%s\n' "$SOURCES" | grep -Fxq -- "$KB/$key"; then mark=SOURCE
  else mark=UNACCOUNTED; UNACCOUNTED=$((UNACCOUNTED + 1)); fi
  LISTED=$((LISTED + 1))
  echo "$mark $KB/$key $size $sha"
done <<< "$KEYS"
echo "listed $LISTED object(s); unaccounted $UNACCOUNTED"
echo "inventory rows of the dataset outside its bucket: $(sql "SELECT COUNT(*) FROM fork_object_inventory WHERE kb_id='$KB' AND bucket<>kb_id")"
echo "-- kvrocks run lease forkrun_$DOC (1 = held)"
docker exec ragflow-go-stack-kvrocks-go-1 sh -c 'REDISCLI_AUTH="$(cat /run/secrets/kvrocks-password)" redis-cli EXISTS "$0"' "forkrun_$DOC"
echo "-- nats consumer"
bash "$PY" /audit/d6_nats.py
