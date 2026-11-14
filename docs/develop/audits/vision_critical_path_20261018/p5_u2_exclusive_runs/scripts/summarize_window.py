# summarize_window.py OUTDIR FROM_MS TO_MS — peaks of the 200 ms memory stream, the 1 s /tmp and GPU samples and the
# sidecar children (VmHWM) inside one window. JSON on stdout. Adapted from M's: an empty stream gives null, not a crash
# (the queue uses it for the enrichment window after the parse).
import json, sys
o, a, b = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); G = 2**30
def tsv(n):
    try:
        r = [l.rstrip("\n").split("\t") for l in open(f"{o}/{n}") if l.strip()]
    except FileNotFoundError:
        return [], []
    return (r[0], r[1:]) if r else ([], [])
h, m = tsv("mem200.tsv"); m = [dict(zip(h, r)) for r in m if len(r) == len(h) and a <= int(r[0]) <= b]
for r in m:
    for k in h[:-1]: r[k] = int(r[k])
    r["comp"] = sum(r[k] for k in ("anon", "shmem", "kernel_stack", "pagetables", "slab_unreclaimable", "sock")); r["as"] = r["anon"] + r["shmem"]
out = {"window": [a, b], "window_s": round((b - a) / 1000, 1), "n_200ms": len(m)}
if m:
    for k in ("mem_cur", "nonreclaim", "comp", "as", "anon", "shmem"):
        p = max(m, key=lambda r: r[k]); out[k + "_max_gib"] = round(p[k] / G, 3); out[k + "_max_at_ms"] = p["epoch_ms"]
    p = max(m, key=lambda r: r["nonreclaim"])
    out["at_nonreclaim_peak"] = {k: round(p[k] / G, 3) for k in ("mem_cur", "anon", "shmem", "file", "kernel_stack", "pagetables", "slab_unreclaimable", "sock")}
    out["at_nonreclaim_peak"]["children"] = p["children(pid:rss_kb:hwm_kb)"]
    out["seconds_nonreclaim_over_16gib"] = round(sum(1 for r in m if r["nonreclaim"] > 16 * G) * 0.2, 1)
    out["n_child_max"] = max(r["n_child"] for r in m)
h, t = tsv("tmp1s.tsv"); t = [(int(r[0]), int(r[1]), int(r[2])) for r in t if len(r) == 3 and r[1].isdigit() and r[2].isdigit() and a <= int(r[0]) <= b]
if t:
    q = max(t, key=lambda x: x[1]); out["tmp_max_mib"] = round(q[1] / 1024, 1); out["tmp_max_at_ms"] = q[0]; out["docling_entries_max"] = max(x[2] for x in t)
h, g = tsv("samples1s.tsv"); g = [r for r in g if len(r) >= 5 and r[2].isdigit() and a <= int(r[1]) <= b]
if g:
    q = max(g, key=lambda r: int(r[2])); out["gpu_used_max_mib"] = int(q[2]); out["gpu_used_max_at"] = q[0]; out["gpu_children_max_1s"] = max(int(r[4]) for r in g)
h, c = tsv("children200.tsv"); c = [dict(zip(h, r)) for r in c if len(r) == len(h) and int(r[3]) >= a and int(r[2]) <= b]
hw = sorted(int(x["hwm_kb"]) for x in c)
out["children"] = {"n": len(c), "hwm_max_mib": round(hw[-1] / 1024, 1) if hw else None, "hwm_median_mib": round(hw[len(hw) // 2] / 1024, 1) if hw else None}
print(json.dumps(out, indent=1))
