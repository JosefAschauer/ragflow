# analyze.py OUTDIR MAIN_DOC_ID — per-state numbers of measurement M (JSON on stdout)
import json, re, sys, statistics as st
o, main = sys.argv[1], sys.argv[2]
def rows(name):
    return [l.rstrip("\n").split("\t") for l in open(f"{o}/{name}") if l.strip()]
steps = {}
for r in rows("steps.tsv"):
    doc, comp, t = r[0], r[1], int(r[2])
    m = re.match(r"(canonical|index) (\d+)-(\d+)$", comp)
    if m:
        steps.setdefault(doc, {}).setdefault(int(m.group(2)), {})[m.group(1)] = t
tasks = {r[1]: (r[2], int(r[3]), int(r[4])) for r in rows("tasks.tsv")}
out = {"state": o.rsplit("/", 1)[-1], "docs": {}}
for doc, by in steps.items():
    keys = sorted(by)
    can = [by[k].get("canonical") for k in keys]; idx = [by[k].get("index") for k in keys]
    status, t0, t1 = tasks[doc]
    per_range = [(idx[i] - idx[i - 1]) / 1000 for i in range(1, len(idx)) if idx[i] and idx[i - 1]]
    idle = [(can[i] - idx[i - 1]) / 1000 for i in range(1, len(keys)) if can[i] and idx[i - 1]]
    index_d = [(idx[i] - can[i]) / 1000 for i in range(len(keys)) if can[i] and idx[i]]
    first = (can[0] - t0) / 1000 if can[0] else None
    out["docs"][doc] = {"status": status, "ranges": len(keys), "complete": sum(1 for x in idx if x),
        "task_wall_s": round((t1 - t0) / 1000, 1), "admit_to_first_canonical_s": first and round(first, 1),
        "first_to_last_index_s": round((idx[-1] - can[0]) / 1000, 1) if idx[-1] else None,
        "per_range_s": {"mean": round(st.mean(per_range), 1), "median": round(st.median(per_range), 1), "max": round(max(per_range), 1)} if per_range else None,
        "index_s": {"mean": round(st.mean(index_d), 1), "median": round(st.median(index_d), 1), "max": round(max(index_d), 1)} if index_d else None,
        "idle_s": {"mean": round(st.mean(idle), 1), "median": round(st.median(idle), 1), "max": round(max(idle), 1), "sum": round(sum(idle), 1),
                   "n_over_5s": sum(1 for x in idle if x > 5)} if idle else None,
        "per_range_list": per_range, "idle_list": idle, "index_list": index_d}
s = rows("samples.tsv"); h = s[0]; s = [dict(zip(h, r)) for r in s[1:] if len(r) == len(h)]
f = lambda k: [float(x[k]) for x in s if x[k] not in ("", "-")]
cpu = f("cpu_usec")
from datetime import datetime
ts = [datetime.strptime(x["ts"], "%Y-%m-%dT%H:%M:%SZ").timestamp() for x in s]
cores = [(cpu[i] - cpu[i - 1]) / 1e6 / (ts[i] - ts[i - 1]) for i in range(1, len(cpu)) if ts[i] > ts[i - 1]]
out["samples"] = {"n": len(s), "from": s[0]["ts"], "to": s[-1]["ts"],
    "mem_max_gib": round(max(f("mem_max_5s")) / 2**30, 2), "shmem_max_mib": round(max(f("shmem")) / 2**20, 1),
    "tmp_max_mib": round(max(f("tmp_used_kb")) / 1024, 1), "docling_dirs_max": int(max(f("docling_dirs"))),
    "canonical_children_max": int(max(f("children_canonical"))), "index_children_max": int(max(f("children_index"))),
    "oom_kill_delta": int(f("oom_kill")[-1] - f("oom_kill")[0]),
    "cpu_cores_avg": round((cpu[-1] - cpu[0]) / 1e6 / (ts[-1] - ts[0]), 2), "cpu_cores_max_5s": round(max(cores), 2),
    "gpu_used_max_mib": int(max(f("gpu_used_mib"))), "gpu_used_min_mib": int(min(f("gpu_used_mib"))),
    "gpu_util_max": int(max(f("gpu_util"))), "gpu_util_mean": round(st.mean(f("gpu_util")), 1),
    "ingestor_gpu_max_mib": int(max(f("ingestor_gpu_mib"))),
    "ingestor_gpu_pids": sorted({x["ingestor_gpu_pids"] for x in s if x["ingestor_gpu_pids"] != "-"})[:10]}
la = [l for l in open(f"{o}/ingestor-log-full.txt") if "fork canonical look-ahead" in l]
out["lookahead_lines"] = [l.strip()[:600] for l in la]
for d in out["docs"].values():
    for k in ("per_range_list", "idle_list", "index_list"):
        d[k] = [round(x, 1) for x in d[k]]
print(json.dumps(out, indent=1))
