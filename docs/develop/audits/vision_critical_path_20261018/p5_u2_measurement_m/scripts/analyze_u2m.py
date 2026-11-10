# analyze_u2m.py OUTDIR LARGE_DOC_ID [CONTROL_FROM CONTROL_TO WINDOW_FROM WINDOW_TO]  (epoch ms; defaults from phases.tsv)
# U2 measurement M: peaks of the 200 ms memory stream (memory.current, memory.current - file = the design's
# non-reclaimable number, and anon+shmem+kernel_stack+pagetables+slab_unreclaimable+sock beside it), /tmp (1 s df and
# 200 ms shmem), GPU (1 s), sidecar children by kind. A child's kind: a child of the large document is matched to the
# large document's task-log steps (plan / canonical a-b / index a-b); the large document's ranges run one at a time,
# so a child whose lifetime lies inside one step interval of the large document and whose exit is within 5 s of that
# step's log row is that step's child. Every other child is "ordinary". Extrapolation (design F8c, R2-5b):
# control peak + (window (anon+shmem) peak - control (anon+shmem) peak) * 536870912 / source bytes. JSON on stdout.
import bisect, json, re, sys

o, large = sys.argv[1], sys.argv[2]
GiB, MiB = 2**30, 2**20
SRC = {"f9478b05a1cf759d821e6dc2856ab2d4": 270257515, "69f1d25c7e0911f1acc2755379fdd7ca": 270257515,
       "c804462fa9da19bbc863ab4f3c847288": 227171922, "99569ec47e0911f1acc2755379fdd7ca": 198069993}[large]


def tsv(name):
    rows = [l.rstrip("\n").split("\t") for l in open(f"{o}/{name}") if l.strip()]
    return rows[0], rows[1:]


ph = {}
try:
    for r in [l.rstrip("\n").split("\t") for l in open(f"{o}/phases.tsv") if l.strip()]:
        ph[r[0]] = int(r[1])
except FileNotFoundError:
    pass
h, mem = tsv("mem200.tsv")
mem = [dict(zip(h, r)) for r in mem if len(r) == len(h)]
for r in mem:
    for k in h[:-1]:
        r[k] = int(r[k])
    r["comp"] = sum(r[k] for k in ("anon", "shmem", "kernel_stack", "pagetables", "slab_unreclaimable", "sock"))
    r["as"] = r["anon"] + r["shmem"]

# Large document windows: task create/update, steps
tasks = [l.rstrip("\n").split("\t") for l in open(f"{o}/tasks.tsv") if l.strip()]
lt = [t for t in tasks if t[1] == large][-1]
t_create, t_end, status = int(lt[3]), int(lt[4]), lt[2]
steps = [l.rstrip("\n").split("\t") for l in open(f"{o}/steps.tsv") if l.strip()]
lsteps = [(int(s[2]), s[1], s[5] if len(s) > 5 else "") for s in steps if s[0] == large and int(s[2]) >= t_create - 1000]
lsteps.sort()
gate_ms = None
for line in open(f"{o}/ingestor-full.txt", errors="replace"):
    if "large-source gate" in line and large in line:
        m = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d(?:\.\d+)?)(Z|[+-]00:?00)?", line)
        if m:
            from datetime import datetime, timezone
            ts = m.group(1) + "T" + m.group(2)
            fmt = "%Y-%m-%dT%H:%M:%S.%f" if "." in ts else "%Y-%m-%dT%H:%M:%S"
            gate_ms = int(datetime.strptime(ts, fmt).replace(tzinfo=timezone.utc).timestamp() * 1000)
        break
w_from = int(sys.argv[5]) if len(sys.argv) > 5 else (gate_ms or t_create)
w_to = int(sys.argv[6]) if len(sys.argv) > 6 else t_end
c_from = int(sys.argv[3]) if len(sys.argv) > 3 else ph.get("control_start")
c_to = int(sys.argv[4]) if len(sys.argv) > 4 else ph.get("control_end")


def peaks(a, b):
    s = [r for r in mem if a <= r["epoch_ms"] <= b]
    if not s:
        return None
    pick = lambda k: max(s, key=lambda r: r[k])
    out = {"n": len(s), "from_ms": a, "to_ms": b}
    for k in ("mem_cur", "nonreclaim", "comp", "as", "anon", "shmem", "file"):
        r = pick(k)
        out[k + "_max_gib"] = round(r[k] / GiB, 3)
        out[k + "_max_at"] = r["epoch_ms"]
    out["n_child_max"] = max(r["n_child"] for r in s)
    r = pick("nonreclaim")
    out["at_nonreclaim_peak"] = {k: round(r[k] / GiB, 3) for k in ("mem_cur", "anon", "shmem", "file", "kernel_stack",
                                                                  "pagetables", "slab_unreclaimable", "sock")}
    out["at_nonreclaim_peak"]["children"] = r["children(pid:rss_kb:hwm_kb)"]
    return out


def tmp_peak(a, b):
    h2, t = tsv("tmp1s.tsv")
    v = [(int(r[0]), int(r[1]), int(r[2])) for r in t if len(r) == 3 and r[1].isdigit() and a <= int(r[0]) <= b]
    if not v:
        return None
    m = max(v, key=lambda x: x[1])
    return {"n": len(v), "tmp_max_mib": round(m[1] / 1024, 1), "at": m[0], "docling_entries_max": max(x[2] for x in v)}


def gpu_peak(a, b):
    h2, t = tsv("samples1s.tsv")
    v = [(int(r[1]), int(r[2])) for r in t if len(r) >= 5 and r[2].isdigit() and a <= int(r[1]) <= b]
    if not v:
        return None
    m = max(v, key=lambda x: x[1])
    kids = [int(r[4]) for r in t if len(r) >= 5 and r[1].isdigit() and a <= int(r[1]) <= b]
    return {"n": len(v), "gpu_used_max_mib": m[1], "at": m[0], "children_max_1s": max(kids)}


# children and kinds
hc, kids = tsv("children200.tsv")
kids = [dict(zip(hc, r)) for r in kids if len(r) == len(hc)]
for k in kids:
    for f in ("first_ms", "last_ms", "max_rss_kb", "hwm_kb", "samples"):
        k[f] = int(k[f])
# step intervals of the large document: from the previous step row (or the gate / task start) to this row
bounds = []
prev = gate_ms or t_create
for t, comp, msg in lsteps:
    m = re.match(r"(canonical|index) (\d+)-(\d+)$", comp)
    kind = m.group(1) if m else None
    if kind is None:
        prev = max(prev, t) if comp == "" and "running" in msg.lower() else prev
        continue
    bounds.append((prev, t, kind, comp))
    prev = t
first_step = bounds[0][0] if bounds else None
by_kind = {}
for k in kids:
    if not (w_from - 5000 <= k["first_ms"] <= w_to + 5000):
        continue
    kind = "ordinary"
    for a, b, kd, comp in bounds:
        if a - 1500 <= k["first_ms"] and k["last_ms"] <= b + 1500 and abs(b - k["last_ms"]) <= 5000:
            kind = kd
            k["step"] = comp
            break
    else:
        # the plan child: started after the gate, short-lived (<= 30 s), gone before the first canonical row, and
        # holding at least 1.5x the source (the request carries the source in base64): only the large plan qualifies
        if (bounds and (gate_ms or t_create) <= k["first_ms"] and k["last_ms"] <= bounds[0][1]
                and k["last_ms"] - k["first_ms"] <= 30000 and k["hwm_kb"] * 1024 >= 1.5 * SRC):
            kind = "plan"
            k["step"] = "plan"
    k["kind"] = kind
    by_kind.setdefault(kind, []).append(k)
kinds = {}
for kd, ks in by_kind.items():
    mx = max(ks, key=lambda x: x["hwm_kb"])
    kinds[kd] = {"n": len(ks), "hwm_max_mib": round(mx["hwm_kb"] / 1024, 1), "rss_max_mib": round(max(x["max_rss_kb"] for x in ks) / 1024, 1),
                 "hwm_median_mib": round(sorted(x["hwm_kb"] for x in ks)[len(ks) // 2] / 1024, 1),
                 "hwm_max_pid": mx["pid"], "hwm_max_step": mx.get("step"),
                 "life_max_s": round(max((x["last_ms"] - x["first_ms"]) / 1000 for x in ks), 1)}
large_ranges = len([b for b in bounds if b[2] == "canonical"])
out = {"large": large, "status": status, "task_create_ms": t_create, "task_end_ms": t_end, "gate_line_ms": gate_ms,
       "task_wall_s": round((t_end - t_create) / 1000, 1), "window": [w_from, w_to],
       "window_s": round((w_to - w_from) / 1000, 1), "large_canonical_steps": large_ranges,
       "large_index_steps": len([b for b in bounds if b[2] == "index"]),
       "child_kinds": kinds, "window_peaks": peaks(w_from, w_to), "window_tmp": tmp_peak(w_from, w_to),
       "window_gpu": gpu_peak(w_from, w_to)}
if c_from and c_to:
    cp = peaks(c_from, c_to)
    out["control_peaks"], out["control_tmp"], out["control_gpu"] = cp, tmp_peak(c_from, c_to), gpu_peak(c_from, c_to)
    wp = out["window_peaks"]
    inc = wp["as_max_gib"] - cp["as_max_gib"]
    f = 536870912 / SRC
    out["extrapolation"] = {"scale": round(f, 4), "increment_anon_shmem_gib": round(inc, 3),
                            "extrapolated_nonreclaim_gib": round(cp["nonreclaim_max_gib"] + inc * f, 3),
                            "extrapolated_comp_gib": round(cp["comp_max_gib"] + inc * f, 3),
                            "extrapolated_tmp_mib": None}
    if out["window_tmp"] and out["control_tmp"]:
        tinc = out["window_tmp"]["tmp_max_mib"] - out["control_tmp"]["tmp_max_mib"]
        out["extrapolation"]["extrapolated_tmp_mib"] = round(out["control_tmp"]["tmp_max_mib"] + tinc * f, 1)
print(json.dumps(out, indent=1))
