import yaml, pymysql, json
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port',3306)), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("select id,name,llm_id,tenant_llm_id,status,prompt_config,llm_setting from dialog")
for id_,name,llm,tllm,st,pc,ls in cur.fetchall():
    try: p = json.loads(pc or '{}')
    except Exception: p = {}
    if p.get('cross_languages'):
        print(id_[:8], repr(name), 'status', st, 'llm', llm, 'tenant_llm_id', tllm, 'langs', p.get('cross_languages'), 'keyword', p.get('keyword'), 'reasoning', p.get('reasoning'))
cur.execute("select llm_factory,llm_name,model_type,api_base,count(*) from tenant_llm where api_base like 'https%' group by 1,2,3,4")
for r in cur.fetchall(): print('TLLM', r)
