import json,urllib.request
C={"key":"knowledge_graph_kwd","match":{"any":["entity","relation"]}}
def post(p,b):
    r=urllib.request.Request("http://qdrant-go:6333"+p,data=json.dumps(b).encode(),method="POST",headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(r,timeout=100) as x: return json.loads(x.read())
coll="/collections/ragflow_18ae692a25c011f0b40b0242ac140007"
cnt=post(coll+"/points/count",{"filter":{"must":[{"key":"knowledge_graph_kwd","match":{"any":["entity","relation"]}}]},"exact":True})
cnt1=post(coll+"/points/count",{"filter":{"must":[{"key":"knowledge_graph_kwd","match":{"any":["entity","relation"]}}],"must_not":[{"key":"available_int","range":{"lt":1}}]},"exact":True})
tot=post(coll+"/points/count",{"exact":True})
print("TCM text collection points:",tot["result"]["count"],"entity/relation rows:",cnt["result"]["count"],"of them available_int>=1:",cnt1["result"]["count"])
same=0
for i,e in enumerate(json.load(open("/q/bodies.json"))):
    b=json.loads(e["body"]); s=json.loads(e["body"])
    for p in s["prefetch"]:
        p["filter"]["must_not"]=[c for c in p["filter"]["must_not"] if c!=C]
    for x in (b,s): x["with_payload"]=False; x["with_vector"]=False
    ra=[(p["id"],p["score"]) for p in post(e["path"].replace("/collections/ragflow_18ae692a25c011f0b40b0242ac140007",coll),b)["result"]["points"]]
    rb=[(p["id"],p["score"]) for p in post(coll+"/points/query",s)["result"]["points"]]
    eq=ra==rb; same+=eq
    print(e["label"], "with clause", len(ra), "without", len(rb), "identical ids+scores" if eq else "DIFFER")
print("identical", same, "of", i+1)
