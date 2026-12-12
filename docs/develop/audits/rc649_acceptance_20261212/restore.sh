#!/usr/bin/env bash
# Restore the tenant default chat model broken by a3.sh (exact inverse of its UPDATE), then read it back via the API.
set -uo pipefail
. "$(cd "$(dirname "$0")" && pwd)/lib.sh"
TAG=${TAG:-a5}
SQL "UPDATE user_tenant SET llm_id='lab-chat-stub@chat-stub@OpenAI-API-Compatible' WHERE tenant_id='18ae692a25c011f0b40b0242ac140007' AND user_id='18ae692a25c011f0b40b0242ac140007' AND llm_id='rc649acc-missing-model@chat-stub@OpenAI-API-Compatible'; SELECT ROW_COUNT();" | tee "$O/${TAG}_restore_sql.txt"
AJ GET /models/default | tee "$O/${TAG}_default_after_restore.json"; echo
cmp -s <(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))["data"])' "$O/a3_default_before.json") \
       <(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))["data"])' "$O/${TAG}_default_after_restore.json") && echo "default restored: equal to before" || echo "default NOT equal to before"
