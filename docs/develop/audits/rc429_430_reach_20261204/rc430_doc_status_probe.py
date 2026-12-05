import yaml, pymysql
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'], read_timeout=30)
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("select d.status, count(*), sum(d.chunk_num>0) from document d join knowledgebase k on k.id=d.kb_id where k.status='1' group by d.status")
print("doc status / docs / docs with chunks:", cur.fetchall())
cur.execute("select count(*) from document d join knowledgebase k on k.id=d.kb_id where k.status='1' and d.status='0' and d.update_time > (unix_timestamp(now() - interval 90 day)*1000)")
print("disabled docs updated in 90d:", cur.fetchall())
