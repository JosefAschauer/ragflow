"""Gate D6 DeepDOC variance.

For each lab chunk outside the stable set of two recordings, finds the recorded chunk
with the closest content (ties go to a variant equal in every field) and prints the content ratio, the character edit counts
(inserted, deleted, replaced) and the fields that differ. Prints no document text.

    python3 d6_variance.py <record-1.json> <record-2.json> <lab points.json>
"""
import os
import difflib, json, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import d6_selfcheck as d
a, b = (d.chunks(json.load(open(p))) for p in sys.argv[1:3])
lab = {p["payload"]["id"]: p["payload"] for p in json.load(open(sys.argv[3]))}
stable = {i for i in set(a) & set(b) if d.same(d.strip(a[i]), d.strip(b[i]))}
recs = list(a.values()) + list(b.values())
for cid in sorted(set(lab) - stable):
    t = lab[cid].get("content_with_weight", "")
    # Closest content first; among equal content, a variant whose every field matches.
    best = max(recs, key=lambda r: (difflib.SequenceMatcher(None, r.get("content_with_weight", ""), t, autojunk=False).ratio(),
                                    not d.compare(r, lab[cid])[0]))
    sm = difflib.SequenceMatcher(None, best.get("content_with_weight", ""), t, autojunk=False)
    ins = sum(j2 - j1 for op, i1, i2, j1, j2 in sm.get_opcodes() if op == "insert")
    dele = sum(i2 - i1 for op, i1, i2, j1, j2 in sm.get_opcodes() if op == "delete")
    rep = sum(max(i2 - i1, j2 - j1) for op, i1, i2, j1, j2 in sm.get_opcodes() if op == "replace")
    diff = d.compare(best, lab[cid])[0]
    print(f"{cid[:8]} ratio {sm.ratio():.4f} inserted {ins} deleted {dele} replaced {rep} exact {not diff} fields {diff}")
