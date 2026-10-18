"""Read-only F-SET-6 evidence for the 31 re-stamped documents: production (repaired) vs lab parser_config."""
import hashlib, json, sys
sys.path.insert(0, "/home/jo/rf/ragflow_go/vision_sidecar/harness")
import q1e_driver as drv
import q1e_data_gates as gates

def unesc(s):
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            out.append({"n": "\n", "t": "\t", "0": "\0", "\\": "\\"}.get(s[i + 1], s[i + 1])); i += 2
        else:
            out.append(c); i += 1
    return "".join(out)

def fold(pc):
    flat = dict(pc); ext = flat.pop("ext", None)
    return {**ext, **flat} if isinstance(ext, dict) else flat

def digest(pc):
    return hashlib.sha256(json.dumps(pc, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

rec = json.load(open(sys.argv[1]))
_, m = gates.manifest(amendments=None)
want = m["snapshot_after"]["documents"]
ids = sorted(s.split()[1].rstrip(":") for s in rec["stop"] if s.startswith("document "))
prod = {r["id"]: r for r in drv.prod_select("SELECT id, run, progress, chunk_num, update_time, parser_config FROM document WHERE id IN (%s)" % gates.quoted(ids))}
lab = {r["id"]: r for r in gates.lab_sql("SELECT id, update_time, parser_config FROM document WHERE id IN (%s)" % gates.quoted(ids))}
docs = {}
for i in ids:
    p, l = json.loads(unesc(prod[i]["parser_config"])), json.loads(unesc(lab[i]["parser_config"]))
    docs[i] = {"from": want[i]["update_time"], "to": prod[i]["update_time"],
               "other_fields_equal": all(prod[i][k] == want[i][k] for k in ("run", "progress", "chunk_num")),
               "prod_has_ext": "ext" in p, "lab_has_ext": "ext" in l,
               "prod_parser_config_sha256": digest(p), "lab_effective_parser_config_sha256": digest(fold(l)),
               "equal": digest(p) == digest(fold(l)), "lab_update_time": lab[i]["update_time"]}
print(json.dumps({"n": len(ids), "all_equal": all(d["equal"] and d["other_fields_equal"] and not d["prod_has_ext"] for d in docs.values()),
                  "to_range": [min(d["to"] for d in docs.values()), max(d["to"] for d in docs.values())],
                  "documents": docs}, indent=1, sort_keys=True))
