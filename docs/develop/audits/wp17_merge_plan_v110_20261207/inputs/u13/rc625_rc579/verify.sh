#!/usr/bin/env bash
# Gate row 6b (b) verification (plan.md §4): F7 = admin services list shows the ingestor alive on two reads >= 20 s
# apart with an advancing timestamp; F22 = compile-template builtins and wiki-presets non-empty. Read-only GETs plus
# the helper logins (F20 admin login, tcm-copy API token). Prints server rows and list sizes; never secrets.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd); O=$D/res; mkdir -p "$O"
SECRET=/home/jo/rf/config_go/secrets/admin-bootstrap.env
body=$(python3 -I -c '
import json,sys,base64
pw=None
for line in open(sys.argv[1]):
    if line.startswith("ADMIN_DEFAULT_PASSWORD="):
        pw=line.split("=",1)[1].rstrip("\n").strip().strip("\"").strip("'"'"'")
print(json.dumps({"email":"admin@ragflow.io","password":base64.b64encode(pw.encode()).decode()}))' "$SECRET")
hdr=$(printf '%s' "$body" | timeout 20 docker exec -i ragflow-go-app-api-1 curl -sS -D - -o /dev/null -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:9381/api/v1/admin/login)
atok=$(printf '%s' "$hdr" | tr -d '\r' | awk -F': ' 'tolower($1)=="authorization"{print $2}')
[ -n "$atok" ] || { echo "admin login: no token"; exit 1; }
AG() { printf 'Authorization: %s\n' "$atok" | timeout 20 docker exec -i ragflow-go-app-api-1 curl -sS -H @- "http://127.0.0.1:9381/api/v1/admin$1"; }
rows() { python3 -I -c '
import json,sys
d=json.load(open(sys.argv[1])); x=d.get("data")
L=x if isinstance(x,list) else (x or {}).get("services") or (x or {}).get("items") or []
print(sys.argv[2], "code", d.get("code"), "rows", len(L))
for r in L:
    print("  ", {k:r.get(k) for k in r if k not in ("extra","ext")})' "$1" "$2"; }
AG /services > "$O/services_1.json"; date -u +%H:%M:%SZ; rows "$O/services_1.json" read1
sleep 21
AG /services > "$O/services_2.json"; date -u +%H:%M:%SZ; rows "$O/services_2.json" read2

B=http://127.0.0.1:9380/api/v1
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
G() { _tok | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" '$B$1'"; }
lst() { python3 -I -c '
import json,sys
d=json.load(open(sys.argv[1])); x=d.get("data")
n=len(x) if isinstance(x,list) else None
ids=[(e.get("id") or e.get("name") or e.get("kind")) for e in x] if isinstance(x,list) else x
print(sys.argv[2], "code", d.get("code"), "len", n, ids)' "$1" "$2"; }
G /compilation-templates/builtins > "$O/builtins.json"; lst "$O/builtins.json" builtins
G /compilation-templates/wiki-presets > "$O/wiki_presets.json"; lst "$O/wiki_presets.json" wiki-presets
G "/pipelines?type=builtin" > "$O/pipelines_builtin.json"; lst "$O/pipelines_builtin.json" pipelines-builtin
