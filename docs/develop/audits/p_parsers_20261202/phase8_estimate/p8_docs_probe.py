import json, yaml, pymysql
# Phase 8 estimate, read-only prod probe (1/2): the figure_description gate per document, as canonical.py:90-107
# decides it (non-EPUB, layout DeepDOC by default, tenant img2txt_id set). Only ids, suffixes, flags and counts
# leave the database; no names, no content. Run in ragflow_test under `timeout 60`.
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("""select d.id, d.kb_id, k.tenant_id, d.parser_id, d.type, d.name, d.status, d.run, d.chunk_num,
  d.size, d.parser_config, coalesce(t.img2txt_id,'')
  from document d join knowledgebase k on k.id = d.kb_id join tenant t on t.id = k.tenant_id""")
rows = []
for did, kb, tid, pid, dtype, name, status, run, chunks, size, pc, img in cur.fetchall():
    pc = json.loads(pc) if isinstance(pc, str) and pc else (pc or {})
    epub = pid in {"naive", "general"} and dtype == "doc" and isinstance(name, str) and name.lower().endswith(".epub")
    layout = pc.get("layout_recognize", "DeepDOC")
    gated = (not epub) and layout == "DeepDOC" and bool(img)
    if not gated:
        continue
    suffix = name.rsplit(".", 1)[-1].lower() if isinstance(name, str) and "." in name else ""
    toc = pc.get("toc_extraction") is True
    extras = (pc.get("auto_keywords") or 0) > 0 or (pc.get("auto_questions") or 0) > 0
    ctx = int(pc.get("image_context_size", 0) or 0)
    rows.append([did, kb, tid[:8], pid, suffix, str(status), str(run), int(chunks or 0), int(size or 0),
                 int(toc), int(extras), ctx])
print(json.dumps(rows))
