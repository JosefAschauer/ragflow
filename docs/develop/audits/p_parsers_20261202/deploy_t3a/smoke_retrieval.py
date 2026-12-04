import json, sys, time, urllib.request
tok = open("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read().strip()
API = "http://127.0.0.1:13000/api/v1"
def call(m, p, b=None):
    r = urllib.request.Request(API + p, data=json.dumps(b).encode() if b else None, method=m,
                               headers={"Content-Type": "application/json", "Authorization": "Bearer " + tok})
    with urllib.request.urlopen(r, timeout=300) as resp:
        return resp.status, json.loads(resp.read())
_, ds = call("GET", "/datasets?page_size=100")
names = {d["name"]: d["id"] for d in ds["data"]}
Q = {"Psychology": "What is cognitive dissonance?", "music": "What is a chord progression?", "TCM": "What is qi stagnation?"}
for n, q in Q.items():
    t = time.time()
    st, body = call("POST", "/retrieval", {"question": q, "dataset_ids": [names[n]]})
    print(json.dumps({"name": n, "http": st, "code": body.get("code"), "chunks": len((body.get("data") or {}).get("chunks") or []), "s": round(time.time() - t, 1)}))
