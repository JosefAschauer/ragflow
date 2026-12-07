"""compare.py <u0 suite_after.json> <tip suite json> <classes.tsv>

Per-id outcome diff, U0-X 'after' (u0/revendor) vs the rebased prc267/go tip. Each changed, added or vanished id
gets its U0-X class (suite rows of classes.tsv) or 'NEW' / 'UNCLASSED'. Prints a TSV and a summary."""
import csv, json, sys
from collections import Counter

before = json.load(open(sys.argv[1]))
after = json.load(open(sys.argv[2]))
classes = {}
with open(sys.argv[3]) as fh:
    for row in csv.DictReader(fh, delimiter="\t"):
        if row["source"] == "suite":
            classes[row["id"]] = row["class"]


def flat(res):
    out = {}
    for module, entry in res.items():
        for tid, outcome in entry["ids"].items():
            out[tid] = outcome
    return out


b, a = flat(before), flat(after)
rows = []
for tid in sorted(set(b) | set(a)):
    ob, oa = b.get(tid, "absent"), a.get(tid, "absent")
    if ob == oa:
        continue
    rows.append((tid, ob, oa, classes.get(tid, "NEW" if ob == "absent" else "UNCLASSED")))
print("id\tu0\ttip\tclass")
for r in rows:
    print("\t".join(r))
# Ids whose U0-X class is (a) or (b) and that are still not ok at the tip.
open_ab = [(t, c, a.get(t, "absent")) for t, c in classes.items() if c[:1] in "ab" and a.get(t) != "ok"]
print("\n# summary", file=sys.stderr)
print(Counter((r[1], r[2], r[3].split(" ")[0]) for r in rows).most_common(), file=sys.stderr)
print("class a/b ids not ok at tip:", len(open_ab), file=sys.stderr)
for item in open_ab:
    print("  ", *item, file=sys.stderr)
print("modules u0/tip:", len(before), len(after), sorted(set(before) ^ set(after)), file=sys.stderr)
