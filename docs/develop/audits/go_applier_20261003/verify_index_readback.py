"""Compare stored Qdrant points with the exact upsert bodies the gateway
forwarded (journal) and the canonical chunks sent to the index stage."""
import glob
import json
import math
import struct
import sys

work = sys.argv[1] if len(sys.argv) > 1 else "/tmp/ragflow-go-index-trial"
def f32(x):
    return struct.unpack("f", struct.pack("f", x))[0]


sent = {}
for path in sorted(glob.glob(f"{work}/journal/*.json")):
    record = json.load(open(path))
    if record["path"].endswith("/points") and record["method"] == "PUT":
        for point in record["body"]["points"]:
            sent[str(point["id"])] = point
stored = {p["id"]: p for p in json.load(open(f"{work}/out/readback-points.json"))}
chunks = {c["id"]: c for c in json.load(open(f"{work}/index-request.json"))["chunks"]}
report = {"sent": len(sent), "stored": len(stored), "points": []}
for pid, point in sent.items():
    got = stored[pid]
    dense = point["vector"]["dense"]
    norm = math.sqrt(sum(x * x for x in dense))
    expected = [f32(f32(x) / norm) for x in dense]
    # Qdrant stores cosine vectors L2-normalized as float32; compare every value.
    dense_ok = got["dense_len"] == len(dense) == len(got["dense_head"]) and all(
        abs(a - b) <= 1e-6 for a, b in zip(expected, got["dense_head"]))
    report_max = max(abs(a - b) for a, b in zip(expected, got["dense_head"]))
    lex_sent, lex_got = point["vector"]["text_lexical"], got["text_lexical"]
    lex_ok = lex_sent["indices"] == lex_got["indices"] and len(lex_sent["values"]) == len(lex_got["values"]) and all(
        abs(f32(a) - b) <= 1e-6 * max(1.0, abs(a)) for a, b in zip(lex_sent["values"], lex_got["values"]))
    sparse_sent = point["vector"].get("sparse") or {"indices": [], "values": []}
    sparse_got = got["sparse"] or {"indices": [], "values": []}
    sparse_ok = sparse_sent["indices"] == sparse_got["indices"] and len(sparse_sent["values"]) == len(sparse_got["values"]) and all(
        abs(f32(a) - b) <= 1e-6 * max(1.0, abs(a)) for a, b in zip(sparse_sent["values"], sparse_got["values"]))
    payload_ok = got["payload"] == point["payload"]
    chunk = chunks[point["payload"]["id"]]
    canonical_ok = all(point["payload"].get(k) == v for k, v in chunk.items() if not k.startswith("q_"))
    report["points"].append({"id": point["payload"]["id"], "dense_len": len(dense), "sent_norm": round(norm, 6),
                             "dense_ok": dense_ok, "dense_max_abs_diff": report_max, "text_lexical_ok": lex_ok, "sparse_ok": sparse_ok,
                             "payload_equal_sent": payload_ok, "canonical_fields_kept": canonical_ok})
report["coverage_ok"] = report["sent"] == len(chunks) == report["stored"] and \
    {p["id"] for p in report["points"]} == set(chunks)
report["all_ok"] = report["coverage_ok"] and all(all(v for k, v in p.items() if k.endswith("_ok") or k in ("payload_equal_sent", "canonical_fields_kept"))
                       for p in report["points"]) and report["sent"] == report["stored"]
print(json.dumps(report, indent=1))
sys.exit(0 if report["all_ok"] else 1)
