#!/usr/bin/env bash
# A3 (and A5b's first half with TAG=a5b): make the deduper unavailable for the tenant (default chat model -> a
# missing model ref, by SQL: the API refuses a missing model, res/a3_break_resp.json), publish by a toggle on W,
# and wait for state=failed. With TAG=a3 the S document is toggled too, as the same-tenant control (its toggle
# batch has no wiki contribution and returns before the deduper factory, consumer.go:873).
# The config is NOT restored here; restore.sh does that (A5 / A5b).
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
TAG=${TAG:-a3}; TOGGLE_DOC=${TOGGLE_DOC:-$DOC_D3}; TOGGLE_STATUS=${TOGGLE_STATUS:-0}
T0=$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ); echo "$T0" > "$O/t_$TAG.txt"
SQL "UPDATE user_tenant SET llm_id='rc649acc-missing-model@chat-stub@OpenAI-API-Compatible' WHERE tenant_id='18ae692a25c011f0b40b0242ac140007' AND user_id='18ae692a25c011f0b40b0242ac140007' AND llm_id='lab-chat-stub@chat-stub@OpenAI-API-Compatible'; SELECT ROW_COUNT();" | tee "$O/${TAG}_break_sql.txt"
python3 -I -c "import json,sys;json.dump({'doc_ids':[sys.argv[1]],'status':int(sys.argv[3])},open(sys.argv[2],'w'))" "$TOGGLE_DOC" "$O/${TAG}_toggle_req.json" "$TOGGLE_STATUS"
AJ POST /datasets/$KB_W/documents/batch-update-status "$O/${TAG}_toggle_req.json" | tee "$O/${TAG}_toggle_resp.json"; echo
if [ "$TAG" = a3 ]; then
  sleep 20
  python3 -I -c "import json,sys;json.dump({'doc_ids':[sys.argv[1]],'status':0},open(sys.argv[2],'w'))" "$DOC_S" "$O/a3_toggle_S_req.json"
  AJ POST /datasets/$KB_S/documents/batch-update-status "$O/a3_toggle_S_req.json" | tee "$O/a3_toggle_S_resp.json"; echo
fi
f_() { [ "$(SQL "SELECT state FROM knowledge_compile_docs WHERE dataset_id='$KB_W'" | tail -1)" = failed ]; }
waitfor 600 f_; echo "failed wait=$? at $(date -u +%H:%M:%S)" | tee "$O/${TAG}_result.txt"
kc $KB_W | tee -a "$O/${TAG}_result.txt"
[ "$TAG" = a3 ] && kc $KB_S | tee -a "$O/${TAG}_result.txt"
date -u +%Y-%m-%dT%H:%M:%S.%3NZ > "$O/t_${TAG}_failed.txt"
