import yaml, pymysql, json, re
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port',3306)), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("select table_name,column_name from information_schema.columns where table_schema=%s and (column_name like '%%base%%' or column_name like '%%url%%' or column_name='extra')", (c['name'],))
print(cur.fetchall())
ids=('2c389e2aa7a111f19b903bcfa63b3c9b','2c389cc2a7a111f19b903bcfa63b3c9b')
cur.execute("select table_name from information_schema.columns where table_schema=%s and column_name='id' and table_name like 'tenant%%'", (c['name'],))
for (t,) in cur.fetchall():
    cur.execute(f"show columns from `{t}`"); cols=[r[0] for r in cur.fetchall()]
    try:
        cur.execute(f"select * from `{t}` where id in %s", (ids,))
    except Exception as e: continue
    for r in cur.fetchall():
        print(t, {k: (str(v)[:200]) for k,v in zip(cols,r) if 'key' not in k.lower() and 'secret' not in k.lower()})
