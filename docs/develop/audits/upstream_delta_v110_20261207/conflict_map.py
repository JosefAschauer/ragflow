"""Merge-cost map: every trial-merge conflict file with its unit, packages and upstream commits.

Usage: DELTA_TIP=<sha> python3 -B conflict_map.py <out_dir>   (run from the repository root, after map_units.py)
Reads merge_tree_conflicts.txt, writes conflict_map.tsv (file, unit, packages, n, upstream shas v1.0.0..TIP).
Exits 1 when the row count differs from the conflict list; files with no upstream commit are printed for the lead
to give a reason (a rename or a delete on one side shows here).
"""
import importlib.util
import os
import subprocess
import sys

out = sys.argv[1]
tip = os.environ["DELTA_TIP"]
spec = importlib.util.spec_from_file_location("m", os.path.join(out, "map_units.py"))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

files = [l.strip() for l in open(f"{out}/merge_tree_conflicts.txt") if l.strip()]
rows, empty = [], []
for f in files:
    shas = subprocess.run(["git", "log", "--no-merges", "--abbrev=9", "--format=%h", f"v1.0.0..{tip}", "--", f],
                          capture_output=True, text=True, check=True).stdout.split()
    if not shas:
        empty.append(f)
    rows.append((f, m.unit_of(f), ",".join(m.packages_of(f)) or "-", str(len(shas)), " ".join(shas)))
with open(f"{out}/conflict_map.tsv", "w") as fh:
    fh.write("file\tunit\tpackages\tn\tupstream_shas\n")
    for r in sorted(rows, key=lambda r: (r[1], r[0])):
        fh.write("\t".join(r) + "\n")
print(f"conflicts {len(files)}, rows {len(rows)}, files with no upstream commit {len(empty)}")
for f in empty:
    print("  no upstream commit:", f)
sys.exit(0 if len(rows) == len(files) else 1)
