# analyze1s.py OUTDIR — M2 additions: 1 s GPU used / GPU children (canonical.py processes), exceptions over 5 with
# their PID sets and whether each is a single-sample kill overlap (a PID of the sample is gone in the next one and the
# next sample is <= 5), and the sums of the run-end look-ahead counters.
import json, re, sys
o = sys.argv[1]
rows = [l.rstrip("\n").split("\t") for l in open(f"{o}/samples1s.tsv")]
h, rows = rows[0], [dict(zip(rows[0], r)) for r in rows[1:] if len(r) == len(rows[0])]
g = [int(r["gpu_used_mib"]) for r in rows if r["gpu_used_mib"]]
kids = [int(r["children_gpu"]) for r in rows]
pids = [set(p for p in r["gpu_child_pids"].split(",") if p and p != "-") for r in rows]
exc = []
for i, r in enumerate(rows):
    if kids[i] > 5:
        nxt = pids[i + 1] if i + 1 < len(rows) else set()
        prv = pids[i - 1] if i else set()
        gone = sorted(pids[i] - nxt); new = sorted(pids[i] - prv)
        single = (i + 1 < len(rows) and kids[i + 1] <= 5) and (i == 0 or kids[i - 1] <= 5)
        exc.append({"ts": r["ts"], "children": kids[i], "pids": sorted(pids[i]), "new_vs_prev": new,
                    "gone_next": gone, "next_children": kids[i + 1] if i + 1 < len(rows) else None,
                    "single_sample_kill_overlap": bool(single and gone), "gpu_used": r["gpu_used_mib"]})
imax = max(range(len(g)), key=lambda i: g[i]) if g else None
out = {"n_1s": len(rows), "from": rows[0]["ts"], "to": rows[-1]["ts"],
       "gpu_used_max_1s": max(g) if g else None, "gpu_used_max_ts": rows[imax]["ts"] if g else None,
       "gpu_used_min_1s": min(g) if g else None, "samples_over_23089": [(r["ts"], r["gpu_used_mib"]) for r in rows if r["gpu_used_mib"] and int(r["gpu_used_mib"]) > 23089],
       "children_gpu_max": max(kids), "children_all_max_1s": max(int(r["children_gpu"]) + int(r["children_other"]) for r in rows),
       "samples_children_gt5": len(exc), "exceptions": exc,
       "mem_cur_max_gib_1s": round(max(int(r["mem_cur"]) for r in rows) / 2**30, 2)}
la = [l for l in open(f"{o}/ingestor-log-full.txt") if re.search(r"\tfork canonical look-ahead\t\{", l)]
tot = {}; lines = []
for l in la:
    d = {}
    for k in ("doc_id", "ranges", "lookahead_calls", "tries_without_slot", "try_errors", "tries_without_budget", "preempted", "failed"):
        m = re.search(rf'"{k}":\s*("?[^,}}"]*"?)', l)
        d[k] = m.group(1).strip('"') if m else None
    lines.append(d)
    for k in ("lookahead_calls", "tries_without_slot", "try_errors", "tries_without_budget", "preempted"):
        tot[k] = tot.get(k, 0) + int(d[k] or 0)
out["lookahead_runend"] = lines; out["lookahead_sum"] = tot
oom = [l.strip()[:300] for l in open(f"{o}/ingestor-log-full.txt") if re.search(r"out of memory|CUDA error", l, re.I)]
out["cuda_oom_lines"] = oom[:10]; out["cuda_oom_count"] = len(oom)
print(json.dumps(out, indent=1))
