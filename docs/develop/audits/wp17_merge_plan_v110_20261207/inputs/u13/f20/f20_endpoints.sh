#!/usr/bin/env bash
# U13 F20: read-only GETs on the endpoints the v1.1.0 merge changed, on the deployed API (tcm-copy token) and the
# admin API (bootstrap admin, port 9381 in the api netns, as F7). Prints code + top-level data keys; never secrets.
set -uo pipefail
D=$(cd "$(dirname "$0")" && pwd); O=$D/res; mkdir -p "$O"
B=http://127.0.0.1:9380/api/v1
KB=fb3d6b9e7c4811f1b87fb7e4956d8186; LOG=584f865a54024d51906187d19a0070a0   # tcm-copy dataset + its newest DONE log
_tok() { T=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token); case "$T" in Bearer*) printf '%s\n' "$T";; *) printf 'Bearer %s\n' "$T";; esac; }
G() { _tok | timeout 60 docker exec -i ragflow-go-app-api-1 sh -c "read -r T; curl -sS -m 50 -H \"Authorization: \$T\" '$B$1'"; }
S() { python3 -I -c '
import json,sys
d=json.load(open(sys.argv[1])); x=d.get("data")
def shape(v):
    if isinstance(v,dict): return "dict"+str(sorted(v.keys()))
    if isinstance(v,list): return "list[%d]"%len(v)+(" of "+shape(v[0]) if v else "")
    return type(v).__name__
print(sys.argv[2], "code", d.get("code"), d.get("message") if d.get("code") else "", shape(x)[:600])' "$1" "$2"; }
q() { local name=$1 path=$2; G "$path" > "$O/$name.json"; S "$O/$name.json" "$name $path"; }

q providers /providers
PNAME=$(python3 -I -c 'import json,sys;print(next(p["name"] for p in json.load(open(sys.argv[1]))["data"] if p.get("has_instance")))' "$O/providers.json")
q instances_by_name "/providers/$PNAME/instances"
read -r PID IID INAME < <(python3 -I -c 'import json,sys;i=json.load(open(sys.argv[1]))["data"][0];print(i["provider_id"],i["id"],i["instance_name"])' "$O/instances_by_name.json")
echo "provider name=$PNAME id=$PID; instance id=$IID name=$INAME" | tee "$O/ids.txt"
q provider_by_name "/providers/$PNAME"
q provider_by_id "/providers/$PID"
q instances_by_id "/providers/$PID/instances"
q instance_by_ids "/providers/$PID/instances/$IID"
q instance_by_names "/providers/$PNAME/instances/$INAME"
q instance_models_by_ids "/providers/$PID/instances/$IID/models"
q recent_apps /recent-apps
q ingestion_progress "/datasets/$KB/ingestions/$LOG/progress"

# admin API
SECRET=/home/jo/rf/config_go/secrets/admin-bootstrap.env
body=$(python3 -I -c '
import json,sys,base64
pw=None
for line in open(sys.argv[1]):
    if line.startswith("ADMIN_DEFAULT_PASSWORD="):
        pw=line.split("=",1)[1].rstrip("\n").strip().strip("\"").strip("'"'"'")
print(json.dumps({"email":"admin@ragflow.io","password":base64.b64encode(pw.encode()).decode()}))' "$SECRET")
hdr=$(printf '%s' "$body" | timeout 20 docker exec -i ragflow-go-app-api-1 curl -sS -D - -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:9381/api/v1/admin/login)
atok=$(printf '%s' "$hdr" | tr -d '\r' | awk -F': ' 'tolower($1)=="authorization"{print $2}')
[ -n "$atok" ] || { echo "admin login: no token"; exit 1; }
AG() { printf 'Authorization: %s\n' "$atok" | timeout 20 docker exec -i ragflow-go-app-api-1 curl -sS -H @- "http://127.0.0.1:9381/api/v1/admin$1"; }
AG /users > "$O/admin_users.json"; S "$O/admin_users.json" "admin_users /admin/users"
AG "/users?role=admin" > "$O/admin_users_rolequery.json"; S "$O/admin_users_rolequery.json" "admin_users_rolequery /admin/users?role=admin"
AG /users/tcm-copy@lab.invalid > "$O/admin_user_detail.json"; S "$O/admin_user_detail.json" "admin_user_detail /admin/users/tcm-copy@lab.invalid"
python3 -I -c 'import json,sys;d=json.load(open(sys.argv[1]))["data"];L=d if isinstance(d,list) else (d.get("users") or d.get("items") or []);print("role_id present in any user:",any("role_id" in u for u in L),"; count",len(L))' "$O/admin_users.json"
