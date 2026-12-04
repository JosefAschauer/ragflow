import json, yaml, pymysql
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor(); cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("""select left(m.id,8), p.provider_name, m.model_name, m.model_type, i.instance_name,
  json_unquote(json_extract(i.extra,'$.base_url')), json_unquote(json_extract(i.extra,'$.api_base'))
  from tenant_model m left join tenant_model_instance i on i.id=m.instance_id
  left join tenant_model_provider p on p.id=m.provider_id where m.id like '62812a38%%'""")
print(json.dumps([list(r) for r in cur.fetchall()], default=str))
