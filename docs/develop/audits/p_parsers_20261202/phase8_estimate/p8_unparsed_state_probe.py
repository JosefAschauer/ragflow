import json, sys, yaml, pymysql, collections as C
# Phase 8 estimate, read-only prod probe: for the gated documents without chunks, were they ever parsed?
# Counts only. stdin: JSON id list. Run in ragflow_test under `timeout 60`.
ids = json.load(sys.stdin)
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor(); cur.execute("SET SESSION TRANSACTION READ ONLY")
out = C.Counter(); months = C.Counter(); tasks = 0
for i in range(0, len(ids), 1000):
    part = ids[i:i + 1000]
    ph = ",".join(["%s"] * len(part))
    cur.execute(f"select process_begin_at is null, progress, coalesce(progress_msg,'') = '', left(from_unixtime(create_time/1000),7) from document where id in ({ph})", part)
    for nb, prog, empty, month in cur.fetchall():
        out[(f"begin_null={nb}", f"progress={prog}", f"msg_empty={empty}")] += 1
        months[month] += 1
    cur.execute(f"select count(distinct doc_id) from task where doc_id in ({ph})", part)
    tasks += cur.fetchone()[0]
print(out.most_common()); print(sorted(months.items())); print("docs with any task row", tasks)
