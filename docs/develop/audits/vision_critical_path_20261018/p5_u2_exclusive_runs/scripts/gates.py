# gates.py OUTDIR — the per-document gate verdict of the exclusive re-parse queue. Reads what the driver collected in
# OUTDIR (meta.env, analysis.json from analyze_u2m.py, enrich_window.json from summarize_window.py, ledger.tsv,
# steps.tsv, documents.tsv) and writes OUTDIR/result.json. Prints one line: "GREEN ..." or "RED <failed gates> ...".
# Gates (design section 5, operator 2026-11-11): non-reclaimable peak (memory.current - file) <= 16 GiB over the parse
# window (gate line to terminal), the composite beside it; /tmp max <= 768 MiB; memory.events oom_kill unchanged and the
# same ingestor container; the task COMPLETED; ledger rows = ranges and task-log steps = 2 x ranges; log scan
# (byte drift|traceback|panic, ingestor and API, from the admission on) = 0; the watchdog did not fire. Procedure checks
# also gated: the large-source gate line was logged for the document; the enrichment row (if one was created) reached
# a terminal state within its bound, and the enrichment window's non-reclaimable peak <= 16 GiB (the queue's addition:
# the design only reports it). Cross-check, not a gate: 69f1d25c chunk/token counts vs f9478b05's 25,395 / 617,129.
import json, os, re, sys

o = sys.argv[1]
GiB = 2**30
LIMIT_NR = 16 * GiB
LIMIT_TMP_MIB = 768


def rows(name):
    p = os.path.join(o, name)
    if not os.path.exists(p):
        return None
    return [l.rstrip("\n").split("\t") for l in open(p, errors="replace") if l.strip()]


def load(name):
    p = os.path.join(o, name)
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None


meta = {}
for line in open(os.path.join(o, "meta.env")):
    if "=" in line:
        k, v = line.rstrip("\n").split("=", 1)
        meta[k] = v
doc, admit = meta["DOC"], int(meta["ADMIT_MS"])
an = load("analysis.json") or {}
ew = load("enrich_window.json")
g = {}


def gate(name, ok, **detail):
    g[name] = dict(verdict="PASS" if ok else "FAIL", **detail)


wp = an.get("window_peaks") or {}
nr = wp.get("nonreclaim_max_gib")
gate("nonreclaim_peak_le_16gib", nr is not None and nr * GiB <= LIMIT_NR, nonreclaim_max_gib=nr,
     composite_max_gib=wp.get("comp_max_gib"), mem_cur_max_gib=wp.get("mem_cur_max_gib"), at_ms=wp.get("nonreclaim_max_at"),
     at_peak=wp.get("at_nonreclaim_peak"), window=an.get("window"))
wt = an.get("window_tmp") or {}
tm = wt.get("tmp_max_mib")
gate("tmp_le_768mib", tm is not None and tm <= LIMIT_TMP_MIB, tmp_max_mib=tm, docling_entries_max=wt.get("docling_entries_max"))
ob, oa = meta.get("OOM_BEFORE"), meta.get("OOM_AFTER")
same = meta.get("CID_BEFORE") and meta.get("CID_BEFORE") == meta.get("CID_AFTER")
gate("oom_kill_unchanged", ob not in (None, "") and ob == oa and bool(same), oom_kill_before=ob, oom_kill_after=oa,
     same_container=bool(same))
st = meta.get("STATUS", "")
gate("completed", st == "COMPLETED", status=st)

# ledger rows = ranges; steps = 2 x ranges (rows of this run only: created at or after the admission)
led = [r for r in (rows("ledger.tsv") or []) if len(r) >= 6 and r[0] == doc and int(r[4]) >= admit - 1000]
stp = [r for r in (rows("steps.tsv") or []) if len(r) >= 3 and r[0] == doc and int(r[2]) >= admit - 1000]
canon = [r[1] for r in stp if re.fullmatch(r"canonical \d+-\d+", r[1])]
index = [r[1] for r in stp if re.fullmatch(r"index \d+-\d+", r[1])]
ranges = len(set(c.split(" ", 1)[1] for c in canon))
same_set = set(c.split(" ", 1)[1] for c in canon) == set(c.split(" ", 1)[1] for c in index)
prog = {}
for r in led:
    prog[r[3]] = prog.get(r[3], 0) + 1
gate("ledger_rows_eq_ranges", ranges > 0 and len(led) == ranges, ledger_rows=len(led), ranges=ranges, ledger_progress=prog)
gate("steps_eq_2x_ranges", ranges > 0 and len(canon) + len(index) == 2 * ranges and same_set, canonical_steps=len(canon),
     index_steps=len(index), same_ranges=same_set)
li, la = meta.get("LOGSCAN_INGESTOR", ""), meta.get("LOGSCAN_API", "")
gate("log_scan_clean", li == "0" and la == "0", ingestor=li, api=la, pattern="byte drift|traceback|panic")
wd = meta.get("WATCHDOG", "")
gate("watchdog_not_fired", wd == "none", watchdog=wd)
gate("gate_line_logged", an.get("gate_line_ms") is not None, gate_line_ms=an.get("gate_line_ms"),
     seconds_after_admission=round((an["gate_line_ms"] - admit) / 1000, 1) if an.get("gate_line_ms") else None)
en = meta.get("ENRICH", "")
enr = None if not ew else ew.get("nonreclaim_max_gib")
gate("enrichment_terminal", en in ("terminal", "none", "skipped"), enrichment=en, rows=meta.get("ENRICH_ROWS", ""))
gate("enrichment_nonreclaim_le_16gib", ew is None or enr is None or enr * GiB <= LIMIT_NR, nonreclaim_max_gib=enr,
     composite_max_gib=None if not ew else ew.get("comp_max_gib"), window=None if not ew else ew.get("window"))

notes = {"child_wait_lines": meta.get("CHILD_WAIT_LINES"), "drain_lines": meta.get("DRAIN_LINES"),
         "cuda_oom_lines": meta.get("CUDA_OOM"), "other_active_tasks_max": meta.get("OTHER_ACTIVE_MAX"),
         "alone": meta.get("OTHER_ACTIVE_MAX") == "0" and meta.get("CHILD_WAIT_LINES") == "0"}
docs = [r for r in (rows("documents.tsv") or []) if r and r[0] == doc]
if docs:
    notes["chunk_num"], notes["token_num"] = int(docs[0][1]), int(docs[0][2])
if doc.startswith("69f1d25c") and docs:
    notes["crosscheck_vs_f9478b05"] = {"expected": [25395, 617129], "got": [notes["chunk_num"], notes["token_num"]],
                                       "match": [notes["chunk_num"], notes["token_num"]] == [25395, 617129]}
failed = [k for k, v in g.items() if v["verdict"] != "PASS"]
res = {"doc": doc, "dataset": meta.get("DS"), "source_bytes": int(meta.get("SRC", 0)), "admit_ms": admit,
       "terminal_ms": meta.get("TERMINAL_MS"), "enrich_end_ms": meta.get("ENRICH_END_MS"),
       "verdict": "GREEN" if not failed else "RED", "failed": failed, "gates": g, "notes": notes,
       "task_wall_s": an.get("task_wall_s"), "child_kinds": an.get("child_kinds"), "window_gpu": an.get("window_gpu"),
       "enrichment_window": ew}
json.dump(res, open(os.path.join(o, "result.json"), "w"), indent=1)
print("%s %s nonreclaim %s GiB (composite %s) tmp %s MiB oom %s->%s status %s ledger %d/ranges %d steps %d log %s/%s%s" % (
    res["verdict"], ",".join(failed) or "-", nr, wp.get("comp_max_gib"), tm, ob, oa, st, len(led), ranges,
    len(canon) + len(index), li, la, (" crosscheck %s" % notes["crosscheck_vs_f9478b05"]["got"]) if "crosscheck_vs_f9478b05" in notes else ""))
