import json, statistics as st, sys, collections as C
# Phase 8 estimate: deterministic arithmetic over the probe outputs (host, python3 -I). argv: scratch dir holding
# p8_docs.json, p8_points.jsonl, p8_classes.json, areas.json. Prints only counts and dollars.
S = sys.argv[1]
docs = {x[0]: x for x in json.load(open(f"{S}/p8_docs.json"))}
pts = [p for l in open(f"{S}/p8_points.jsonl") for p in json.loads(l).get("points", [])]
cl = json.load(open(f"{S}/p8_classes.json"))
npts = C.Counter(p[1] for p in pts if p[1])
fig = [p for p in cl if p[1] in docs and (p[2] == "image" or (p[2] == "table" and not p[3]))]
per = C.Counter(p[1] for p in fig)

# Paid scope in the lab today: naive PDFs (DeepDOC); book/picture/doc/docx/md are refused by parser (ENUMERATION.md:56).
def pdfs(tenant, active_only, exclude=()):
    return [d for d in docs.values() if d[2] == tenant and d[3] == "naive" and d[4] == "pdf"
            and (d[5] == "1" or not active_only) and d[0] not in exclude]

sample = [d for d in pdfs("18ae692a", False) if npts[d[0]]]
f = [per[d[0]] for d in sample]
mb = sum(d[8] for d in sample) / 1e6
rate_doc_median, rate_doc_mean, rate_mb = st.median(f), sum(f) / len(f), sum(f) / mb
print(f"sample: {len(sample)} parsed gated PDFs, {sum(f)} figures, per-doc median {rate_doc_median} mean {rate_doc_mean:.1f}, per-MB {rate_mb:.2f}")

chat7 = {d[0] for d in pdfs("18ae692a", True) if d[9] or d[10]}
print(f"chat documents in the figure gate: {len(chat7)}, {sum(docs[d][8] for d in chat7)/1e6:.0f} MB")

def figures(ds):
    unparsed = [d for d in ds if not npts[d[0]]]
    measured = sum(per[d[0]] for d in ds if npts[d[0]])
    umb = sum(d[8] for d in unparsed) / 1e6
    return {"docs": len(ds), "unparsed": len(unparsed), "measured": measured,
            "low": measured + rate_doc_median * len(unparsed),
            "mid": measured + rate_doc_mean * len(unparsed),
            "high": measured + rate_mb * umb}

# Per-call cost brackets ($). Inputs: prompt ~700 tok (2,982 chars, read); image tokens from crop area (measured,
# 32-px patch assumed); output 150/300/600 (stored mean 1,133 chars ~ 280 tok, read); reasoning 0/0/2,000 (assumed).
area = sorted(x[1] * 9 / 1024 for x in json.load(open(f"{S}/areas.json")))
img_mean, img_med, img_p95 = st.mean(area), st.median(area), area[int(.95 * len(area))]
PRICE = {"deepinfra": (0.387, 0.783), "xiaomi": (0.435, 0.87), "primalabs": (2.64, 5.28), "qwen": (0.21, 1.9)}
def call(p, tin, tout):
    return (tin * PRICE[p][0] + tout * PRICE[p][1]) / 1e6
per_call = {
    "low": call("deepinfra", 700 + img_med, 150),
    "mid": call("xiaomi", 700 + img_mean, 300),
    "mid+reasoning": call("xiaomi", 700 + img_mean, 300 + 1000),
    "high": call("xiaomi", 700 + img_p95, 600 + 2000),
    "high-provider": call("primalabs", 700 + img_p95, 600 + 2000),
}
print(f"image tokens: median {img_med:.0f} mean {img_mean:.0f} p95 {img_p95:.0f}")
print("per call $: " + ", ".join(f"{k} {v:.5f}" for k, v in per_call.items()))

rows = [
    ("mimo, active, Q-C yes (7 chat docs out)", figures(pdfs("18ae692a", True, chat7))),
    ("mimo, active, Q-C no", figures(pdfs("18ae692a", True))),
    ("mimo, all", figures(pdfs("18ae692a", False))),
    ("mimo, the 7 chat docs alone", figures([docs[d] for d in chat7])),
    ("qwen (3d85f46a), active", figures(pdfs("3d85f46a", True))),
]
for name, r in rows:
    q = "qwen" if "qwen" in name else None
    lo = r["low"] * (call("qwen", 700 + img_med, 150) if q else per_call["low"])
    mid = r["mid"] * (call("qwen", 700 + img_mean, 300) if q else per_call["mid"])
    midr = r["mid"] * per_call["mid+reasoning"] if not q else mid
    hi = r["high"] * (call("qwen", 700 + img_p95, 600) if q else per_call["high"])
    print(f"{name}: docs {r['docs']} (unparsed {r['unparsed']}), figures low {r['low']:.0f} mid {r['mid']:.0f} "
          f"high {r['high']:.0f}; $ low {lo:.0f} mid {mid:.0f} mid+reasoning {midr:.0f} high {hi:.0f} "
          f"(x3 attempts worst {hi*3:.0f}; primalabs-routed high {r['high']*per_call['high-provider']:.0f})")
