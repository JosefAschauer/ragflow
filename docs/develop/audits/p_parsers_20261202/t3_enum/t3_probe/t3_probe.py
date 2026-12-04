import json, yaml, pymysql
# T3 read-only prod probe: (1) do the two image defaults' OpenRouter rows share one key (SQL-side comparison,
# only booleans/counts leave the DB); (2) enrichment VLM lane demand (dataset pick, as vision_rag.py:195-204).
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
out = {}
cur.execute("""select p.tenant_id, p.provider_name, m.model_name, i.instance_name, left(m.instance_id,8),
  coalesce(length(i.api_key),0) > 0
  from tenant_model m left join tenant_model_instance i on i.id = m.instance_id
  left join tenant_model_provider p on p.id = m.provider_id
  where m.id like 'd04c6b8c%%' or m.id like '2c387eae%%'""")
out["image_rows"] = [list(r) for r in cur.fetchall()]
cur.execute("""select count(*), count(distinct sha2(i.api_key,256)), count(distinct m.instance_id)
  from tenant_model m join tenant_model_instance i on i.id = m.instance_id
  where m.id like 'd04c6b8c%%' or m.id like '2c387eae%%'""")
out["rows_distinct_keys_distinct_instances"] = list(cur.fetchone())
cur.execute("""select left(k.id,8), k.tenant_id, json_unquote(json_extract(k.parser_config,'$.artifact_enrichment_vlm_model')),
  json_extract(k.parser_config,'$.artifact_enrichment_enabled'),
  (select count(*) from document d where d.kb_id=k.id),
  (select count(*) from document d where d.kb_id=k.id and d.status='1')
  from knowledgebase k
  where coalesce(json_unquote(json_extract(k.parser_config,'$.artifact_enrichment_vlm_model')),'') not in ('','null')""")
out["enrichment_vlm_datasets"] = [list(r) for r in cur.fetchall()]
print(json.dumps(out, default=str))
