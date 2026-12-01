import yaml, pymysql, json
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port',3306)), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("select table_name from information_schema.columns where table_schema=%s and column_name='api_base'", (c['name'],))
tabs=[r[0] for r in cur.fetchall()]; print('TABLES with api_base', tabs)
ids=('2c389e2aa7a111f19b903bcfa63b3c9b','2c389cc2a7a111f19b903bcfa63b3c9b','2c3878b4a7a111f19b903bcfa63b3c9b','2c3878bea7a111f19b903bcfa63b3c9b')
for t in tabs:
    cur.execute(f"show columns from `{t}`"); cols=[r[0] for r in cur.fetchall()]
    if 'id' in cols:
        cur.execute(f"select * from `{t}` where id in %s", (ids,))
        for r in cur.fetchall():
            print(t, [ (k, v) for k,v in zip(cols,r) if k not in ('api_key',) and 'key' not in k][:12])
cur.execute("select id,name,status,llm_id,llm_setting from dialog where status='1'")
for id_,name,st,llm,ls in cur.fetchall():
    print('DLG', id_[:8], repr(name), llm, (ls or '')[:300])
