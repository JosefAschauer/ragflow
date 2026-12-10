#!/usr/bin/env bash
# U13 F9 (R43): runtime proof of the merged binary's Save path (handler/dataset_artifact.go UpdateArtifact ->
# fileCommitSvc.RecordPageEdit, beside the !ee no-op seam). One body change on entity/org/kestrel-labs of the F9 fixture.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd); O=$D/res; . "$O/ids.env"
B=http://127.0.0.1:9380/api/v1; P=entity/org/kestrel-labs
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
AJ() { local m=$1 p=$2 f=${3:-/dev/null}; { _tok; cat "$f"; } | timeout 120 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 100 -X $m -H \"Authorization: \$T\" -H 'Content-Type: application/json' --data-binary @- '$B$p'"; }
SQL() { timeout 60 docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go' <<< "$1"; }

SQL "SELECT id, parent_id, title, comments, author_id, file_count FROM file_commit WHERE folder_id='$KB' ORDER BY create_time;" > "$O/commits_before.txt"
AJ GET "/datasets/$KB/commits?slug=$P" > "$O/commits_api_before.json"
AJ GET "/datasets/$KB/artifacts/$P" > "$O/page_before.json"
timeout 20 docker exec ragflow-go-chat-stub-chat-stub-1 /lab-python/bin/python -B /stub/chat_stub.py ctl state > "$O/stub_before.txt" 2>&1
python3 -I - "$O" <<'EOF'
import json,sys
o=sys.argv[1]; d=json.load(open(o+'/page_before.json'))['data']
body=d.get('content_md') or d.get('content_md_rendered') or ''
json.dump({'content_md': body.rstrip('\n')+'\n\nKestrel Labs was founded to study small turbines.\n','comments':'u13 f9 save 1'},open(o+'/put_req.json','w'))
print('before keys', sorted(d.keys())[:20], 'body chars', len(body))
EOF
SINCE=$(date -u +%FT%T.%NZ)
AJ PUT "/datasets/$KB/artifacts/$P" "$O/put_req.json" > "$O/put_resp.json"
sleep 20
UNTIL=$(date -u +%FT%T.%NZ)
SQL "SELECT id, parent_id, title, comments, author_id, file_count FROM file_commit WHERE folder_id='$KB' ORDER BY create_time;" > "$O/commits_after.txt"
SQL "SELECT i.commit_id, i.file_id, i.operation, i.slug_kwd, i.page_type_kwd, i.content_after_storage, LENGTH(i.diff) FROM file_commit_item i JOIN file_commit c ON c.id=i.commit_id WHERE c.folder_id='$KB' AND c.comments='u13 f9 save 1';" > "$O/commit_items_after.txt"
AJ GET "/datasets/$KB/commits?slug=$P" > "$O/commits_api_after.json"
AJ GET "/datasets/$KB/artifacts/$P" > "$O/page_after.json"
timeout 20 docker exec ragflow-go-chat-stub-chat-stub-1 /lab-python/bin/python -B /stub/chat_stub.py ctl state > "$O/stub_after.txt" 2>&1
timeout 60 rtk proxy docker logs --since "$SINCE" --until "$UNTIL" ragflow-go-app-api-1 > "$O/api_window.txt" 2>&1
echo "== put"; head -c 300 "$O/put_resp.json"; echo
echo "== commits before"; cat "$O/commits_before.txt"; echo "== commits after"; cat "$O/commits_after.txt"
echo "== items"; cat "$O/commit_items_after.txt"
echo "== api list before/after"; python3 -I -c "
import json,sys
for f in sys.argv[1:]:
    d=json.load(open(f)); x=d.get('data'); print(f.split('/')[-1], d.get('code'), json.dumps(x)[:400])" "$O/commits_api_before.json" "$O/commits_api_after.json"
echo "== stub"; cat "$O/stub_before.txt" "$O/stub_after.txt"
echo "== api log"; grep -ci "failed to record wiki page edit commit" "$O/api_window.txt"; grep -ciE "panic|traceback|byte drift" "$O/api_window.txt"; wc -l < "$O/api_window.txt"
