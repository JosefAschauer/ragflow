import json,urllib.request
coll="/collections/ragflow_18ae692a25c011f0b40b0242ac140007"
def post(b):
    r=urllib.request.Request("http://qdrant-go:6333"+coll+"/points/query",data=json.dumps(b).encode(),method="POST",headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(r,timeout=100) as x: return {p["id"]:round(p["score"],6) for p in json.loads(x.read())["result"]["points"]}
for e in json.load(open("/q/bodies.json")):
    if e["label"] not in ("herpes_table","insomnia_acupoints"): continue
    b={**json.loads(e["body"]),"with_payload":False}
    runs=[post(b) for _ in range(5)]
    print(e["label"],"A/A fused id->score maps (same body, 5 calls): distinct", len({json.dumps(sorted(r.items())) for r in runs}))
    q={**b["prefetch"][0],"with_payload":False}
    ties=len(q)  # placeholder
    d=post(q); vals=list(d.values()); print("  dense leaf: tied scores among", len(vals)-len(set(vals)), "of", len(vals))
