import json, sys, yaml, pymysql
# U3-D input (read-only, production): the six instances of tenant 18ae692a behind api.x.ai, the HF router, DashScope
# and the LAN LiteLLM (ENUMERATION.md "U3-D"), with their tenant_model rows, as one JSON document on stdout.
# Key material goes to stdout only: the caller redirects it into a mode-600 scratchpad file and never prints it.
IDS = ("0e8dbf4264ec11f1804fb58a6625a380", "0e890ac464ec11f1804fb58a6625a380", "23c67032a7a111f19b903bcfa63b3c9b",
       "9fd4bfca64c711f1b3204f3172d6f903", "34c02f7c841a11f1846ce9b6364af647", "e687ed42843011f19910335f6e353b82")
PROVIDER = "290ba289604311f18295e1f56dd3f4e6"
ICOLS = ("id", "instance_name", "provider_id", "api_key", "status", "extra",
         "create_time", "create_date", "update_time", "update_date")
MCOLS = ("id", "model_name", "provider_id", "instance_id", "model_type", "status", "extra",
         "create_time", "create_date", "update_time", "update_date")
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c.get('port', 3306)), user=c['user'], password=c['password'],
                     database=c['name'])
cur = db.cursor()
cur.execute("SET SESSION TRANSACTION READ ONLY")
marks = ",".join(["%s"] * len(IDS))
cur.execute(f"select {','.join(ICOLS)} from tenant_model_instance where id in ({marks})", IDS)
inst = [dict(zip(ICOLS, r)) for r in cur.fetchall()]
cur.execute(f"select {','.join(MCOLS)} from tenant_model where instance_id in ({marks})", IDS)
models = [dict(zip(MCOLS, r)) for r in cur.fetchall()]
if len(inst) != len(IDS) or any(i["provider_id"] != PROVIDER for i in inst) or \
        any(m["provider_id"] != PROVIDER for m in models):
    sys.exit("export: unexpected instance set or provider")
json.dump({"instances": inst, "models": models}, sys.stdout, default=str)
