# RC-649 §4 acceptance helpers (lab only). Source it: . lib.sh
B=http://127.0.0.1:9380/api/v1
D=/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212
O=$D/res
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 120 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 100 -g -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }
SQL() { timeout 60 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go' <<< "$1"; }
J() { python3 -I -c "import json,sys;d=json.load(open(sys.argv[1]));print(eval(sys.argv[2]))" "$@"; }
STUB() { timeout 30 docker exec -i ragflow-go-chat-stub-chat-stub-1 /lab-python/bin/python -B /stub/chat_stub.py ctl "$@"; }
# kc <kb>: the dataset's scheduler row and queue sizes
kc() { SQL "SELECT state,claim_attempts,LEFT(claim_token,8) tok,claim_expires_at,LEFT(REPLACE(error_msg,'\n',' '),160) err,current_phase FROM knowledge_compile_docs WHERE dataset_id='$1'; SELECT 'backlog',COUNT(*) FROM knowledge_compile_docs_backlog WHERE dataset_id='$1'; SELECT 'inflight',COUNT(*) FROM knowledge_compile_docs_inflight WHERE dataset_id='$1';"; }
# ilog <since>: ingestor knowledge_compile lines since an RFC3339 time (raw docker, not summarized)
ilog() { timeout 30 docker logs --since "$1" ragflow-go-app-ingestor-1 2>&1 | grep -a "knowledge_compile"; }
# waitfor <seconds> <cmd...>: run cmd every 3 s until it succeeds or the bound passes
waitfor() { local n=$1; shift; local end=$(( $(date +%s) + n )); while [ "$(date +%s)" -lt "$end" ]; do "$@" && return 0; sleep 3; done; return 1; }
[ -f "$O/ids.env" ] && . "$O/ids.env"
