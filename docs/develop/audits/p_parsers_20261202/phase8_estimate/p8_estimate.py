import json, random, statistics as st, sys, collections as C
# Phase 8 estimate: deterministic arithmetic over the probe outputs (host, python3 -I). argv: scratch dir holding
# p8_docs.json, p8_points.jsonl, areas.json (from p8_points_area.py); and the smoke points file. Prints counts and $.
S, SMOKE = sys.argv[1], sys.argv[2]
docs = {x[0]: x for x in json.load(open(f"{S}/p8_docs.json"))}
npts = C.Counter(p[1] for l in open(f"{S}/p8_points.jsonl") for p in json.loads(l).get("points", []) if p[1])
areas = json.load(open(f"{S}/areas.json"))  # [doc_id, area pt^2, position hash], figure points of gated docs
pdf_figs = {(a[0], a[2]): a[1] for a in areas if docs[a[0]][3] == "naive" and docs[a[0]][4] == "pdf"}
per = C.Counter(d for d, _ in pdf_figs)
print(f"PDF figure points {sum(1 for a in areas if docs[a[0]][3] == 'naive')}, distinct figures {len(pdf_figs)}")

# Paid scope in the lab today: naive DeepDOC PDFs; book/picture/doc/docx/md are refused by parser (ENUMERATION.md:56).
def pdfs(tenant, active_only, exclude=()):
    return [d for d in docs.values() if d[2] == tenant and d[3] == "naive" and d[4] == "pdf"
            and (d[5] == "1" or not active_only) and d[0] not in exclude]

sample = [d for d in pdfs("18ae692a", False) if npts[d[0]]]
f = [per[d[0]] for d in sample]
mbs = [d[8] / 1e6 for d in sample]
rate_doc, rate_mb = sum(f) / len(f), sum(f) / sum(mbs)
rng = random.Random(20261204)
boot_doc, boot_mb = [], []
for _ in range(10000):
    idx = [rng.randrange(len(sample)) for _ in sample]
    boot_doc.append(sum(f[i] for i in idx) / len(idx))
    boot_mb.append(sum(f[i] for i in idx) / max(sum(mbs[i] for i in idx), 1e-9))
q = lambda xs, p: sorted(xs)[int(p * len(xs))]
doc_lo, doc_hi = q(boot_doc, .05), q(boot_doc, .95)
mb_lo, mb_hi = q(boot_mb, .05), q(boot_mb, .95)
print(f"sample: {len(sample)} parsed gated PDFs (not random), {sum(f)} figures, per-doc median {st.median(f)} "
      f"mean {rate_doc:.1f} (bootstrap 90% {doc_lo:.1f}-{doc_hi:.1f}), per-MB {rate_mb:.2f} (90% {mb_lo:.2f}-{mb_hi:.2f})")

chat7 = {d[0] for d in pdfs("18ae692a", True) if d[9] or d[10]}

def figures(ds):
    unparsed = [d for d in ds if not npts[d[0]]]
    measured = sum(per[d[0]] for d in ds if npts[d[0]])
    n, umb = len(unparsed), sum(d[8] for d in unparsed) / 1e6
    return {"docs": len(ds), "unparsed": n, "measured": measured,
            "low": measured + min(doc_lo * n, mb_lo * umb), "mid": measured + rate_doc * n,
            "mid_mb": measured + rate_mb * umb, "high": measured + max(doc_hi * n, mb_hi * umb)}

# Tokens per call: prompt ~700 (2,982 chars, read); image = crop area at zoom 3 over 32-px patches (area measured,
# tokenization assumed); output 150/300/600 (stored VLM text mean ~280 tok, read); reasoning 0/1,000/2,000 (assumed).
img = sorted(a * 9 / 1024 for a in pdf_figs.values())
img_med, img_mean, img_p95 = st.median(img), st.mean(img), img[int(.95 * len(img))]
PRICE = {"deepinfra": (0.387, 0.783), "xiaomi": (0.435, 0.87), "primalabs": (2.64, 5.28), "qwen": (0.21, 1.9)}
call = lambda p, tin, tout: (tin * PRICE[p][0] + tout * PRICE[p][1]) / 1e6
per_call = {"low": call("deepinfra", 700 + img_med, 150), "mid": call("xiaomi", 700 + img_mean, 300),
            "mid+reasoning": call("xiaomi", 700 + img_mean, 1300), "high": call("xiaomi", 700 + img_p95, 2600),
            "high-primalabs": call("primalabs", 700 + img_p95, 2600)}
print(f"image tokens (PDF figures): median {img_med:.0f} mean {img_mean:.0f} p95 {img_p95:.0f}")
print("per call $: " + ", ".join(f"{k} {v:.5f}" for k, v in per_call.items()))

# Smoke fit: the same model on the smoke's two figures at qwen's price, against the billed $0.00081053.
pts = [json.loads(l.split(" ", 1)[1]) for l in open(SMOKE) if '"table"' in l]
tin = sum(700 + sum((q[2]-q[1]) * (q[4]-q[3]) for q in p["position_int"]) * 9 / 1024 for p in pts)
tout = sum(len(p["content_with_weight"]) / 4 for p in pts)
pred = call("qwen", tin, tout)
print(f"smoke fit: predicted ${pred:.6f} (in {tin:.0f} tok, out ~{tout:.0f} tok) vs billed $0.00081053, ratio {pred/0.00081053:.2f}")

rows = [
    ("mimo, only what production has parsed (23 PDFs)", figures([d for d in pdfs("18ae692a", True) if npts[d[0]]])),
    ("mimo, active, Q-C yes (7 chat docs out)", figures(pdfs("18ae692a", True, chat7))),
    ("mimo, active, Q-C no", figures(pdfs("18ae692a", True))),
    ("mimo, all", figures(pdfs("18ae692a", False))),
    ("mimo, the 7 chat docs alone", figures([docs[d] for d in chat7])),
    ("qwen (3d85f46a), active", figures(pdfs("3d85f46a", True))),
]
for name, r in rows:
    if "qwen" in name:
        c = {"low": call("qwen", 700 + img_med, 150), "mid": call("qwen", 700 + img_mean, 300),
             "mid+reasoning": call("qwen", 700 + img_mean, 300), "high": call("qwen", 700 + img_p95, 600),
             "high-primalabs": call("qwen", 700 + img_p95, 600)}
    else:
        c = per_call
    print(f"{name}: docs {r['docs']} (unparsed {r['unparsed']}, measured figures {r['measured']}); figures low "
          f"{r['low']:.0f} mid {r['mid']:.0f} (per-MB {r['mid_mb']:.0f}) high {r['high']:.0f}; $ low "
          f"{r['low']*c['low']:.1f} mid {r['mid']*c['mid']:.1f} mid+reasoning {r['mid']*c['mid+reasoning']:.1f} "
          f"high {r['high']*c['high']:.1f} (x3 attempts {3*r['high']*c['high']:.0f}; primalabs-routed high "
          f"{r['high']*c['high-primalabs']:.0f})")
