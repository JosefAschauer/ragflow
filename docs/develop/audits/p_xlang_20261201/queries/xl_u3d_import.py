import json, sys, yaml, pymysql
# U3-D lab write (ENUMERATION.md "U3-D"): reads xl_u3d_export.py's JSON on stdin and inserts the six instances and
# their tenant_model rows into the lab in one transaction, ids and timestamps kept. The LAN LiteLLM instances' base_url
# becomes http://litellm-gateway:4000/v1 (L14 P-XLANG U3 amendment); nothing else changes. Prints counts, checksums
# and key lengths only. Run inside ragflow-go-app-api-1: /lab-python/bin/python -B - <json path> < xl_u3d_import.py
# (the JSON staged in the container's /tmp tmpfs with mode 600 and removed afterwards).
LAN = "http://192.168.178.70:4000/v1"
LAB = "http://litellm-gateway:4000/v1"
with open(sys.argv[1]) as fh:
    doc = json.load(fh)
inst, models = doc["instances"], doc["models"]
ids = [i["id"] for i in inst]
for i in inst:
    extra = json.loads(i["extra"] or "{}")
    if extra.get("base_url") == LAN:
        extra["base_url"] = LAB
        i["extra"] = json.dumps(extra)
    print("instance", i["id"][:8], i["instance_name"], "keylen", len(i["api_key"] or ""),
          "base_url", extra.get("base_url"))
c = yaml.safe_load(open('/ragflow-go/lab-conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port', 3306)), user=c['user'], password=c['password'],
                     database=c['name'], autocommit=False)
cur = db.cursor()
marks = ",".join(["%s"] * len(ids))


def others():
    # Checksum of every lab row outside the copied ids (instances by id, models by instance_id).
    cur.execute(f"select count(*), md5(coalesce(group_concat(concat_ws('|',id,instance_name,provider_id,md5(api_key),"
                f"status,extra,update_time) order by id separator ';'),'')) from tenant_model_instance "
                f"where id not in ({marks})", ids)
    a = cur.fetchone()
    cur.execute(f"select count(*), md5(coalesce(group_concat(concat_ws('|',id,model_name,provider_id,instance_id,"
                f"model_type,status,extra,update_time) order by id separator ';'),'')) from tenant_model "
                f"where instance_id not in ({marks})", ids)
    return a, cur.fetchone()


cur.execute("SET SESSION group_concat_max_len = 1048576")
before = others()
try:
    for i in inst:
        cols = list(i)
        cur.execute(f"insert into tenant_model_instance ({','.join(cols)}) values ({','.join(['%s'] * len(cols))})",
                    [i[k] for k in cols])
    for m in models:
        cols = list(m)
        cur.execute(f"insert into tenant_model ({','.join(cols)}) values ({','.join(['%s'] * len(cols))})",
                    [m[k] for k in cols])
    cur.execute(f"select count(*) from tenant_model_instance where id in ({marks})", ids)
    n_inst = cur.fetchone()[0]
    cur.execute(f"select count(*) from tenant_model where instance_id in ({marks})", ids)
    n_mod = cur.fetchone()[0]
    after = others()
    print("inserted instances", n_inst, "of", len(inst), "models", n_mod, "of", len(models))
    print("other rows before", before, "after", after)
    if n_inst != len(inst) or n_mod != len(models) or before != after:
        raise RuntimeError("count or checksum mismatch")
    db.commit()
    print("COMMITTED")
except Exception as e:
    db.rollback()
    print("ROLLED BACK", type(e).__name__, str(e)[:200])
    sys.exit(1)
