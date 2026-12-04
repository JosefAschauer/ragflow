import json, yaml, pymysql, collections as C
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor(); cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("""select d.id, d.status, d.parser_id, json_extract(d.parser_config,'$.toc_extraction'),
  json_extract(d.parser_config,'$.auto_keywords'), json_extract(d.parser_config,'$.auto_questions'),
  json_unquote(json_extract(d.parser_config,'$.layout_recognize')), right(d.name,4), d.size
  from document d join knowledgebase k on k.id=d.kb_id where k.tenant_id like '18ae692a%%'""")
rows = cur.fetchall()
print(C.Counter((r[3], r[1], r[2]) for r in rows if r[3] not in (None, 'false')).most_common())
sel = [r for r in rows if r[1] == '1' and r[2] == 'naive' and (r[3] == 'true' or (r[4] not in (None,'0') and r[4] != 'null') or (r[5] not in (None, '0') and r[5] != 'null'))]
print(len(sel), [(r[0][:8], r[3], r[4], r[5], r[6], r[7], round(r[8]/1e6, 1)) for r in sel])
