#!/usr/bin/env bash
# check_agent.sh OUT [KNOWN_TEXT] — evaluate the A-agent §7 conditions from OUT/agentbot_sse.txt and OUT/retrieval_resp.json.
python3 -I - "$1" "${2:-}" <<'PY'
import json, sys
out, known = sys.argv[1], sys.argv[2]
ev = []
for line in open(out + "/agentbot_sse.txt", encoding="utf-8"):
    line = line.strip()
    if line.startswith("data:") and line[5:].strip() not in ("[DONE]", ""):
        ev.append(json.loads(line[5:]))
by = {}
for e in ev:
    by.setdefault(e.get("event"), []).append(e)
final = by["workflow_finished"][-1]["data"]
answer = final["outputs"] if isinstance(final["outputs"], str) else final["outputs"].get("content", "")
ref = by["message_end"][-1]["data"]["reference"]
chunks = ref.get("chunks") or []
retr = json.load(open(out + "/retrieval_resp.json"))["data"]["chunks"]
retr_ids = {c.get("id") or c.get("chunk_id") for c in retr}
res = {
    "events": [e.get("event") for e in ev],
    "answer_chars": len(answer),
    "reference_chunks": len(chunks),
    "reference_doc_aggs": ref.get("doc_aggs"),
    "reference_document_names": sorted({c.get("document_name") for c in chunks}),
    "reference_chunk_ids_in_retrieval": sum(1 for c in chunks if (c.get("id") or c.get("chunk_id")) in retr_ids),
    "reference_chunk_contents_in_answer": sum(1 for c in chunks if (c.get("content") or "").strip() and (c.get("content") or "").strip()[:200] in answer),
    "error_marker_in_sse": open(out + "/agentbot_sse.txt", encoding="utf-8").read().count("**ERROR**"),
    "error_events": len(by.get("error", [])),
}
if known:
    res["known_text_in_answer"] = known in answer
    res["known_text_in_reference_chunk"] = any(known in (c.get("content") or "") for c in chunks)
print(json.dumps(res, indent=1, ensure_ascii=False))
PY
