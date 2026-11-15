#!/usr/bin/env bash
# Deactivate and delete throwaway lab users through the admin API; prints the result codes and messages only.
set -u
ADM=http://172.31.250.11:9381/api/v1/admin
W=$(mktemp -d); trap 'rm -rf "$W"' EXIT; umask 077
python3 -I -c "import json,sys,base64; print(json.dumps({'email':'admin@ragflow.io','password':base64.b64encode(sys.argv[1].encode()).decode()}))" \
  "$(sed -n 's/^ADMIN_DEFAULT_PASSWORD=//p' /home/jo/rf/config_go/secrets/admin-bootstrap.env)" > "$W/al.json"
curl -s -m 30 -D "$W/h" -o /dev/null -H 'Content-Type: application/json' -d @"$W/al.json" $ADM/login
printf 'Authorization: %s\n' "$(sed -n 's/^[Aa]uthorization: *//p' "$W/h" | tr -d '\r')" > "$W/ah"
for u in "$@"; do
  curl -s -m 30 -H @"$W/ah" -X PUT -H 'Content-Type: application/json' -d '{"activate_status":"off"}' $ADM/users/$u/activate | python3 -I -c "import sys,json; d=json.load(sys.stdin); print('deactivate', sys.argv[1], d.get('code'))" "$u"
  curl -s -m 300 -H @"$W/ah" -X DELETE $ADM/users/$u | python3 -I -c "import sys,json; d=json.load(sys.stdin); print('delete', sys.argv[1], d.get('code'), d.get('message')); print(d.get('data'))" "$u"
done
