"""Split each unit's commits into explorer batches; rows needing no model read are settled in code.

Usage: python3 -B prep_batches.py <out_dir> [batch_size]
A row needs no read when every file of the commit in that unit is a test, testdata or Markdown (kind=test) or the
row maps to no go-live package (merge cost only). Writes batches/<unit>_<n>.tsv and code_rows.jsonl.
"""
import csv
import glob
import importlib.util
import json
import os
import re
import subprocess
import sys

out = sys.argv[1]
size = int(sys.argv[2]) if len(sys.argv) > 2 else 60
spec = importlib.util.spec_from_file_location("m", os.path.join(out, "map_units.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
os.makedirs(f"{out}/batches", exist_ok=True)
for stale in glob.glob(f"{out}/batches/*.tsv"):
    os.remove(stale)
code_rows = []
for path in sorted(glob.glob(f"{out}/commits_U*.tsv")):
    unit = path.split("commits_")[1][:-4]
    rows = list(csv.DictReader(open(path), delimiter="\t"))
    need = []
    for r in rows:
        files = subprocess.run(["git", "show", "--no-renames", "--name-only", "--format=", r["sha"]], capture_output=True,
                               text=True, check=True).stdout.split()
        mine = [f for f in files if m.unit_of(f) == unit]
        if all(re.search(r"(_test\.go$|/testdata/|\.md$)", f) for f in mine):
            code_rows.append({"sha": r["sha"], "unit": unit, "read": "code", "kind": "test", "lab_conflict": "none",
                              "replaces_lab_approach": "no", "effect": "tests/docs only"})
        elif r["packages"] == "-":
            code_rows.append({"sha": r["sha"], "unit": unit, "read": "code", "kind": "no-package",
                              "lab_conflict": "unknown" if r["overlap"] else "none", "replaces_lab_approach": "no",
                              "effect": "no go-live package reads these files; merge cost only"})
        else:
            need.append(r)
    for i in range(0, len(need), size):
        with open(f"{out}/batches/{unit}_{i // size + 1}.tsv", "w") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), delimiter="\t")
            w.writeheader()
            w.writerows(need[i:i + size])
    print(unit, "rows", len(rows), "to read", len(need))
with open(f"{out}/code_rows.jsonl", "w") as fh:
    for r in code_rows:
        fh.write(json.dumps(r) + "\n")
print("code rows", len(code_rows))
