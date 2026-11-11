#!/usr/bin/env bash
# setup.sh OUT — create the WP9 throwaway: fork-profile dataset (setup/ds_create.json, new name), upload the generated
# one-page PDF, preflight (no active ingestion_task, no non-visual_graph_due task row with 0 <= progress < 1, no
# forkindex lock), then ingest. Ids go to $W/state.env.
set -uo pipefail
W=/tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/wp9acc; . $W/lib.sh
O=$1; mkdir -p $O
python3 -I -c "
import json
d=json.load(open('$W/ds_create.json')); d['name']='wp9acc-brennholt-$(date -u +%s)'
json.dump(d,open('$O/ds_create.json','w'))"
AJ POST /datasets $O/ds_create.json > $O/ds_created.json
KBID=$(python3 -I -c "import json;print(json.load(open('$O/ds_created.json'))['data']['id'])") || { cat $O/ds_created.json; exit 1; }
save KB $KBID
python3 -I $W/make_pdf.py $W/brennholt_ledger.pdf
timeout 30 docker exec -i ragflow-go-app-api-1 sh -c 'cat > /tmp/brennholt_ledger.pdf' < $W/brennholt_ledger.pdf
_tok | timeout 120 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 100 -H \"Authorization: \$T\" -F file=@/tmp/brennholt_ledger.pdf '$B/datasets/$KB/documents'" > $O/upload.json
timeout 30 docker exec ragflow-go-app-api-1 rm -f /tmp/brennholt_ledger.pdf
DOCID=$(python3 -I -c "import json;print(json.load(open('$O/upload.json'))['data'][0]['id'])") || { cat $O/upload.json; exit 1; }
save DOC $DOCID
{
echo "preflight $(date -u +%FT%TZ)"
echo "active ingestion_task: $(SQL "select count(*) from ingestion_task where status in ('CREATED','SCHEDULED','RUNNING','STOPPING')")"
echo "active task rows (non-empty type, not visual_graph_due, 0<=progress<1): $(SQL "select count(*) from task where task_type<>'' and task_type<>'visual_graph_due' and progress>=0 and progress<1")"
echo "forkindex keys: $(timeout 20 docker exec ragflow-go-stack-kvrocks-go-1 sh -c 'REDISCLI_AUTH=$(cat /run/secrets/kvrocks-password) redis-cli -p 6379 --scan --pattern "*forkindex*"' | wc -l)"
} | tee $O/preflight.txt
grep -q 'active ingestion_task: 0' $O/preflight.txt && grep -q 'progress<1): 0' $O/preflight.txt && grep -q 'forkindex keys: 0' $O/preflight.txt || { echo "preflight not clean, no ingest"; exit 1; }
echo "{\"doc_ids\":[\"$DOC\"],\"run\":1}" > $O/ingest_req.json
AJ POST /documents/ingest $O/ingest_req.json > $O/ingest.json
date -u +%FT%TZ > $O/ingest_at.txt
cat $O/ingest.json; echo; echo "KB=$KB DOC=$DOC"
