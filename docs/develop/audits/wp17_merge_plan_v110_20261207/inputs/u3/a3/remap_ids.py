#!/usr/bin/env python3
"""Carry A3 verdict ids from the old classes table to the new one by (file, merge_state, line, occurrence).
Usage: remap.py <old u3 dir> <new u3 dir>. Writes <new>/a3/<g>.verdicts.tsv and lead_overrides.tsv (old rows)."""
import csv, sys
from collections import Counter
old_d, new_d = sys.argv[1:3]
def keys(path):
    seen, out = Counter(), []
    for r in csv.DictReader(open(path, newline=""), delimiter="\t"):
        k = (r["file"], r["merge_state"], r["line"]); seen[k] += 1; out.append(k + (seen[k],))
    return out
old_k, new_k = keys(f"{old_d}/dropped_final_classes.tsv"), keys(f"{new_d}/dropped_final_classes.tsv")
new_id = {k: i for i, k in enumerate(new_k, 1)}
miss = [k for k in old_k if k not in new_id]
print("old rows", len(old_k), "new rows", len(new_k), "old keys missing in new", len(miss))
print("new keys not in old:", [ (i, k) for i, k in enumerate(new_k, 1) if k not in set(old_k)])
for g in ("g1_cmd_dao", "g2_go_prod", "g3_go_test", "g4_web_gone_tagfile", "lead_overrides"):
    src = f"{old_d}/a3/{g}.verdicts.tsv" if g != "lead_overrides" else f"{old_d}/a3/lead_overrides.tsv"
    dst = src.replace(old_d, new_d)
    rd = csv.DictReader(open(src, newline=""), delimiter="\t")
    with open(dst, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=rd.fieldnames, delimiter="\t"); w.writeheader(); n = 0
        for r in rd:
            r["id"] = new_id[old_k[int(r["id"]) - 1]]; w.writerow(r); n += 1
    print(g, n)
sys.exit(1 if miss else 0)
