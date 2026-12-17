#!/usr/bin/env bash
# RC-787 lab deploy smoke (merge_plan.md §4): one retrieval per test dataset, one dataset delete and one
# inactive-user delete on throwaway data, then a log scan. Tokens and passwords are read from files or generated,
# never printed. All HTTP goes through the api container (API :9380, admin :9381).
set -uo pipefail
S=${SCRATCH:?set SCRATCH to a scratch directory}
API=ragflow-go-app-api-1
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
# req AUTHLINE METHOD URL [BODY] -> body in $S/out.bin, prints "http time"
req() {
  { printf '%s\n' "$1"; printf '%s\n' "${4:-}"; } | timeout 120 docker exec -i $API sh -c '
    read -r T; read -r B
    if [ -n "$B" ]; then printf "%s" "$B" | curl -sS -m 110 -o /tmp/rc787_r.bin -w "%{http_code} %{time_total}" -X '"$2"' -H "Authorization: $T" -H "Content-Type: application/json" --data-binary @- "'"$3"'"
    else curl -sS -m 110 -o /tmp/rc787_r.bin -w "%{http_code} %{time_total}" -X '"$2"' -H "Authorization: $T" "'"$3"'"; fi'
  echo
  timeout 30 docker exec $API cat /tmp/rc787_r.bin > "$S/out.bin"
}
js() { python3 -I -c "import json,sys; d=json.load(open('$S/out.bin')); $1"; }
UAPI=http://127.0.0.1:9380/api/v1
AAPI=http://127.0.0.1:9381/api/v1/admin
MYSQL() { timeout 60 docker exec ragflow-go-stack-mysql-go-1 sh -c 'mysql -N -uroot -p"$(cat $MYSQL_ROOT_PASSWORD_FILE)" ragflow_go -e "$0" 2>&1 | grep -v Warning' "$1"; }

echo "== Retrieval smoke $(date -u +%FT%TZ)"
smoke() {
  local body; body=$(python3 -I -c 'import json,sys; print(json.dumps({"dataset_ids":[sys.argv[1]],"question":sys.argv[2]}))' "$2" "$3")
  local h; h=$(req "$(_tok)" POST $UAPI/retrieval "$body")
  echo "$1: http/time $h; $(js 'x=d.get("data") or {}; ch=x.get("chunks") or []; print("code",d.get("code"),"chunks",len(ch),"docs",len({c.get("document_id") for c in ch}))')"
}
smoke music fb3d6b9e7c4811f1b87fb7e4956d8186 "Welche Wirkung hat Akupunktur?"
smoke Psychology 119fa2d4b2a511f181271de208d4ec14 "What is cognitive dissonance?"
smoke TCM 415b04a62bad11f1b4cf95d41b044d0b "Welche Wirkung hat Akupunktur?"

echo "== Dataset delete (throwaway, tcm-copy tenant)"
NAME="rc787-smoke-ds-$(date -u +%H%M%S)"
h=$(req "$(_tok)" POST $UAPI/datasets "{\"name\":\"$NAME\"}")
DS=$(js 'print((d.get("data") or {}).get("id",""))')
echo "create $NAME: http/time $h; code $(js 'print(d.get("code"), d.get("message",""))'); id $DS"
if [ -n "$DS" ]; then
  h=$(req "$(_tok)" DELETE $UAPI/datasets "{\"ids\":[\"$DS\"]}")
  echo "delete: http/time $h; $(js 'print("code",d.get("code"),"message",d.get("message",""),"data",json.dumps(d.get("data"))[:200])')"
  echo "rows left (kb, kc, backlog, inflight): $(MYSQL "SELECT (SELECT COUNT(*) FROM knowledgebase WHERE id='$DS'),(SELECT COUNT(*) FROM knowledge_compile_docs WHERE dataset_id='$DS'),(SELECT COUNT(*) FROM knowledge_compile_docs_backlog WHERE dataset_id='$DS'),(SELECT COUNT(*) FROM knowledge_compile_docs_inflight WHERE dataset_id='$DS')")"
fi

echo "== Inactive-user delete (throwaway user owning one dataset)"
SECRET=/home/jo/rf/config_go/secrets/admin-bootstrap.env
abody=$(python3 -I -c '
import json,sys,base64
pw=None
for line in open(sys.argv[1]):
    if line.startswith("ADMIN_DEFAULT_PASSWORD="):
        pw=line.split("=",1)[1].rstrip("\n").strip().strip("\"").strip("'"'"'")
print(json.dumps({"email":"admin@ragflow.io","password":base64.b64encode(pw.encode()).decode()}))' "$SECRET")
hdr=$(printf '%s' "$abody" | timeout 20 docker exec -i $API curl -sS -D - -o /dev/null -H 'Content-Type: application/json' --data-binary @- $AAPI/login)
ATOK=$(printf '%s' "$hdr" | tr -d '\r' | awk -F': ' 'tolower($1)=="authorization"{print $2}')
[ -n "$ATOK" ] || { echo "admin login: no token"; exit 1; }
UEMAIL="rc787-smoke-$(date -u +%H%M%S)@example.invalid"
UPW="Smoke!$(python3 -I -c 'import secrets; print(secrets.token_hex(8))')"   # '!' keeps it non-base64: stored as given
ub=$(python3 -I -c 'import json,sys; print(json.dumps({"username":sys.argv[1],"password":sys.argv[2],"role":"user","nickname":"rc787smoke"}))' "$UEMAIL" "$UPW")
h=$(req "$ATOK" POST $AAPI/users "$ub")
echo "admin create user: http/time $h; code $(js 'print(d.get("code"), d.get("message",""))')"
lb=$(python3 -I -c 'import json,sys; print(json.dumps({"email":sys.argv[1],"password":sys.argv[2]}))' "$UEMAIL" "$UPW")
uhdr=$(printf '%s' "$lb" | timeout 20 docker exec -i $API curl -sS -D - -o /dev/null -H 'Content-Type: application/json' --data-binary @- $UAPI/auth/login)
UTOK=$(printf '%s' "$uhdr" | tr -d '\r' | awk -F': ' 'tolower($1)=="authorization"{print $2}')
UDS=""
if [ -n "$UTOK" ]; then
  h=$(req "$UTOK" POST $UAPI/datasets '{"name":"rc787-smoke-user-ds"}')
  UDS=$(js 'print((d.get("data") or {}).get("id",""))')
  echo "user login OK; create dataset: http/time $h; code $(js 'print(d.get("code"), d.get("message",""))'); id $UDS"
else
  echo "user login: no token (user delete still runs, with no dataset)"
fi
h=$(req "$ATOK" DELETE "$AAPI/users/$UEMAIL")
echo "delete while active (expect refusal): http/time $h; $(js 'print("code",d.get("code"),"message",d.get("message",""))')"
h=$(req "$ATOK" PUT "$AAPI/users/$UEMAIL/activate" '{"activate_status":"off"}')
echo "deactivate: http/time $h; code $(js 'print(d.get("code"), d.get("message",""))')"
h=$(req "$ATOK" DELETE "$AAPI/users/$UEMAIL")
echo "delete inactive: http/time $h; $(js 'print("code",d.get("code"),"message",(d.get("message") or "")[:300].replace(chr(10)," | "))')"
echo "rows left (user, kb, kc): $(MYSQL "SELECT (SELECT COUNT(*) FROM user WHERE email='$UEMAIL'),(SELECT COUNT(*) FROM knowledgebase WHERE id='${UDS:-none}'),(SELECT COUNT(*) FROM knowledge_compile_docs WHERE dataset_id='${UDS:-none}')")"

echo "== Log scan (byte drift|traceback|panic) $(date -u +%FT%TZ)"
for s in api ingestor admin; do
  c=ragflow-go-app-$s-1
  L=$(timeout 30 docker logs "$c" 2>&1)
  echo "$s: lines=$(printf '%s\n' "$L" | wc -l) hits=$(printf '%s\n' "$L" | grep -ciE 'byte drift|traceback|panic') errors=$(printf '%s\n' "$L" | awk -F'\t' '$2=="error"||$2=="fatal"||$2=="dpanic"' | wc -l) restarts=$(timeout 10 docker inspect -f '{{.RestartCount}}' "$c")"
done
