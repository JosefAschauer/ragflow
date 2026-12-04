import json, sys, yaml, pymysql, collections as C
ids = json.load(sys.stdin)
c = yaml.safe_load(open('/ragflow/conf/service_conf.yaml'))['mysql']
db = pymysql.connect(host=c['host'], port=int(c['port']), user=c['user'], password=c['password'], database=c['name'])
cur = db.cursor(); cur.execute("SET SESSION TRANSACTION READ ONLY")
cur.execute("select id, coalesce(progress_msg,''), process_begin_at, update_time from document where id in (" + ",".join(["%s"]*len(ids)) + ")", ids)
out = C.Counter()
dates = []
for did, msg, begin, upd in cur.fetchall():
    out[("visual_detected" if "Visual model detected" in msg else "no_detect",
         "visual_error" if "Visual model error" in msg else "no_error",
         "msg_empty" if not msg.strip() else "msg")] += 1
    dates.append(str(begin)[:10])
print(out.most_common()); print(C.Counter(dates).most_common())
cur.execute("select update_time, create_time from tenant where id like '18ae692a%%'"); print("tenant times", cur.fetchone())
