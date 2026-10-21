"""Grounding-output analysis for W2a step23c turns (read-only)."""
import json, re, sys, collections
D = sys.argv[1]
H = re.compile(r"\[Region\s+(\d+)\s*(?:\|\s*Page\s+(\d+)\s*)?\|\s*Identifier\s*:\s*(EXPLICIT\s*:\s*.+?|MISSING|NOT_APPLICABLE)\s*\]", re.I)
TOK = re.compile(r"[a-z0-9À-ɏ]{3,}")
def toks(s): return set(TOK.findall(re.sub(r"<[^>]+>", " ", (s or "").lower())))
def norm(s): return re.sub(r"\s+", " ", re.sub(r"[^\w]+", " ", (s or "").lower())).strip()
def cont(a, b):  # fraction of a's tokens found in b
    return len(a & b) / len(a) if a else 0.0
rows = [json.loads(l) for l in open(f"{D}/paid_responses.txt")]
recs = {}
for l in open(f"{D}/paid_records.txt"):
    x = json.loads(l)
    if x.get("type") == "turn": recs[x["label"]] = x
IMGK = ("display_image_id", "display_img_id", "image_id", "img_id", "expansion_image_id")
out = {}
for lab, rec in recs.items():
    ref = rec["persist"]["reference"]; ch = ref["chunks"]
    T = {i for i, c in enumerate(ch) if not any(c.get(k) for k in IMGK)}
    ctok = [toks(c.get("content") or "") for c in ch]
    resp = [r for r in rows if r["label"] == lab and r["row"] == "G"]
    # own region: cited image regions; specs pages for mapping
    specs = ref["multimodal_prompt_image_specs"]
    pages = []
    for s in specs:
        if s["kind"] == "page" and s["page_num"] not in pages: pages.append(s["page_num"])
    blocks = []
    for r in resp:
        c = r.get("content") or ""
        ms = list(H.finditer(c))
        for i, m in enumerate(ms):
            txt = c[m.end(): ms[i+1].start() if i+1 < len(ms) else len(c)].strip()
            if not txt: continue
            blocks.append(dict(n=r["n"], region=int(m.group(1)), page=m.group(2), state=m.group(3)[:60], text=txt))
    # own-region inference: image regions cited by the response
    own = {}
    for r in resp:
        img = {b["region"] for b in blocks if b["n"] == r["n"] and b["region"] not in T}
        own[r["n"]] = img
    tot_chars = sum(len(b["text"]) for b in blocks)
    # duplicates across responses: normalized text, or a block whose 90% tokens contained in a block of another response
    seen = collections.defaultdict(set)
    for b in blocks: seen[norm(b["text"])].add(b["n"])
    dup_exact = [b for b in blocks if len(seen[norm(b["text"])]) > 1]
    btok = [toks(b["text"]) for b in blocks]
    dup_near = []
    for i, b in enumerate(blocks):
        if len(btok[i]) < 8: continue
        for j, o in enumerate(blocks):
            if o["n"] == b["n"]: continue
            if cont(btok[i], btok[j]) >= 0.9: dup_near.append(i); break
    # ownership test
    mis = []
    for i, b in enumerate(blocks):
        reg = b["region"]
        if reg >= len(ch) or len(btok[i]) < 8: continue
        cc = cont(btok[i], ctok[reg])
        best = max(((cont(btok[i], ctok[k]), k) for k in range(len(ch)) if k != reg), default=(0, None))
        b["own_cont"] = round(cc, 2); b["best_other"] = (round(best[0], 2), best[1])
        if cc < 0.5 and best[0] >= 0.8: mis.append(i)
    nT = sum(1 for b in blocks if b["region"] in T)
    print(f"== {lab}: responses={len(resp)} blocks={len(blocks)} chars={tot_chars} text-only-cited blocks={nT} T={sorted(t for t in T if t<len(ch))[:40]}")
    print(f"   exact-dup blocks={len(dup_exact)} chars={sum(len(b['text']) for b in dup_exact)}; near-dup(>=0.9 token containment in another response's block) blocks={len(dup_near)} chars={sum(len(blocks[i]['text']) for i in dup_near)}")
    print(f"   misattributed (own<0.5, other>=0.8): {len(mis)} blocks chars={sum(len(blocks[i]['text']) for i in mis)}")
    for i in mis:
        b = blocks[i]; print(f"     n={b['n']} region={b['region']}{'(T)' if b['region'] in T else ''} page={b['page']} own={b['own_cont']} best={b['best_other']} len={len(b['text'])} :: {b['text'][:70]!r}")
    out[lab] = dict(blocks=blocks, T=sorted(T), own={k: sorted(v) for k, v in own.items()}, mis=mis, dup_near=dup_near)
json.dump(out, open(sys.argv[2], "w"))
