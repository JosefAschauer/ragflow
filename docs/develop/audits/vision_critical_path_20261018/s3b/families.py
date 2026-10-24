"""S3b: group recorded Qdrant requests into shape families (filter structure, not values) joined with the
gateway verdicts of classify.sh. Usage: families.py <store.jsonl> <verdicts.jsonl>"""
import collections, json, sys

def vtype(v):
    if isinstance(v, list):
        kinds = sorted({type(x).__name__ for x in v})
        return "list[%s]" % "|".join(kinds)
    return type(v).__name__

def clause_sig(c):
    if "is_empty" in c:
        return "is_empty(%s)" % c["is_empty"]["key"]
    if "match" in c:
        (mt, mv), = c["match"].items()
        return "%s:%s=%s" % (c["key"], mt, vtype(mv))
    if "range" in c:
        return "%s:range%s" % (c["key"], sorted(c["range"]))
    return json.dumps(c, sort_keys=True)

def sig(method, path, body):
    p = path.replace("/qdrant", "").split("/")
    name = p[2]
    kind = "meta" if "doc_meta" in name else ("vision" if name.endswith("_vision") else "text")
    route = method + " /" + "/".join(p[3:])
    if not body:
        return (kind, route)
    b = json.loads(body)
    f = b.get("filter") or {}
    must = tuple(sorted(clause_sig(c) for c in f.get("must", [])))
    must_not = tuple(sorted(clause_sig(c) for c in f.get("must_not", [])))
    env = tuple(sorted("%s=%s" % (k, json.dumps(v) if k in ("with_vector", "with_payload") else vtype(v))
                       for k, v in b.items() if k not in ("filter", "query", "prefetch", "ids")))
    return (kind, route, "must" + str(must), "must_not" + str(must_not), env)

store = {}
for line in open(sys.argv[1]):
    r = json.loads(line)
    if r.get("route") == "qdrant":
        store[r["seq"]] = r
fam = collections.OrderedDict()
for line in open(sys.argv[2]):
    v = json.loads(line)
    r = store[v["seq"]]
    key = sig(r["method"], r["path"], r.get("body")) + (v["shape"], v["refusal"] or "ADMIT")
    f = fam.setdefault(key, {"n": 0, "labels": collections.Counter(), "example_seq": v["seq"]})
    f["n"] += 1
    f["labels"][r["label"]] += 1
for key, f in sorted(fam.items(), key=lambda kv: (kv[0][-1] == "ADMIT", kv[0])):
    print(f["n"], "seq", f["example_seq"], "turns", len(f["labels"]))
    for part in key:
        print("   ", part)
