import json,urllib.request
C={"key":"knowledge_graph_kwd","match":{"any":["entity","relation"]}}
coll="/collections/ragflow_18ae692a25c011f0b40b0242ac140007"
def post(b):
    r=urllib.request.Request("http://qdrant-go:6333"+coll+"/points/query",data=json.dumps(b).encode(),method="POST",headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(r,timeout=100) as x: return json.loads(x.read())["result"]["points"]
def leaves(b):
    # each prefetch leaf alone (no fusion), ids with scores
    out=[]
    for p in b["prefetch"]:
        q={k:v for k,v in p.items()}; q["with_payload"]=False; q["with_vector"]=False
        out.append({x["id"]:round(x["score"],5) for x in post(q)})
    return out
def strip(b):
    for p in b["prefetch"]: p["filter"]["must_not"]=[c for c in p["filter"]["must_not"] if c!=C]
    return b
tot_eq=0
for e in json.load(open("/q/bodies.json")):
    b=json.loads(e["body"]); s=strip(json.loads(e["body"]))
    fw=[ (x["id"],round(x["score"],6)) for x in post({**b,"with_payload":False})]
    fs=[ (x["id"],round(x["score"],6)) for x in post({**s,"with_payload":False})]
    lw,ls=leaves(b),leaves(s)
    fused_map_eq = dict(fw)==dict(fs)
    leaf_eq=[lw[i]==ls[i] for i in range(len(lw))]
    # tie-insensitive ranking: sort by (-score,id)
    canon=lambda r: sorted(r,key=lambda t:(-t[1],t[0]))
    tot_eq += fused_map_eq and all(leaf_eq)
    print(e["label"][:28].ljust(28),"fused id->score equal",fused_map_eq,"| canonical order equal",canon(fw)==canon(fs),"| leaf id->score equal (dense,sparse)",leaf_eq,"| leaf sizes",[len(x) for x in lw])
print("equal", tot_eq, "of 13")
