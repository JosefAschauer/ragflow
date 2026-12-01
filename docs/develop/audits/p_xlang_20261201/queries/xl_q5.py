import yaml, pymysql, json, re
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port',3306)), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("show columns from tenant_model_instance"); cols=[r[0] for r in cur.fetchall()]; print(cols)
cur.execute("select * from tenant_model_instance")
for r in cur.fetchall():
    d=dict(zip(cols,r)); ex=d.get('extra') or ''
    try: exj=json.loads(ex)
    except Exception: exj={}
    base = exj.get('base_url') or exj.get('api_base') or ''
    print(d['id'][:8], d.get('instance_name'), d.get('provider_id','')[:8], 'base', base, 'keys', sorted(k for k in exj if 'key' not in k.lower()))
