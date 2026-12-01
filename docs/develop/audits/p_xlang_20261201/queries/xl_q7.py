import yaml, pymysql, json, time
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port',3306)), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
since = int((time.time()-90*86400)*1000)
for did in ('00722482','ab668b12','9f3f7f84','d2fc809a','8d737d04','5d68309a','eb9fe09a','eae1f4a2','1c384c46'):
    cur.execute("select id,kb_ids,status from dialog where id like %s", (did+'%',))
    r=cur.fetchone(); kbs=json.loads(r[1] or '[]')
    cur.execute("select count(*), max(update_time) from conversation where dialog_id=%s and update_time>=%s", (r[0], since))
    n,mx=cur.fetchone()
    cur.execute("select count(*) from conversation where dialog_id=%s", (r[0],))
    tot=cur.fetchone()[0]
    print(did, 'status', r[2], 'kbs', len(kbs), 'conv90d', n, 'convAll', tot, 'last', time.strftime('%Y-%m-%d', time.gmtime(mx/1000)) if mx else None)
