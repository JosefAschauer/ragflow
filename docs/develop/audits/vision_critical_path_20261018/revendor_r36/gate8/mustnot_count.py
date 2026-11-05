"""r36 gate 8: per classified shape, how many recorded Qdrant requests carry the RC-12 (c) clause
`must_not knowledge_graph_kwd any [entity, relation]` (anywhere in the body, prefetch leaves included).
Usage: python3 -B mustnot_count.py <store.jsonl> <classified_out.jsonl>"""
import collections
import json
import sys

CLAUSE = {"key": "knowledge_graph_kwd", "match": {"any": ["entity", "relation"]}}


def clauses(node):
    """Every must_not clause list in the body, wherever it sits (top-level filter or a prefetch leaf)."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "must_not" and isinstance(value, list):
                yield value
            else:
                yield from clauses(value)
    elif isinstance(node, list):
        for value in node:
            yield from clauses(value)


store = {}
for line in open(sys.argv[1]):
    row = json.loads(line)
    if row.get("route") == "qdrant":
        store[row["seq"]] = row
total = collections.Counter()
carrying = collections.Counter()
other_kg = collections.Counter()
refusals = collections.Counter()
for line in open(sys.argv[2]):
    out = json.loads(line)
    key = (out["kind"], out["shape"] + (" (continuation)" if out["continuation"] else ""))
    total[key] += 1
    if out["refusal"]:
        refusals[(key, out["refusal"])] += 1
    body = store[out["seq"]].get("body") or ""
    if not body:
        continue
    lists = list(clauses(json.loads(body)))
    if any(CLAUSE in lst for lst in lists):
        carrying[key] += 1
    elif "knowledge_graph_kwd" in body:
        other_kg[key] += 1
print("requests %d, refusals %d" % (sum(total.values()), sum(refusals.values())))
print("%-8s %-40s %6s %8s %s" % ("kind", "shape", "total", "clause", "other knowledge_graph_kwd use"))
for key in sorted(total):
    print("%-8s %-40s %6d %8d %d" % (key[0], key[1], total[key], carrying[key], other_kg[key]))
for (key, code), n in sorted(refusals.items()):
    print("refused %s %s: %s x%d" % (key[0], key[1], code, n))
