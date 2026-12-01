import yaml, pymysql, json
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port',3306)), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("select id,llm_factory,llm_name,model_type,api_base from tenant_llm where id in ('2c389e2aa7a111f19b903bcfa63b3c9b','2c389cc2a7a111f19b903bcfa63b3c9b','2c3878b4a7a111f19b903bcfa63b3c9b','2c3878bea7a111f19b903bcfa63b3c9b')")
for r in cur.fetchall(): print('ID', r)
cur.execute("select id,llm_factory,llm_name,model_type,api_base from tenant_llm where api_base like 'https%'")
https = {r[0]: r for r in cur.fetchall()}
names = {r[2] for r in https.values()}
cur.execute("select id,name,status,llm_id,tenant_llm_id,llm_setting,prompt_config from dialog")
for id_,name,st,llm,tllm,ls,pc in cur.fetchall():
    blob = (llm or '')+(tllm or '')+(ls or '')+(pc or '')
    hits = [h for h,r in https.items() if h in blob] + [n for n in names if n.split('___')[0] in blob]
    if hits: print('DLG', id_[:8], repr(name), st, llm, sorted(set(hits)))
cur.execute("select distinct model_type from tenant_llm")
print('TYPES', cur.fetchall())
