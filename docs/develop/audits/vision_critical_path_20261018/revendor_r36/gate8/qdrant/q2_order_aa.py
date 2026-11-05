import json,urllib.request
C={"key":"knowledge_graph_kwd","match":{"any":["entity","relation"]}}
coll="/collections/ragflow_18ae692a25c011f0b40b0242ac140007"
def post(b):
    r=urllib.request.Request("http://qdrant-go:6333"+coll+"/points/query",data=json.dumps(b).encode(),method="POST",headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(r,timeout=100) as x: return [(p["id"],round(p["score"],6)) for p in json.loads(x.read())["result"]["points"]]
def strip(b):
    for p in b["prefetch"]: p["filter"]["must_not"]=[c for c in p["filter"]["must_not"] if c!=C]
    return b
bodies=json.load(open("/q/bodies.json"))
e=bodies[0]; b=json.loads(e["body"])
print("top-level keys", {k:(v if k!="prefetch" and k!="query" else "...") for k,v in b.items()})
print("query", json.dumps(b["query"])[:200])
for p in b["prefetch"]: print("prefetch", p.get("using"), "limit", p.get("limit"), "params", p.get("params"), "filter", json.dumps(p["filter"])[:400])
for i,e in enumerate(bodies):
    b=json.loads(e["body"]); b["with_payload"]=False; b["with_vector"]=False
    s=strip(json.loads(json.dumps(b)))
    a1,a2,s1,s2=post(b),post(b),post(s),post(s)
    ida=[x for x,_ in a1]; ids=[x for x,_ in s1]
    first=next((k for k in range(len(ida)) if ida[k]!=ids[k]),None)
    print(e["label"][:28].ljust(28), "A/A with", a1==a2, "A/A without", s1==s2, "same id set", set(ida)==set(ids), "overlap", len(set(ida)&set(ids)), "first rank diff", first, "top30 eq", ida[:30]==ids[:30], "top128 eq", ida[:128]==ids[:128])
