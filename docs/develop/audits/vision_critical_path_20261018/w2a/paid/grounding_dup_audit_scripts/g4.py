"""Final-answer citation check: claim segment vs cited chunk content vs Stage-2 evidence blocks under that ID."""
import json, re, sys, datetime
TOK = re.compile(r"[a-z0-9À-ɏ]{4,}")
STOP = set("that this with from have which their there these those they them were been into also more most such than then when where while what will would should could about other only some very each both many much over under after before between through being does used uses using".split())
def toks(s): return {t for t in TOK.findall(re.sub(r"<[^>]+>", " ", (s or "").lower())) if t not in STOP}
def cont(a, b): return len(a & b) / len(a) if a else 0.0
EH = re.compile(r"\[Evidence\s+(\d+),\s*([^\]]+)\]")
CIT = re.compile(r"\[ID:(\d+)\]")
def analyse(name, answer, ref):
    ch = ref["chunks"]; ue = ref["turn_state"].get("used_excerpts") or ""
    ms = list(EH.finditer(ue)); ev = {}
    for i, m in enumerate(ms):
        ev.setdefault(int(m.group(1)), []).append(ue[m.end(): ms[i+1].start() if i+1 < len(ms) else len(ue)])
    # segments: text between previous citation group and this citation
    pos = 0; segs = []
    for m in CIT.finditer(answer):
        seg = answer[pos:m.start()]
        if seg.strip(): segs.append([seg, []])
        if segs: segs[-1][1].append(int(m.group(1)))
        pos = m.end()
    n_cit = flagged = unsupported_any = 0; rows = []
    for seg, ids in segs:
        st = toks(seg[-400:])
        if len(st) < 4: continue
        for n in ids:
            n_cit += 1
            if n >= len(ch): continue
            c_ch = cont(st, toks(ch[n].get("content")))
            c_ev = cont(st, toks(" ".join(ev.get(n, []))))
            other = max(((cont(st, toks(ch[k].get("content"))), k) for k in range(len(ch)) if k != n), default=(0, None))
            if c_ch < 0.4 and c_ev >= 0.6:
                flagged += 1; rows.append((n, round(c_ch, 2), round(c_ev, 2), other, seg.strip()[-90:]))
    print(f"{name:45s} citations={n_cit:3d} cited-text-not-in-cited-chunk-but-in-its-evidence-block={flagged}")
    for r in rows[:6]: print("     ID", r[0], "chunk", r[1], "evblock", r[2], "best-other chunk", (round(r[3][0], 2), r[3][1]), "::", repr(r[4]))
for f in sys.argv[1:]:
    for l in open(f):
        x = json.loads(l)
        if x.get("type") == "turn" and x.get("persist"):
            analyse(f.split("/paid/")[-1].split("/")[0] + ":" + x["label"], x["persist"]["message"]["content"], x["persist"]["reference"])
