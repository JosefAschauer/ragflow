"""Merge classifier outputs: coverage, schema, register order, table. Usage: merge.py <triage dir> <out.md>"""
import collections
import glob
import json
import sys

T, OUT = sys.argv[1], sys.argv[2]
recs = json.load(open(T + "/records.json"))
order = {r["id"]: r["spans"][0][0] for r in recs}
rows, errs, overrides = {}, [], []
for f in sorted(glob.glob(T + "/out_*.jsonl")):
    for n, line in enumerate(open(f), 1):
        line = line.strip()
        if not line:
            continue
        try:
            o = json.loads(line)
        except ValueError as e:
            errs.append(f"{f}:{n} bad json {e}")
            continue
        i = o.get("id")
        if i not in order:
            errs.append(f"{f}:{n} unknown id {i}")
            continue
        if i in rows and not f.rsplit("/", 1)[1].startswith("out_zz"):
            errs.append(f"{f}:{n} duplicate {i} outside an override file")
        if i in rows and f.rsplit("/", 1)[1].startswith("out_zz"):
            overrides.append(f"{i} <- {f.rsplit('/', 1)[1]}")
        st, cl = o.get("state"), o.get("class")
        if st not in ("DONE", "OPEN"):
            errs.append(f"{i}: state {st}")
        if st == "OPEN" and cl not in ("A", "B", "C", "D", "UNSETTLED", "-"):
            errs.append(f"{i}: class {cl}")
        if cl == "B" and not o.get("package"):
            errs.append(f"{i}: B without package")
        if cl == "C" and not o.get("trigger"):
            errs.append(f"{i}: C without trigger")
        if cl == "D" and not o.get("evidence"):
            errs.append(f"{i}: D without evidence")
        o["_src"] = f.rsplit("/", 1)[1]
        rows[i] = o
missing = [i for i in order if i not in rows]
errs += [f"missing {i}" for i in missing]

def key(o):
    return "DONE" if o["state"] == "DONE" else o.get("class", "?")

cnt = collections.Counter(key(o) for o in rows.values())
pk = collections.Counter(o.get("package") for o in rows.values() if o.get("class") == "B")
esc = lambda s: str(s or "").replace("|", "\\|").replace("\n", " ")
with open(OUT, "w") as w:
    w.write(f"records {len(order)}, classified {len(rows)}, missing {len(missing)}\n\n")
    w.write("counts: " + ", ".join(f"{k} {v}" for k, v in sorted(cnt.items())) + "\n\n")
    w.write("B by package: " + ", ".join(f"{k} {v}" for k, v in sorted(pk.items())) + "\n\n")
    w.write("| id | state | class | package | reach | census | evidence | trigger | sev | upstream | seed | note |\n")
    w.write("|---|---|---|---|---|---|---|---|---|---|---|---|\n")
    for i in sorted(rows, key=order.get):
        o = rows[i]
        w.write("| " + " | ".join(esc(x) for x in (i, o["state"], o.get("class"), o.get("package"), o.get("reach"),
                o.get("census"), o.get("evidence"), o.get("trigger"), o.get("severity"),
                "yes" if o.get("upstream_recheck") else "", o.get("seed"),
                (o.get("note") or "") + (" [register text stale]" if o.get("register_stale") else ""))) + " |\n")
json.dump([rows[i] for i in sorted(rows, key=order.get)], open(T + "/merged.json", "w"), indent=0)
print(len(rows), "rows;", dict(cnt), dict(pk))
print(f"{len(overrides)} override lines (out_zz*, applied in file-name order)")
print("\n".join(errs[:80]) or "no errors")
sys.exit(1 if errs else 0)
