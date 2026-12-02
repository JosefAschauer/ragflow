#!/bin/bash
# qscroll.sh <tenant> <doc_id>: payload summary of the lab points of one document (read-only)
docker run --rm --network ragflow-go-lab_qdrant-go-private --entrypoint /usr/bin/python3 ragflow-go-lab-builder:local -c '
import json, sys, urllib.request
def call(m, p, b=None):
    r = urllib.request.Request("http://qdrant-go:6333"+p, data=json.dumps(b).encode() if b else None, method=m, headers={"Content-Type":"application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=60).read())
for c in [c["name"] for c in call("GET","/collections")["result"]["collections"] if sys.argv[1] in c["name"]]:
    res=call("POST",f"/collections/{c}/points/scroll",{"limit":50,"with_payload":True,"with_vector":False,"filter":{"must":[{"key":"doc_id","match":{"value":sys.argv[2]}}]}})
    for p in res["result"]["points"]:
        pl=p["payload"]; print(c, json.dumps({k:pl.get(k) for k in ("doc_type_kwd","position_int","content_with_weight")})[:900])
' "$@"
