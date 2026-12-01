import yaml, pymysql, json
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port',3306)), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
pats = ['api-x-ai','router-huggingface-co','dashscope','grok','qwen-plus','Qwen2.5-VL-72B']
for t in ['tenant','user_tenant','dialog','knowledgebase']:
    cur.execute(f"show columns from `{t}`"); cols=[r[0] for r in cur.fetchall()]
    cur.execute(f"select * from `{t}`")
    for r in cur.fetchall():
        d=dict(zip(cols,r))
        for k,v in d.items():
            s=str(v)
            for p in pats:
                if p.lower() in s.lower() and 'key' not in k.lower():
                    i=s.lower().find(p.lower())
                    print(t, str(d.get('id'))[:8], d.get('name') or d.get('nickname'), d.get('status'), k, s[max(0,i-60):i+60].replace('\n',' '))
cur.execute("select id,model_name,model_type,instance_id from tenant_model where instance_id like '0e8dbf42%%' or instance_id like '1ef866a6%%' or instance_id like '1f1737ac%%' or instance_id like '0e890ac4%%' or instance_id like '1ef55614%%' or instance_id like '1f13f920%%' or instance_id like '1ef5c0e0%%' or instance_id like '1f146810%%' or instance_id like '23c67032%%'")
for r in cur.fetchall(): print('TM', r)
