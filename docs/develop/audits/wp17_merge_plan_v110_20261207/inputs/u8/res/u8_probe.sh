#!/bin/bash
# U8 timeline probes (read-only GETs). Usage: u8_probe.sh <label>
set -u
TOK=$(cat /home/jo/rf/config_go/secrets/identity/tcm-copy-api-token)
KB=119fa2d4b2a511f181271de208d4ec14
echo "U8 probes [$1] $(date -u +%FT%TZ) binary $(docker exec ragflow-go-app-api-1 sha256sum /ragflow-go/bin/ragflow_server 2>/dev/null | cut -c1-8)"
q() { echo "GET $1"; timeout 30 docker exec -i ragflow-go-app-api-1 curl -s -H "Authorization: Bearer $TOK" "http://127.0.0.1:9380$1" | python3 -c '
import sys,json
d=json.load(sys.stdin); mode=sys.argv[1]
if mode=="builtins":
    ts=d.get("data") or []
    ts=ts if isinstance(ts,list) else ts.get("templates",ts)
    print(" code",d.get("code"),"kinds",sorted({t.get("kind") for t in ts}))
else:
    print(" ",json.dumps({k:d.get(k) for k in ("code","message")}), json.dumps(d.get("data"))[:200])
' "$2"; }
q /api/v1/compilation-templates/builtins builtins
q "/api/v1/datasets/$KB/compilation/status?kind=timeline" other
q "/api/v1/datasets/$KB/compilation/status?kind=mindmap" other
q "/api/v1/datasets/$KB/artifacts/structure?kind=timeline" other
q "/api/v1/datasets/$KB/artifacts/structure?kind=mindmap" other
