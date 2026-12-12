#!/usr/bin/env bash
# A1: re-parse compiled, enabled d1. Poll the count of points with doc_id=d1 (qdrant-go by container IP) and d1's
# document row while the cleanup and the pipeline run; then the final source-chunk count, chunk_num and the log.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
QIP=172.20.0.2; C=chunks_ragflow_18ae692a25c011f0b40b0242ac140007_$KB_W
cnt() { timeout 5 curl -s -X POST http://$QIP:6333/collections/$C/points/count -H 'Content-Type: application/json' \
  -d "{\"exact\":true,\"filter\":{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$DOC_D1\"}}]}}" | python3 -I -c 'import json,sys;print(json.load(sys.stdin)["result"]["count"])'; }
T0=$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ); echo "$T0" > "$O/t_a1.txt"
echo "before: $(cnt)" | tee "$O/a1_poll.txt"
python3 -I -c "import json,sys;json.dump({'document_ids':[sys.argv[1]]},open(sys.argv[2],'w'))" "$DOC_D1" "$O/a1_parse_req.json"
AJ POST /datasets/$KB_W/chunks "$O/a1_parse_req.json" | tee "$O/a1_parse_resp.json"; echo
end=$(( $(date +%s) + 150 )); zero_seen=0
while [ "$(date +%s)" -lt "$end" ]; do
  n=$(cnt); p=$(SQL "SELECT CONCAT(progress,' ',chunk_num) FROM document WHERE id='$DOC_D1'" | tail -1)
  echo "$(date -u +%H:%M:%S.%3N) count=$n doc=[$p]" >> "$O/a1_poll.txt"
  [ "$n" = 0 ] && zero_seen=1
  if [ "$zero_seen" = 1 ] && [ "${p%% *}" = 1 ] && [ "$n" != 0 ]; then break; fi
  sleep 0.3
done
echo "zero_seen=$zero_seen" >> "$O/a1_poll.txt"
c_() { [ "$(SQL "SELECT COUNT(*) FROM knowledge_compile_docs_backlog WHERE dataset_id='$KB_W'" | tail -1)" = 0 ] && [ "$(SQL "SELECT COUNT(*) FROM knowledge_compile_docs_inflight WHERE dataset_id='$KB_W'" | tail -1)" = 0 ] && [ "$(SQL "SELECT state FROM knowledge_compile_docs WHERE dataset_id='$KB_W'" | tail -1)" = completed ]; }
sleep 3; waitfor 180 c_; echo "compile settled wait=$?" >> "$O/a1_poll.txt"
timeout 20 curl -s -X POST http://$QIP:6333/collections/$C/points/scroll -H 'Content-Type: application/json' \
  -d "{\"limit\":500,\"with_payload\":true,\"with_vector\":false,\"filter\":{\"must\":[{\"key\":\"doc_id\",\"match\":{\"value\":\"$DOC_D1\"}}]}}" > "$O/a1_rows_d1_after.json"
python3 -I - "$O/a1_rows_d1_after.json" <<'EOF' >> "$O/a1_poll.txt"
import json,sys,collections
d=json.load(open(sys.argv[1]))['result']['points']
c=collections.Counter((str(p['payload'].get('compile_kwd') or 'chunk'),str(p['payload'].get('available_int'))) for p in d)
print('after rows', len(d), dict(c))
EOF
SQL "SELECT 'chunk_num', chunk_num, progress FROM document WHERE id='$DOC_D1'" >> "$O/a1_poll.txt"
kc $KB_W >> "$O/a1_poll.txt"
ilog "$T0" | grep -a "$KB_W" | grep -aE "published backlog entry|claimed dataset batch|batch merge start|batch merge complete|acked dataset batch|failed|reclaimed|claim folded" | cut -c1-600 > "$O/a1_log.txt"
cat "$O/a1_poll.txt"
