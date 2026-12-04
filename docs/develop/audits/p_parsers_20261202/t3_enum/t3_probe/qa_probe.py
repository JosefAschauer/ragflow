import os, sys, yaml, pymysql
# Q-A precheck: does production's image-row key equal the lab's chat-model-api-key? Only booleans leave.
h_raw, h_strip = sys.stdin.read().split()
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor(); cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("""select left(m.id,8), sha2(i.api_key,256) in (%s,%s), sha2(trim(i.api_key),256) in (%s,%s)
  from tenant_model m join tenant_model_instance i on i.id=m.instance_id
  where m.id like 'd04c6b8c%%' or m.id like '2c387eae%%'""", (h_raw, h_strip, h_raw, h_strip))
print([list(r) for r in cur.fetchall()])
