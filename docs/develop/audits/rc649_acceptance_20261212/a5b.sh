#!/usr/bin/env bash
# A5b second half: W is failed after a3.sh (TAG=a5b). Restore the config, re-parse compiled d1 (its doc_deleted is a
# user-action event). Expect without the endpoint: pending, then completed; claim_attempts restarted from 0; the old
# entry (doc_enabled d3) processed before the new ones.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
TAG=a5b bash "$D/restore.sh"
T0=$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ); echo "$T0" > "$O/t_a5b_reparse.txt"
python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOC_D1" "$O/a5b_parse_req.json"
AJ POST /datasets/$KB_W/chunks "$O/a5b_parse_req.json" | tee "$O/a5b_parse_resp.json"; echo
end=$(( $(date +%s) + 180 ))
while [ "$(date +%s)" -lt "$end" ]; do
  r=$(SQL "SELECT CONCAT(state,' ',claim_attempts) FROM knowledge_compile_docs WHERE dataset_id='$KB_W'" | tail -1)
  b=$(SQL "SELECT COUNT(*) FROM knowledge_compile_docs_backlog WHERE dataset_id='$KB_W'" | tail -1)
  echo "$(date -u +%H:%M:%S.%3N) $r backlog=$b" >> "$O/a5b_poll.txt"
  p=$(SQL "SELECT progress FROM document WHERE id='$DOC_D1'" | tail -1)
  [ "${r%% *}" = completed ] && [ "$b" = 0 ] && [ "$p" = 1 ] && [ "$(ilog "$T0" | grep -a "$KB_W" | grep -a 'acked dataset batch' | grep -ac doc_completed)" -ge 1 ] && break
  sleep 0.3
done
awk '{print $2,$3,$4}' "$O/a5b_poll.txt" | uniq -c | tee "$O/a5b_states.txt"
kc $KB_W | tee "$O/a5b_result.txt"
ilog "$T0" | grep -a "$KB_W" | grep -aE "claimed dataset batch|acked dataset batch|failed|reclaimed|claim folded" | python3 -I -c '
import sys,json,re
for l in sys.stdin:
    j=json.loads(re.search(r"\{.*",l).group(0)); print(l[11:23], l.split("\t")[3].split("{")[0].strip()[:40], j.get("claim_attempts"), [(e["doc_id"][:6],e["event_type"]) for e in j.get("batch",[])])' | tee -a "$O/a5b_result.txt"
