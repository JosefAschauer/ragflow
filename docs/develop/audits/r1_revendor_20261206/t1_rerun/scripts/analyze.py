"""analyze.py <label> <expect alpha> <expect beta>: per-caption chunks (lab + oracle), prompt context words per request."""
import json, sys, base64, hashlib
N = "/tmp/claude-1000/s/857855589244/scratchpad"; T = "/home/jo/rf/ragflow_go/.runtime/chat-stub/transcripts"
L, ea, eb = sys.argv[1:4]
def chunks(side):
    d = json.load(open(f"{N}/{L}-{side}/export/text_points.json"))
    out = {}
    for pid, p in d.items():
        pl = p.get("payload", p); c = pl.get("content_with_weight", "")
        key = "alpha" if "Figure 1." in c else "beta" if "Figure 2." in c else "text"
        out.setdefault(key, []).append((pl.get("position_int"), c))
    return out
res = {}
for side in ("lab", "oracle"):
    ch = chunks(side); res[side] = ch
    for k in ("alpha", "beta", "text"):
        for pos, c in ch.get(k, []):
            print(f"{side:6} {k:5} n={len(ch.get(k, []))} pos={pos} desc_alpha={'DESC-ALPHA' in c} desc_beta={'DESC-BETA' in c} desc_default={'DESC-DEFAULT' in c} desc_other={'DESC-OTHER' in c}")
            if k != "text": print("        ", c.replace("\n", " | ")[:260])
same = all(sorted(map(json.dumps, res["lab"].get(k, []))) == sorted(map(json.dumps, res["oracle"].get(k, []))) for k in ("alpha", "beta", "text"))
print("lab==oracle per caption:", same)
for run in (f"t1-{L}-lab", f"t1-{L}-oracle"):
    try: lines = open(f"{T}/{run}.bodies.jsonl").readlines()
    except FileNotFoundError: continue
    for line in lines:
        d = json.loads(line); txt = ""; img = b""
        for m in d["body"]["messages"]:
            for p in (m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]):
                if p.get("type") == "text": txt += p["text"]
                else: img = base64.b64decode(p["image_url"]["url"].split(",", 1)[1])
        print(f"{run} seq={d['seq']} alpha_section={'alpha section' in txt} beta_section={'beta section' in txt} ALPHAMARK={'ALPHAMARK' in txt} BETAMARK={'BETAMARK' in txt} img={hashlib.sha256(img).hexdigest()[:12]}")
