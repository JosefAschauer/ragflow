"""r36 gate 8: per turn, the recorded Qdrant requests of two runs side by side (text hybrid bodies compared with the
RC-12 (c) clause removed; resp_bytes includes Qdrant timing, so it is not a result comparator).
Usage: python3 -B store_cmp.py <wt step0_store> <main step0_store>"""
import json,hashlib,sys,collections
C={"key":"knowledge_graph_kwd","match":{"any":["entity","relation"]}}
def strip(n):
    if isinstance(n,dict): return {k:(strip([c for c in v if c!=C]) if k=="must_not" else strip(v)) for k,v in n.items()}
    if isinstance(n,list): return [strip(x) for x in n]
    return n
def load(p):
    out=collections.defaultdict(list)
    for l in open(p):
        r=json.loads(l)
        if r.get("route")!="qdrant": continue
        b=r.get("body") or ""
        nb=json.dumps(strip(json.loads(b)),sort_keys=True) if b else ""
        kind="vision" if "_415b04" in r["path"] else ("docmeta" if "doc_meta" in r["path"] else "text")
        out[r["label"]].append((kind,r["method"],r["path"].rsplit("/",2)[-2:][-1],hashlib.sha256(nb.encode()).hexdigest()[:12],r["resp_bytes"],"prefetch" in b))
    return out
a,b=load(sys.argv[1]),load(sys.argv[2])
tot=collections.Counter()
for lab in a:
    x,y=a[lab],b.get(lab,[])
    # text hybrid searches
    hx=[r for r in x if r[0]=="text" and r[5]]; hy=[r for r in y if r[0]=="text" and r[5]]
    same_req=sum(1 for p,q in zip(hx,hy) if p[3]==q[3]); same_resp=sum(1 for p,q in zip(hx,hy) if p[3]==q[3] and p[4]==q[4])
    tx=[r for r in x if r[0]=="text"]; ty=[r for r in y if r[0]=="text"]
    tsame=sum(1 for p,q in zip(tx,ty) if p[3:5]==q[3:5])
    vx=[r for r in x if r[0]=="vision"]; vy=[r for r in y if r[0]=="vision"]
    vsame=sum(1 for p,q in zip(vx,vy) if p[3:5]==q[3:5])
    print(f"{lab:30s} qdrant {len(x)}/{len(y)}  text-hybrid {len(hx)}/{len(hy)} body-eq(minus clause) {same_req} resp_bytes-eq {same_resp} | all text {len(tx)}/{len(ty)} body+resp eq {tsame} | vision {len(vx)}/{len(vy)} eq {vsame}")
