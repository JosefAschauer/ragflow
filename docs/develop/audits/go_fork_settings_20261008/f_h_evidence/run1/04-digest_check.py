"""Recompute the fork's queue_tasks digest (task_service.py:673-684) from the stored fork_document_config row and the
document/dataset/tenant fields Go's planRecords sends (runner.go:623-626), as the sidecar sees them: Go reads the row
into a map (float64), json.Marshal sorts keys and spells integral floats as integers; Python parses that JSON.
    digest_check.py <meta.json> <raw parser_config row> <from_page> <to_page> <expected digest>"""
import json, sys
import xxhash

meta = json.load(open(sys.argv[1]))
raw = open(sys.argv[2]).read()

def go_roundtrip(v):
    if isinstance(v, dict):
        return {k: go_roundtrip(v[k]) for k in sorted(v)}
    if isinstance(v, list):
        return [go_roundtrip(x) for x in v]
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v

pc = go_roundtrip(json.loads(raw))
chunking = {"id": meta["id"], "kb_id": meta["kb_id"], "parser_id": "naive", "parser_config": pc, "size": meta["size"],
            "content_hash": meta["content_hash"], "language": meta["language"], "embd_id": meta["embd_id"],
            "tenant_id": meta["tenant_id"], "img2txt_id": meta["img2txt_id"], "asr_id": meta["asr_id"], "llm_id": meta["llm_id"]}
chunking = json.loads(json.dumps(chunking, sort_keys=True))  # the Go-marshalled record, parsed by the sidecar
h = xxhash.xxh64()
for field in sorted(chunking):
    if field == "parser_config":
        for k in ("raptor", "graphrag"):
            chunking[field].pop(k, None)
    h.update(str(chunking[field]).encode("utf-8"))
for v in (meta["id"], int(sys.argv[3]), int(sys.argv[4])):
    h.update(str(v).encode("utf-8"))
got = h.hexdigest()
print(json.dumps({"recomputed": got, "ledger": sys.argv[5], "equal": got == sys.argv[5]}))
