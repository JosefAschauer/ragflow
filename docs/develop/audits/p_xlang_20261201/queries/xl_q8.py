import yaml, pymysql, json
# U3 amendment facts (read-only): the provider, instance and model rows behind the LAN LiteLLM gateway, api.x.ai,
# the HF router and DashScope. Prints key lengths only, never key material.
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port',3306)), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("describe tenant_model_provider")
print('provider cols', [r[0] for r in cur.fetchall()])
cur.execute("describe tenant_model")
print('model cols', [r[0] for r in cur.fetchall()])
cur.execute("select i.id,i.instance_name,i.provider_id,length(i.api_key),i.status,i.extra from tenant_model_instance i "
            "where i.extra like %s or i.extra like %s or i.extra like %s or i.extra like %s",
            ('%192.168.178.70%', '%api.x.ai%', '%router.huggingface.co%', '%dashscope%'))
inst = cur.fetchall()
for r in inst:
    print('instance', r[0], r[1], 'provider', r[2], 'keylen', r[3], r[4], r[5])
    cur.execute("select * from tenant_model_provider where id=%s", (r[2],))
    print('  provider', cur.fetchone())
    cur.execute("select id,model_name,model_type,status from tenant_model where instance_id=%s", (r[0],))
    for m in cur.fetchall():
        print('  model', m)
