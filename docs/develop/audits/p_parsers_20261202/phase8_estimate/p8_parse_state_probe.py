import json, sys, yaml, pymysql
ids = json.load(sys.stdin)
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor(); cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("select d.id, d.run, d.chunk_num, d.status, json_unquote(json_extract(d.parser_config,'$.layout_recognize')), d.parser_id, left(d.kb_id,8) from document d")
rows = cur.fetchall(); s = set(ids)
import collections as C
print("docs total", len(rows))
print("with points: run/chunks>0/layout/pid", C.Counter((r[1], r[2] > 0, r[4], r[5]) for r in rows if r[0] in s).most_common(12))
print("without points: run/chunks>0/layout", C.Counter((r[1], r[2] > 0, r[4]) for r in rows if r[0] not in s).most_common(12))
print("point doc ids not in MySQL", len(s - {r[0] for r in rows}))
