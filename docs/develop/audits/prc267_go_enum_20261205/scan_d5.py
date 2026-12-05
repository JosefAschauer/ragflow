import json, sys

def mode(v):
    if not v or not isinstance(v, str):
        return "none"
    v = v.strip().lower()
    return v if v in ("int8", "binary") else "none"

def walk(node, path, hits):
    if isinstance(node, dict):
        kb = node.get("kb_parser_config")
        doc = node.get("parser_config")
        if doc is None and isinstance(node.get("doc"), dict):
            doc = node["doc"].get("parser_config")
        if isinstance(kb, dict) and kb and isinstance(doc, dict):
            if kb.get("vision_quantization") is None and mode(doc.get("vision_quantization")) != "none":
                hits.append((path, doc.get("vision_quantization"), "vision_quantization" in kb,
                             kb.get("enable_vision_rag"), doc.get("enable_vision_rag")))
        for k, v in node.items():
            walk(v, path + "/" + str(k), hits)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            walk(v, path + "/" + str(i), hits)

for f in sys.argv[1:]:
    with open(f) as fh:
        data = json.load(fh)
    hits = []
    walk(data, "", hits)
    print(f, len(hits))
    for h in hits[:8]:
        print("  ", h)
