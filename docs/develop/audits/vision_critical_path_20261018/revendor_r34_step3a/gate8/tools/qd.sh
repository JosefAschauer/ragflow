#!/usr/bin/env bash
# qd.sh METHOD PATH [JSON]  -- lab qdrant-go only (network ragflow-go-lab_qdrant-go-private); reads only by convention
set -euo pipefail
timeout 120 docker run --rm -i --pull never --network ragflow-go-lab_qdrant-go-private --user 1000:1000 --read-only --cap-drop ALL \
  --security-opt no-new-privileges --entrypoint /usr/bin/python3 ragflow-go-lab-app:local -B -I -c '
import json,sys,urllib.request,urllib.error
m,p=sys.argv[1],sys.argv[2]; b=sys.argv[3].encode() if len(sys.argv)>3 else None
r=urllib.request.Request("http://qdrant-go:6333"+p,data=b,method=m,headers={"Content-Type":"application/json"})
try:
  with urllib.request.urlopen(r,timeout=100) as x: print(x.status); print(x.read().decode())
except urllib.error.HTTPError as e: print(e.code); print(e.read().decode()[:500])
' "$@"
