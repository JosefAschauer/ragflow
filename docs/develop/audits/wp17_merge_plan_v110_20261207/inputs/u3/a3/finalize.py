"""Join dropped_final_classes.tsv with the four explorer verdict files and the lead overrides.
Every row gets an explanation; prints counts and fails if any row is unexplained or NEEDS-FIX/UNSURE remains.
Usage: finalize.py <u3 dir>"""
import csv, sys
from collections import Counter
d = sys.argv[1]
rows = list(csv.DictReader(open(f"{d}/dropped_final_classes.tsv", newline=""), delimiter="\t"))
verdicts = {}
for g in ("g1_cmd_dao", "g2_go_prod", "g3_go_test", "g4_web_gone_tagfile"):
    for r in csv.DictReader(open(f"{d}/a3/{g}.verdicts.tsv", newline=""), delimiter="\t"):
        verdicts[int(r["id"])] = (r["verdict"], r["evidence"], r["note"], g)
for r in csv.DictReader(open(f"{d}/a3/lead_overrides.tsv", newline=""), delimiter="\t"):
    verdicts[int(r["id"])] = (r["verdict"], r["evidence"], r["note"], "lead")
out, bad = [], []
for i, r in enumerate(rows, 1):
    if r["class"] in ("MOVED", "RECORDED"):
        v = (r["class"], r["detail"], "mechanical", "join")
    else:
        v = verdicts.get(i)
        if v is None or v[0] in ("NEEDS-FIX", "UNSURE"):
            bad.append((i, r["file"], v))
            v = v or ("UNEXPLAINED", "", "", "")
    out.append([i, r["file"], r["merge_state"], r["lab_count"], r["merged_count"], r["line"], r["class"], *v])
with open(f"{d}/dropped_final_explained.tsv", "w", newline="") as fh:
    w = csv.writer(fh, delimiter="\t")
    w.writerow(["id", "file", "merge_state", "lab_count", "merged_count", "line", "join_class", "explanation", "evidence", "note", "source"])
    w.writerows(out)
c = Counter((o[6], o[7]) for o in out)
for k, n in sorted(c.items()):
    print(f"{k[0]}\t{k[1]}\t{n}")
print("rows", len(out), "files", len({o[1] for o in out}), "unexplained/needs-fix", len(bad))
for b in bad:
    print("BAD", b)
sys.exit(1 if bad else 0)
