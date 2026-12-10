#!/usr/bin/env bash
# F7: log into the lab admin API (port 9381 in the api netns) and list services. Never prints the password or token.
set -euo pipefail
SECRET=/home/jo/rf/config_go/secrets/admin-bootstrap.env
body=$(python3 -I -c '
import json,sys,base64
pw=None
for line in open(sys.argv[1]):
    if line.startswith("ADMIN_DEFAULT_PASSWORD="):
        pw=line.split("=",1)[1].rstrip("\n").strip().strip("\"").strip("'"'"'")
print(json.dumps({"email":"admin@ragflow.io","password":base64.b64encode(pw.encode()).decode()}))' "$SECRET")
hdr=$(printf '%s' "$body" | timeout 20 docker exec -i ragflow-go-app-api-1 curl -sS -D -  \
  -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:9381/api/v1/admin/login)
code=$(printf '%s' "$hdr" | head -1)
echo "login status: $code"; printf "%s" "$hdr" | tr -d "\r" | awk -F": " "NF>1{print \$1}" | sort -u | tr "\n" " "; echo; printf "%s" "$hdr" | tail -1 | python3 -c "import sys,json; d=json.loads(sys.stdin.read()); print(\"body code\", d.get(\"code\"), d.get(\"message\"))"
tok=$(printf '%s' "$hdr" | tr -d '\r' | awk -F': ' 'tolower($1)=="authorization"{print $2}')
[ -n "$tok" ] || { echo "no token"; exit 1; }
printf 'Authorization: %s\n' "$tok" | timeout 20 docker exec -i ragflow-go-app-api-1 curl -sS -H @- \
  http://127.0.0.1:9381/api/v1/admin/services
echo
