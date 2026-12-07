"""Coverage check for the D3 sweep of `no` rows (DESIGN.md "D3 lead adjudication", sweep).

Usage: python3 -B d3_sweep_check.py <out_dir>
Every (unit, sha) row of merged.tsv with replaces = no and at least one lab block in d3_labconflict.tsv must carry an
adjudication: a d3_sweep.tsv line, a d3_manual.jsonl line that sets replaces_lab_approach, or a d3_causes.tsv cause (a flip). Every d3_sweep.tsv line
must name a row that is `no` in merged.tsv, with a class from the list below and non-empty evidence.
Exit 1 on any gap; prints the counts per source and per class.
"""
import collections
import csv
import json
import sys

out = sys.argv[1]
CLASSES = {"adjacency", "drift", "re-seat", "keep-ours", "port", "convergent", "comment", "R2-shaped", "R3-shaped"}
merged = {(r["unit"], r["sha"]): r["replaces"] for r in csv.DictReader(open(f"{out}/merged.tsv"), delimiter="\t")}
hits = {(r["unit"], r["sha"]) for r in csv.DictReader(open(f"{out}/d3_labconflict.tsv"), delimiter="\t")
        if r["lab_blocks"] not in ("-", "0")}
sweep = {(r["unit"], r["sha"]): r for r in csv.DictReader(open(f"{out}/d3_sweep.tsv"), delimiter="\t")}
manual = {(m["unit"], m["sha"]) for m in map(json.loads, filter(str.strip, open(f"{out}/d3_manual.jsonl")))
          if "replaces_lab_approach" in m}
causes = {(r["unit"], r["sha"]) for r in csv.DictReader(open(f"{out}/d3_causes.tsv"), delimiter="\t")}
errors, source = [], collections.Counter()
for key in sorted(k for k in hits if merged.get(k) == "no"):
    src = "sweep" if key in sweep else "manual" if key in manual else "cause" if key in causes else None
    if src is None:
        errors.append(f"{key}: no-row with lab blocks and no adjudication")
    source[src] += 1
for key, r in sweep.items():
    if merged.get(key) != "no":
        errors.append(f"{key}: sweep line on a row that is {merged.get(key)!r} in merged.tsv")
    if r["class"] not in CLASSES:
        errors.append(f"{key}: class {r['class']!r}")
    if not r["evidence"].strip():
        errors.append(f"{key}: no evidence")
print("no-rows with lab blocks by source:", dict(source))
print("sweep classes:", dict(collections.Counter(r["class"] for r in sweep.values())))
print("\n".join(errors) or "no errors")
sys.exit(1 if errors else 0)
