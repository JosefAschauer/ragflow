import json, re, sys, collections
D, G = sys.argv[1], sys.argv[2]
g = json.load(open(G))
recs = {}
for l in open(f"{D}/paid_records.txt"):
    x = json.loads(l)
    if x.get("type") == "turn": recs[x["label"]] = x
TOK = re.compile(r"[a-z0-9À-ɏ]{3,}")
def toks(s): return set(TOK.findall(re.sub(r"<[^>]+>", " ", (s or "").lower())))
def cont(a, b): return len(a & b) / len(a) if a else 0.0
EH = re.compile(r"\[Evidence\s+(\d+),\s*([^\]]+)\]")
res = {}
for lab, info in g.items():
    rec = recs[lab]; ch = rec["persist"]["reference"]["chunks"]; T = set(info["T"])
    blocks = info["blocks"]
    ns = sorted({b["n"] for b in blocks} | {int(k) for k in info["own"]})
    own = {int(k): set(v) for k, v in info["own"].items()}
    single = {n: next(iter(v)) for n, v in own.items() if len(v) == 1}
    claimed = set(single.values())
    multi = {n: v for n, v in own.items() if len(v) > 1 or len(v) == 0}
    print(f"== {lab}: single-own responses={len(single)} ambiguous={ {n: sorted(v) for n, v in multi.items()} }")
    # resolve ambiguous: own = cited image region not claimed by another response (if unique)
    for n, v in multi.items():
        cand = v - claimed
        own_n = next(iter(cand)) if len(cand) == 1 else None
        single[n] = own_n
        print(f"   n={n} cand={sorted(cand)} -> own={own_n}")
    kept, dropped = [], []
    for b in blocks:
        o = single.get(b["n"])
        (kept if (b["region"] == o or b["region"] in T) else dropped).append(b)
    print(f"   simulated parser: kept={len(kept)} ({sum(len(b['text']) for b in kept)} ch) dropped={len(dropped)}")
    # Stage-2 prompt evidence
    src = rec["events"][0] if rec["events"] else rec["data"]
    p = src["prompt"]
    s0 = p.find("Evidence:"); 
    ev = p[s0:]
    ms = list(EH.finditer(ev))
    sblocks = []
    for i, m in enumerate(ms):
        txt = ev[m.end(): ms[i+1].start() if i+1 < len(ms) else len(ev)]
        sblocks.append((int(m.group(1)), m.group(2), txt.strip()))
    # stop at end of evidence: trim last block at first blank-line rule header (heuristic): cap len
    print(f"   Stage-2 prompt: evidence headers={len(ms)}  distinct N={len({b[0] for b in sblocks})}")
    res[lab] = dict(kept=kept, own=single, sblocks=sblocks)
json.dump(res, open(sys.argv[3], "w"))
