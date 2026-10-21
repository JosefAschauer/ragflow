"""Same metric on lab turn records and production cases: used_excerpts blocks vs reference chunks."""
import json, re, sys, glob, datetime
TOK = re.compile(r"[a-z0-9À-ɏ]{3,}")
def toks(s): return set(TOK.findall(re.sub(r"<[^>]+>", " ", (s or "").lower())))
def cont(a, b): return len(a & b) / len(a) if a else 0.0
EH = re.compile(r"\[Evidence\s+(\d+),\s*([^\]]+)\]")
def analyse(name, ref):
    ch = ref["chunks"]; ue = ref["turn_state"].get("used_excerpts") or ""
    ms = list(EH.finditer(ue)); bl = []
    for i, m in enumerate(ms):
        bl.append((int(m.group(1)), m.group(2), ue[m.end(): ms[i+1].start() if i+1 < len(ms) else len(ue)].strip()))
    ct = [toks(c.get("content") or "") for c in ch]
    bt = [toks(b[2]) for b in bl]
    dup = mis = dupch = misch = 0
    for i, b in enumerate(bl):
        if len(bt[i]) < 8: continue
        if any(j != i and bl[j][0] != b[0] and cont(bt[i], bt[j]) >= 0.9 for j in range(len(bl))):
            dup += 1; dupch += len(b[2])
        if b[0] < len(ch):
            own = cont(bt[i], ct[b[0]])
            best = max((cont(bt[i], ct[k]) for k in range(len(ch)) if k != b[0]), default=0)
            if own < 0.5 and best >= 0.8: mis += 1; misch += len(b[2])
    tot = sum(len(b[2]) for b in bl)
    print(f"{name:55s} blocks={len(bl):3d} distinctN={len({b[0] for b in bl}):2d} chars={tot:6d} dup_other_N={dup:3d} ({dupch:6d}ch) misattr={mis:3d} ({misch:6d}ch)")
for f in sys.argv[2:]:
    for l in open(f):
        x = json.loads(l)
        if x.get("type") == "turn" and x.get("persist"):
            analyse(f.split("/paid/")[-1].split("/")[0] + ":" + x["label"], x["persist"]["reference"])
c = json.load(open(sys.argv[1]))
for k in c["cases"]:
    t = datetime.datetime.utcfromtimestamp(k["create_time_ms"] / 1000).strftime("%Y-%m-%d %H:%M")
    analyse(f"PROD {t} {k['case_id']}", k["production_reference"])
