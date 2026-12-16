"""RC-767 hold aggregation (plan V7): per transaction holding an X record lock on knowledge_compile_docs,
hold bounds: lo = last seen - first seen (sampling misses at most one period at the start),
hi = last seen - trx_started (trx_started has 1 s resolution, so hi overstates by up to 1 s). Prints one line per transaction, longest first, and the max gap
between ticks (the effective sampling period)."""
import sys
from datetime import datetime

FMT = "%Y-%m-%d %H:%M:%S.%f"


def ts(s):
    s = s.strip()
    return datetime.strptime(s if "." in s else s + ".000", FMT)


ticks, trx = [], {}
for line in open(sys.argv[1], encoding="utf-8"):
    f = line.rstrip("\n").split("\t")
    if f[0] == "tick":
        ticks.append(ts(f[1]))
    elif f[0] == "lock":
        now, tid, thread, started, data, mods, q = ts(f[1]), f[2], f[3], ts(f[4]), f[5], int(f[7]), f[8]
        r = trx.setdefault(tid, {"thread": thread, "started": started, "first": now, "last": now, "data": set(),
                                 "maxmods": 0, "queries": set()})
        r["maxmods"] = max(r["maxmods"], mods)
        r["queries"].add(q[:40])
        r["last"] = max(r["last"], now)
        r["data"].add(data)
gaps = [(b - a).total_seconds() for a, b in zip(ticks, ticks[1:])]
print(f"ticks={len(ticks)} span={(ticks[-1] - ticks[0]).total_seconds() if ticks else 0:.1f}s "
      f"max_tick_gap={max(gaps) if gaps else 0:.3f}s transactions={len(trx)}")
rows = sorted(trx.items(), key=lambda kv: kv[1]["last"] - kv[1]["started"], reverse=True)
print("hold_lo_s\thold_hi_s\ttrx_id\tthread\ttrx_started\tfirst_seen\tlast_seen\tlock_data\tmax_rows_modified\tqueries")
for tid, r in rows:
    print(f"{(r['last'] - r['first']).total_seconds():.3f}\t{(r['last'] - r['started']).total_seconds():.3f}\t{tid}\t{r['thread']}\t{r['started']}\t{r['first']}\t{r['last']}\t"
          f"{','.join(sorted(r['data']))}\t{r['maxmods']}\t{'|'.join(sorted(r['queries']))}")
