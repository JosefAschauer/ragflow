import json, yaml, pymysql
# Phase 8: which chat model each of the 7 DeepDOC chat documents resolves to. Read-only prod probe.
# The fork resolves document parser_config.llm_id, else the tenant llm_id (th.py:995-996, T2_DESIGN.md 2.2).
# Only ids, model ids and flags leave the database. Run in ragflow_test under `timeout 60`.
IDS = ["2522c93e0cbb11f19b762d90dc0b382c", "4a23c24294cf1a9d6f7e9421f202cbc8", "16384fe6c0a511f0b564560545c945d3",
       "f9853a3ac0a411f09dec560545c945d3", "fa0fb408c0a411f09dec560545c945d3", "fa7dbe26c0a411f09dec560545c945d3",
       "fb56af06c0a411f09dec560545c945d3"]
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("""select d.id, d.kb_id, d.parser_config, k.parser_config, t.llm_id
  from document d join knowledgebase k on k.id = d.kb_id join tenant t on t.id = k.tenant_id
  where d.id in (%s)""" % ",".join(["%s"] * len(IDS)), IDS)
for did, kb, dpc, kpc, tllm in cur.fetchall():
    dpc = json.loads(dpc) if isinstance(dpc, str) and dpc else (dpc or {})
    kpc = json.loads(kpc) if isinstance(kpc, str) and kpc else (kpc or {})
    print(json.dumps({"doc": did[:8], "kb": kb[:8], "doc_llm_id": dpc.get("llm_id"), "kb_pc_llm_id": kpc.get("llm_id"),
                      "tenant_llm_id": tllm, "resolved": dpc.get("llm_id") or tllm,
                      "toc": dpc.get("toc_extraction"), "kw": dpc.get("auto_keywords"),
                      "q": dpc.get("auto_questions"), "layout": dpc.get("layout_recognize")}))
