#!/usr/bin/env bash
# A5: W is failed. Restore the config, upload and parse a new document d4 (no compiled rows, so the cleanup publishes
# no doc_deleted; the only event is the pipeline's doc_completed). Expect: still failed, claim_attempts=3, the entry
# waits in the backlog, no claim line for W.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
TAG=a5 bash "$D/restore.sh"
T0=$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ); echo "$T0" > "$O/t_a5.txt"
{ cat /home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/smoke_wiki/kestrel.txt; printf '\nThis is copy 4 of the Kestrel note.\n'; } > "$D/kestrel_d4.txt"
{ _tok; cat "$D/kestrel_d4.txt"; } | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" -F 'file=@-;filename=kestrel_d4.txt' '$B/datasets/$KB_W/documents'" > "$O/upload_d4.json"
DOC_D4=$(J "$O/upload_d4.json" "d['data'][0]['id']"); echo "DOC_D4=$DOC_D4" >> "$O/ids.env"; echo "DOC_D4=$DOC_D4"
python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOC_D4" "$O/a5_parse_req.json"
AJ POST /datasets/$KB_W/chunks "$O/a5_parse_req.json" | tee "$O/a5_parse_resp.json"; echo
b_() { [ "$(SQL "SELECT COUNT(*) FROM knowledge_compile_docs_backlog WHERE dataset_id='$KB_W' AND doc_id='$DOC_D4' AND event_type='doc_completed'" | tail -1)" = 1 ]; }
waitfor 240 b_; echo "doc_completed(d4) in backlog wait=$? at $(date -u +%H:%M:%S)" | tee "$O/a5_result.txt"
SQL "SELECT 'd4', progress, chunk_num FROM document WHERE id='$DOC_D4'" | tee -a "$O/a5_result.txt"
sleep 90
echo "after 90 s:" | tee -a "$O/a5_result.txt"
kc $KB_W | tee -a "$O/a5_result.txt"
SQL "SELECT doc_id,queue_position,event_type FROM knowledge_compile_docs_backlog WHERE dataset_id='$KB_W' ORDER BY queue_position" | tee -a "$O/a5_result.txt"
echo "W claim lines since A5 start: $(ilog "$T0" | grep -a "$KB_W" | grep -ac 'claimed dataset batch')" | tee -a "$O/a5_result.txt"
