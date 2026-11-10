# sampler200.py CGROUP_DIR OUTDIR MAXSECONDS — every 200 ms: the ingestor cgroup's memory.current and the memory.stat
# fields anon, shmem, file, kernel_stack, pagetables, slab_unreclaimable, sock, and every sidecar child's VmRSS and VmHWM
# (/proc/PID/status). A child is any process of the cgroup whose cmdline contains /sidecar/canonical.py (canonical,
# index, plan and enrich modes share that command line; the mode is on stdin, so the kind is assigned afterwards from
# the task log). Writes OUTDIR/mem200.tsv (one row per sample) and OUTDIR/children200.tsv (one row per child when it is
# gone or at the end: pid, kernel start ticks, first/last seen epoch ms, max VmRSS, last VmHWM, samples).
# Stops at OUTDIR/stop or MAXSECONDS.
import os, sys, time

cg, out, maxs = sys.argv[1], sys.argv[2], int(sys.argv[3])
FIELDS = ("anon", "shmem", "file", "kernel_stack", "pagetables", "slab_unreclaimable", "sock")
end = time.time() + maxs
mem = open(os.path.join(out, "mem200.tsv"), "a", buffering=1)
kids_f = open(os.path.join(out, "children200.tsv"), "a", buffering=1)
if mem.tell() == 0:
    mem.write("epoch_ms\tmem_cur\t" + "\t".join(FIELDS) + "\tnonreclaim\tn_child\tn_other_py\tchildren(pid:rss_kb:hwm_kb)\n")
if kids_f.tell() == 0:
    kids_f.write("pid\tstart_ticks\tfirst_ms\tlast_ms\tmax_rss_kb\thwm_kb\tsamples\n")
live = {}  # pid -> [start_ticks, first_ms, last_ms, max_rss, hwm, n]


def read(path):
    with open(path) as f:
        return f.read()


def flush(pid):
    s = live.pop(pid)
    kids_f.write("%s\t%s\t%d\t%d\t%d\t%d\t%d\n" % (pid, s[0], s[1], s[2], s[3], s[4], s[5]))


while time.time() < end and not os.path.exists(os.path.join(out, "stop")):
    t0 = time.time()
    ms = int(t0 * 1000)
    try:
        cur = int(read(cg + "/memory.current"))
        st = dict(l.split() for l in read(cg + "/memory.stat").splitlines())
        procs = read(cg + "/cgroup.procs").split()
    except OSError:
        time.sleep(0.2)
        continue
    seen, parts, other = set(), [], 0
    for p in procs:
        try:
            cl = read("/proc/%s/cmdline" % p)
            if "/sidecar/canonical.py" not in cl:
                if "python" in cl:
                    other += 1
                continue
            status = read("/proc/%s/status" % p)
            start = read("/proc/%s/stat" % p).rsplit(")", 1)[1].split()[19]
        except OSError:
            continue
        v = {}
        for line in status.splitlines():
            if line.startswith(("VmRSS:", "VmHWM:")):
                v[line[:5]] = int(line.split()[1])
        rss, hwm = v.get("VmRSS", 0), v.get("VmHWM", 0)
        key = p
        if key in live and live[key][0] != start:
            flush(key)
        s = live.setdefault(key, [start, ms, ms, 0, 0, 0])
        s[2], s[3], s[4], s[5] = ms, max(s[3], rss), max(s[4], hwm), s[5] + 1
        seen.add(key)
        parts.append("%s:%d:%d" % (p, rss, hwm))
    for p in [p for p in live if p not in seen]:
        flush(p)
    vals = [int(st.get(k, 0)) for k in FIELDS]
    mem.write("%d\t%d\t%s\t%d\t%d\t%d\t%s\n" % (ms, cur, "\t".join(map(str, vals)), cur - int(st.get("file", 0)),
                                             len(parts), other, ",".join(parts) or "-"))
    el = time.time() - t0
    if el < 0.2:
        time.sleep(0.2 - el)
for p in list(live):
    flush(p)
