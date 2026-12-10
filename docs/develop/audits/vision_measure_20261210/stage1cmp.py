"""Stage-1 comparison on stored vectors, unit S1 (design_stage1.md r2). Runs inside a throwaway lab-app-image
container started by `run_stage1.sh` (run_harness.sh's flags, no token, no encoder egress), except `selftest`, which
runs on the host with no vendored import.

Reads only qdrant-go, through harness.py's read-only transport (scroll, query, count, retrieve-by-id, GETs). Calls
neither the encoder nor /retrieval. Writes only under /audit/res.

Subcommands (S1; each is one container call so peak RSS of the scan is not mixed with other work):
  gates                          G5, points_count + filtered counts, G1 (all questions), G4 (all questions),
                                 D1 on all three datasets (vectors retrieved by id) -> s1cmp_preflight.json "gates",
                                 res/s1cmp_d1.jsonl
  scan --dataset D --batch N     full live-filter scroll: G2 and G5 on every point, R32 client scores, G3 at the
       [--limit L]               end (full scans only), token distribution, per-batch RSS and time
                                 -> s1cmp_preflight.json "scan_<D>" (or "pilot_<D>" with --limit)
  selftest                       host: each comparator passes its good case and fails its bad case

Exit 1 on a failed gate. Status markers (phase, start, end, outcome, cause) go to res/s1cmp_<dataset>_status.jsonl;
run_stage1.sh records the container's exit code outside the worker.
"""
import argparse
import json
import math
import os
import resource
import statistics
import sys
import time
from pathlib import Path

import numpy as np

import harness as H

RES = H.RES
PREFLIGHT = RES / "s1cmp_preflight.json"
D1_OUT = RES / "s1cmp_d1.jsonl"
# design_stage1.md G1 (amendment A1): points_count per collection, checked before and after each dataset's scan.
# TCM includes 1,602 group points the live filter excludes (page 16,267 + region 254,206 + group 1,602).
EXPECTED_POINTS = {"TCM": 272075, "music": 4103, "Psychology": 3165}
K = H.CANDIDATE_K  # 128
BAND = 1e-4  # G3 score band at rank 128
G2_TOL = 1e-5
G1_SCORE_TOL = 1e-6
D1_ZERO_TOL = 1e-5
D1_BINS = ("t<=1", "1<t<=4", "4<t<=12", "t>12")
D1_MIN_BIN = 5
RSS_TARGET_KB = 2 * 1024 * 1024
TCM_SCAN_BUDGET_S = 3 * 3600
SCROLL_PAYLOAD = ["id", "doc_id", "page_num_int", "vision_scope_kwd", "kb_id", "available_int",
                  "vision_context_only_b", "artifact_group_kind", "navigation_kind_kwd"]


# ------------------------------------------------------------------ pure functions (host selftest covers them)
def maxsim(query, rows):
    """G3's scorer: float64 sum over query rows of the max dot product against the stored rows. Not the vendored
    maxsim_score (it strips zero rows and re-normalises)."""
    q = np.asarray(query, dtype=np.float64)
    r = np.asarray(rows, dtype=np.float64)
    return float(np.max(q @ r.T, axis=1).sum())


def maxsim_batch(qstack, starts, padded, mask):
    """The same scorer over a batch: qstack (R, d) is every question's rows stacked, starts the first row of each
    question; padded (B, m, d) the points' rows, mask (B, m) True where a row exists. Returns (n_questions, B)."""
    b, m, d = padded.shape
    s = (qstack @ padded.reshape(b * m, d).T).reshape(qstack.shape[0], b, m)
    s[:, ~mask] = -np.inf
    return np.add.reduceat(s.max(axis=2), starts, axis=0)


def pad_rows(arrays, width=32):
    b = len(arrays)
    d = arrays[0].shape[1]
    padded = np.zeros((b, width, d), dtype=np.float64)
    mask = np.zeros((b, width), dtype=bool)
    for i, a in enumerate(arrays):
        if a.shape[0] > width:
            raise ValueError("pad_rows: %d rows > %d" % (a.shape[0], width))
        padded[i, :a.shape[0]] = a
        mask[i, :a.shape[0]] = True
    return padded, mask


def max_abs_diff(a, b):
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if a.shape != b.shape:
        return math.inf
    return float(np.max(np.abs(a - b))) if a.size else 0.0


def d1_bin(n_tokens):
    """Tokens per row t = n/32, bins fixed before the run (design D1)."""
    t = n_tokens / 32.0
    if t <= 1:
        return D1_BINS[0]
    if t <= 4:
        return D1_BINS[1]
    if t <= 12:
        return D1_BINS[2]
    return D1_BINS[3]


def ranked(pairs):
    """(id, score) pairs ordered by score desc, then id: M2's tie rule."""
    return sorted(pairs, key=lambda p: (-p[1], p[0]))


def g1_compare(new, m2, tol=G1_SCORE_TOL):
    """G1: (c) re-run equals M2's (c) point for point (same ids in order, scores within tol, same tie flag)."""
    ids_new = [p["id"] for p in new["points"]]
    ids_m2 = [p["id"] for p in m2["points"]]
    diff = max((abs(a["score"] - b["score"]) for a, b in zip(new["points"], m2["points"])), default=0.0)
    ok = ids_new == ids_m2 and diff <= tol and bool(new.get("tie_at_cutoff")) == bool(m2.get("tie_at_cutoff"))
    first = next((i for i, (a, b) in enumerate(zip(ids_new, ids_m2)) if a != b), None)
    return {"ok": ok, "first_diff": first, "max_score_diff": diff, "n_new": len(ids_new), "n_m2": len(ids_m2),
            "tie_new": bool(new.get("tie_at_cutoff")), "tie_m2": bool(m2.get("tie_at_cutoff"))}


def g4_compare(new, m2):
    """G4: stage 2 over M2's s1_ids reproduces M2's (b) in order. new and m2 are [(id, score)] in rank order, scores
    as the server returned them (compared exactly). Allowed (design r2 G4, review R2-6, S1 review F1):
    - order free inside a block of exactly equal scores;
    - in the block that holds rank 20, one member different from M2's; positional score equality makes its score
      equal M2's rank-20 score.
    Nothing else."""
    out = {"n_new": len(new), "n_m2": len(m2), "identical": [i for i, _ in new] == [i for i, _ in m2]}
    if len(new) != len(m2):
        return dict(out, ok=False, reason="length")
    bad = [i for i, (a, b) in enumerate(zip(new, m2)) if a[1] != b[1]]
    if bad:
        return dict(out, ok=False, reason="score at rank %d" % (bad[0] + 1))
    if out["identical"]:
        return dict(out, ok=True, allowance=None)
    blocks, start = [], 0
    for i in range(1, len(m2) + 1):
        if i == len(m2) or m2[i][1] != m2[start][1]:
            blocks.append((start, i))
            start = i
    last = len(m2) - 1
    used = []
    for s, e in blocks:
        a = {x[0] for x in new[s:e]}
        b = {x[0] for x in m2[s:e]}
        if a == b:
            if [x[0] for x in new[s:e]] != [x[0] for x in m2[s:e]]:
                used.append({"block": [s + 1, e], "kind": "order"})
            continue
        if s <= last < e and len(a - b) == 1:
            used.append({"block": [s + 1, e], "kind": "rank20_member", "new_only": sorted(a - b),
                         "m2_only": sorted(b - a)})
            continue
        return dict(out, ok=False, reason="members differ in block ranks %d-%d" % (s + 1, e))
    return dict(out, ok=True, allowance=used)


def e24_rows(n_tokens):
    """E24 (design r2 Interventions): a non-page point is re-pooled to min(32, ceil(n/24)) rows."""
    return min(32, max(1, math.ceil(n_tokens / 24)))


def top_ranked(row, ids, n):
    """The top n of one question's client scores in M2's tie order (score desc, then id). row: float64 (N,);
    ids: the point ids, index-aligned. Returns [(id, score)]."""
    m = row.shape[0]
    if m > n:
        thr = np.partition(row, m - n)[m - n]  # the n-th largest score
        idx = np.nonzero(row >= thr)[0]
    else:
        idx = np.arange(m)
    return ranked([(ids[i], float(row[i])) for i in idx])[:n]


def rank_of(row, id_arr, j):
    """1-based rank of point j in M2's tie order (score desc, then id) over the whole row."""
    s = row[j]
    rank = int((row > s).sum()) + 1
    eq = row == s
    if eq.sum() > 1:
        rank += int((eq & (id_arr < id_arr[j])).sum())
    return rank


def band_ids(top, k=K, band=BAND):
    """Ids of a client top list whose score lies within `band` of its rank-k score (recorded, design G3)."""
    if len(top) < k:
        return []
    sk = top[k - 1][1]
    return [i for i, s in top if abs(s - sk) <= band]


def page_key(doc_id, page):
    return "%s\t%d" % (doc_id, page)


def p_set(page_hits, index):
    """P's stage-2 set: every indexed point of the pages that stage 1 kept, pages in hit order. page_hits are
    point_record dicts; index maps page_key -> [Qdrant ids]. Returns (pages, Qdrant ids, pages missing from the
    index)."""
    pages, seen = [], set()
    for h in page_hits:
        key = page_key(h["doc_id"], h["page"])
        if key not in seen:
            seen.add(key)
            pages.append(key)
    ids, missing = [], []
    for key in pages:
        if key not in index:
            missing.append(key)
            continue
        ids.extend(index[key])
    return pages, ids, missing


def survival(c_points, kept):
    """Stage-1 survival of (c)'s top-20 points, total and by (c) scope. kept(c_point) -> bool."""
    out = {"all": [0, 0]}
    for p in c_points:
        hit = bool(kept(p))
        for scope in ("all", p["scope"]):
            cell = out.setdefault(scope, [0, 0])
            cell[0] += hit
            cell[1] += 1
    return out


def fidelity(points, c_points):
    """Fidelity@20 against (c) by the M2 projection (harness summarize: _vision_pages of both lists)."""
    c_pages = set(H._vision_pages({"points": c_points}))
    if not c_pages:
        return None
    return len(set(H._vision_pages({"points": points})) & c_pages) / len(c_pages)


def region_share(scopes):
    return None if not scopes else sum(s == "region" for s in scopes) / len(scopes)


def server_band_fetch(fetch, k=K, band=BAND, start=256, cap=65536):
    """G3 band fetch: fetch(limit) -> (hits [(id, score)] after the re-check, raw count). The limit doubles while the
    raw page is full and its last score still lies within `band` of the rank-k score."""
    limit = start
    while True:
        hits, raw = fetch(limit)
        hits = ranked(hits)
        if raw < limit:
            return {"hits": hits, "limit": limit, "complete": True, "short": len(hits) < k}
        if len(hits) >= k and hits[-1][1] < hits[k - 1][1] - band:
            return {"hits": hits, "limit": limit, "complete": True, "short": False}
        if limit >= cap:
            return {"hits": hits, "limit": limit, "complete": False, "short": False}
        limit *= 2


def g3_compare(client_ranked, server_hits, k=K, band=BAND):
    """G3: the client's top k equals the server's top k as a set, except ids whose server score lies within `band`
    of the server's rank-k score. A client id absent from the server's band-complete list fails."""
    server = ranked(server_hits)
    if len(server) < k or len(client_ranked) < k:
        return {"ok": False, "reason": "fewer than k", "n_server": len(server), "n_client": len(client_ranked)}
    sk = server[k - 1][1]
    sscore = dict(server)
    c_top = {i for i, _ in client_ranked[:k]}
    s_top = {i for i, _ in server[:k]}
    diff = sorted(c_top ^ s_top)
    outside = [i for i in diff if i not in sscore or abs(sscore[i] - sk) > band]
    cscore = dict(client_ranked)
    common = [i for i in c_top if i in sscore]
    score_diff = max((abs(cscore[i] - sscore[i]) for i in common), default=0.0)
    in_band = sorted(i for i, s in server if abs(s - sk) <= band)
    return {"ok": not outside, "s_k": sk, "set_diff": diff, "outside_band": outside, "band_ids": in_band,
            "max_score_diff_common": score_diff}


# ------------------------------------------------------------------ container-side helpers
def rss_kb():
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    return -1


def peak_kb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def marker(dataset, phase, **kw):
    with (RES / ("s1cmp_%s_status.jsonl" % dataset)).open("a", encoding="utf-8") as f:
        f.write(json.dumps(dict(phase=phase, at=now(), **kw)) + "\n")


def merge_preflight(section, value):
    data = json.loads(PREFLIGHT.read_text()) if PREFLIGHT.exists() else {}
    data[section] = value
    tmp = PREFLIGHT.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=1, default=str, ensure_ascii=False) + "\n")
    os.replace(tmp, PREFLIGHT)


class Pooling:
    """The vendored pooling functions, unchanged, bound without the model constructor."""

    def __init__(self):
        from rag.llm import vision_retrieval_model as vrm
        from rag.utils import vision_rag
        from rag.utils.qdrant_conn import QdrantConnection

        class _Bound(vrm.Base):
            pass

        _Bound.__abstractmethods__ = frozenset()
        self.obj = object.__new__(_Bound)
        self.rows = self.obj.pool_multivector_rows
        self.gaussian = self.obj._toolkit_gaussian_pool
        self.toolkit_available = vision_rag.is_toolkit_available
        self.to_qdrant_id = QdrantConnection._to_qdrant_point_id

    def g32(self, dense):
        """G32 on the stored rows. The wrapper re-pools them first: identity on ≤32 normalised rows (asserted), and
        _normalize_multivector strips zero rows (row count asserted)."""
        again = self.rows(dense, max_rows=32)
        if max_abs_diff(again, dense) > G2_TOL:
            raise RuntimeError("G5: pool_multivector_rows is not identity on the stored rows")
        out = self.gaussian(dense, max_rows=32)
        if out.shape != dense.shape:
            raise RuntimeError("G5: gaussian changed the row count %r -> %r" % (dense.shape, out.shape))
        return out


def setup():
    """Capture is attached before the vendored import: is_toolkit_available caches and warns once."""
    import logging
    capture = H.Capture()
    logging.getLogger().addHandler(capture)
    logging.getLogger("visual_rag").addHandler(capture)  # visual_rag sets propagate=False (S1 review F5)
    H.load_vendored()
    pool = Pooling()
    pool.toolkit_available()  # the first call checks and logs; later calls return the cached answer
    SETUP_LOGS.extend(H.take_logs())
    client = H.qdrant_client()
    return pool, client


SETUP_LOGS: list[dict] = []


def toolkit_warnings():
    return [w for w in SETUP_LOGS if "toolkit" in w["msg"].lower()]


def vec(record, name):
    v = (record.vector or {}).get(name) if isinstance(record.vector, dict) else None
    return None if v is None else np.asarray(v, dtype=np.float32)


def collection(kb, rows):
    return H.collection_names(kb, rows)[0]


def counts(client, kb, rows):
    """points_count, exact and filtered counts, and (amendment A1) unfiltered counts by vision_scope_kwd: page,
    region, group and empty; scope_sum_ok says whether those four sum to points_count."""
    from qdrant_client import models
    name = collection(kb, rows)
    out = {"points_count": client.get_collection(name).points_count,
           "exact_total": client.count(name, exact=True).count,
           "filtered": client.count(name, count_filter=H.vision_filter(kb), exact=True).count}
    by_scope = {}
    for scope in ("page", "region", "group"):
        flt = models.Filter(must=[models.FieldCondition(key="vision_scope_kwd", match=models.MatchValue(value=scope))])
        by_scope[scope] = client.count(name, count_filter=flt, exact=True).count
    flt = models.Filter(must=[models.IsEmptyCondition(is_empty=models.PayloadField(key="vision_scope_kwd"))])
    by_scope["empty"] = client.count(name, count_filter=flt, exact=True).count
    out["by_scope"] = by_scope
    out["scope_sum_ok"] = sum(by_scope.values()) == out["points_count"]
    return out


def m2_rows():
    return {r["qid"]: r for r in (json.loads(l) for l in (RES / "runs.jsonl").read_text().splitlines() if l.strip())}


# ------------------------------------------------------------------ gates
def gates(args):
    pool, client = setup()
    rows = H.kb_rows()
    m2 = m2_rows()
    qs = {q["qid"]: q for q in H.questions()}
    out = {"started": now(), "gates": {}, "records": {}}
    if set(m2) != set(qs) or any(r["errors"] for r in m2.values()):
        raise SystemExit("runs.jsonl does not cover the frozen questions without errors")
    g, rec = out["gates"], out["records"]

    def gate(name, ok, detail=None):
        g[name] = {"ok": bool(ok), "detail": detail}
        print("%-32s %s %s" % (name, "OK  " if ok else "FAIL", "" if detail is None else
                                json.dumps(detail, default=str)[:300]), flush=True)

    rec["setup_warnings"] = list(SETUP_LOGS)
    gate("g5_toolkit_available", pool.toolkit_available() and not toolkit_warnings(),
         {"toolkit_warnings": toolkit_warnings()})
    gate("legacy_collection_absent",
         not any(n == H.collection_names(kb, rows)[1] for kb in H.DATASETS.values()
                 for n in [c.name for c in client.get_collections().collections]))

    c0 = {name: counts(client, kb, rows) for name, kb in H.DATASETS.items()}
    rec["counts"] = c0
    gate("g1_points_count", all(c0[n]["points_count"] == EXPECTED_POINTS[n] for n in c0),
         {n: [c0[n]["points_count"], EXPECTED_POINTS[n]] for n in c0})

    # G1: (c) re-run with M2's tie rule.
    g1 = {}
    for qid, r in m2.items():
        kb = H.DATASETS[r["dataset"]]
        try:
            g1[qid] = g1_compare(H.variant(client, kb, rows, H.load_emb(qid), "c"), r["c"])
        except Exception as error:
            g1[qid] = {"ok": False, "error": repr(error)[:300]}
    gate("g1_c_reproduced", all(v["ok"] for v in g1.values()),
         {"failed": {k: v for k, v in g1.items() if not v["ok"]},
          "ties": sorted(k for k, v in g1.items() if v.get("tie_m2"))})

    # G4: stage 2 over M2's s1_ids, mapped to Qdrant ids.
    from qdrant_client import models
    g4, ties19 = {}, []
    for qid, r in m2.items():
        kb = H.DATASETS[r["dataset"]]
        b = [(p["id"], p["score"]) for p in r["b"]["points"]]
        if len(b) >= 20 and b[18][1] == b[19][1]:
            ties19.append(qid)
        try:
            flt = H.vision_filter(kb)
            flt.must.append(models.HasIdCondition(has_id=[pool.to_qdrant_id(i) for i in r["s1_ids"]]))
            covered = client.count(collection(kb, rows), count_filter=flt, exact=True).count
            if covered != len(r["s1_ids"]):
                raise RuntimeError("HasId covers %d of %d s1_ids" % (covered, len(r["s1_ids"])))
            q = H.load_emb(qid).tolist()
            res = client.query_points(collection_name=collection(kb, rows), query=q, using="vision_late",
                                      query_filter=flt, limit=H.TOPK, with_payload=True, with_vectors=False)
            hits = [H.point_record(p) for p in res.points if H.recheck(p.payload or {}, kb)]
            hits.sort(key=lambda h: -h["score"])
            g4[qid] = g4_compare([(h["id"], h["score"]) for h in hits[:H.TOPK]], b)
        except Exception as error:
            g4[qid] = {"ok": False, "error": repr(error)[:300]}
    gate("g4_stage2_reproduced", all(v["ok"] for v in g4.values()),
         {"failed": {k: v for k, v in g4.items() if not v["ok"]},
          "allowance_used": {k: v["allowance"] for k, v in g4.items() if v.get("allowance")},
          "m2_ties_at_19_20": sorted(ties19)})

    merge_preflight("gates", dict(out, ok=False, partial="after G4"))
    try:
        d1(pool, client, rows, m2, gate, rec)
    except Exception as error:
        gate("d1_completed", False, {"error": repr(error)[:500]})
    return finish_gates(out, gate, rec, g)


def d1(pool, client, rows, m2, gate, rec):
    """D1: every (c) top-20 point, vectors retrieved by id."""
    d1_rows, retrieve_bad, g2_bad, g5_warn, single_row, scope_mismatch = [], [], [], [], 0, []
    late_score_diff = {}
    for name, kb in H.DATASETS.items():
        refs = {}
        for qid, r in m2.items():
            if r["dataset"] == name:
                for p in r["c"]["points"]:
                    refs.setdefault(p["id"], []).append((qid, p["score"], p["scope"]))
        ids = sorted(refs)
        embs = {qid: H.load_emb(qid) for qid in {x[0] for v in refs.values() for x in v}}
        late_score_diff[name] = 0.0
        for i in range(0, len(ids), 10):
            chunk = ids[i:i + 10]
            qids = [pool.to_qdrant_id(x) for x in chunk]
            got = client.retrieve(collection(kb, rows), ids=qids, with_payload=["id", "vision_scope_kwd"],
                                  with_vectors=["vision_late", "vision_dense"])
            by_pid = {str((p.payload or {}).get("id")): p for p in got}
            if len(got) != len(chunk) or set(by_pid) != set(chunk):
                retrieve_bad.append({"dataset": name, "asked": chunk, "got": sorted(by_pid)})
                continue
            for pid in chunk:
                p = by_pid[pid]
                late, dense = vec(p, "vision_late"), vec(p, "vision_dense")
                if late is None or dense is None:
                    retrieve_bad.append({"dataset": name, "id": pid, "missing_vector": True})
                    continue
                d = max_abs_diff(pool.rows(late, max_rows=32), dense)
                if d > G2_TOL:
                    g2_bad.append({"dataset": name, "id": pid, "diff": d})
                H.take_logs()
                pool.g32(dense)
                w = H.take_logs()
                if w:
                    g5_warn.append({"id": pid, "warnings": w})
                single_row += dense.shape[0] == 1
                n = int(late.shape[0])
                scope = (p.payload or {}).get("vision_scope_kwd") or "page"
                for qid, m2_score, m2_scope in refs[pid]:
                    if m2_scope != scope:
                        scope_mismatch.append({"id": pid, "m2": m2_scope, "retrieved": scope})
                    s_late = maxsim(embs[qid], late)
                    s_dense = maxsim(embs[qid], dense)
                    late_score_diff[name] = max(late_score_diff[name], abs(s_late - m2_score))
                    d1_rows.append({"dataset": name, "qid": qid, "id": pid, "scope": scope, "n_tokens": n,
                                    "dense_rows": int(dense.shape[0]), "t": n / 32.0, "bin": d1_bin(n),
                                    "late": s_late, "dense": s_dense, "gap": s_late - s_dense, "m2_c_score": m2_score})
                del late, dense
    gate("d1_retrieve_complete", not retrieve_bad, retrieve_bad[:10])
    gate("g2_on_d1_points", not g2_bad, g2_bad[:10])
    gate("g5_no_warning_d1", not g5_warn, g5_warn[:5])
    zero = [r for r in d1_rows if r["bin"] == D1_BINS[0] and abs(r["gap"]) > D1_ZERO_TOL]
    gate("g3_d1_unpooled_zero_gap", not zero, zero[:10])
    rec["d1_late_score_vs_m2_max_diff"] = late_score_diff
    rec["g5_single_row_points_d1"] = single_row
    rec["d1_scope_mismatch_vs_m2"] = scope_mismatch[:20]
    rec["d1"] = d1_summary(d1_rows)
    with D1_OUT.open("w", encoding="utf-8") as f:
        for r in d1_rows:
            f.write(json.dumps(r) + "\n")


def finish_gates(out, gate, rec, g):
    rec["refused_requests"] = list(H.REFUSED)
    gate("readonly_no_refusals", not H.REFUSED)
    rec["warnings"] = H.take_logs()
    out["ok"] = all(v["ok"] for v in g.values())
    out["ended"] = now()
    merge_preflight("gates", out)
    print("GATES", "PASS" if out["ok"] else "FAIL")
    return 0 if out["ok"] else 1


def d1_summary(d1_rows):
    """Gap by dataset, scope and bin; a bin with fewer than D1_MIN_BIN points is reported, not read."""
    out = {}
    for r in d1_rows:
        for scope in (r["scope"], "all"):
            cell = out.setdefault(r["dataset"], {}).setdefault(scope, {}).setdefault(r["bin"], [])
            cell.append(r["gap"])
    for ds in out.values():
        for scope, bins in ds.items():
            for b in D1_BINS:
                gaps = bins.get(b, [])
                bins[b] = {"n": len(gaps), "readable": len(gaps) >= D1_MIN_BIN} if not gaps else {
                    "n": len(gaps), "readable": len(gaps) >= D1_MIN_BIN, "mean": statistics.fmean(gaps),
                    "median": statistics.median(gaps), "max": max(gaps), "min": min(gaps)}
    return out


# ------------------------------------------------------------------ scan
def scan(args):
    """S1 `scan` (music full scan, TCM pilot) and S2 `scan2` (full scan with every candidate scored and the
    checkpoint written). S2 uses its own phase name and never writes s1cmp_preflight.json (S1 evidence stays)."""
    name = args.dataset
    kb = H.DATASETS[name]
    s2 = args.cmd == "scan2"
    full = s2 or args.limit is None
    phase = "s2scan" if s2 else ("scan" if full else "pilot")
    marker(name, phase, event="start", batch=args.batch, limit=None if s2 else args.limit)
    if s2:  # a scan that does not finish must not leave an older checkpoint or failure record (S2 review F2)
        for stale in (checkpoint_path(name), RES / ("s1cmp_%s_scan_failed.json" % name)):
            if stale.exists():
                stale.unlink()
    try:
        return _scan(args, name, kb, full, phase, s2)
    except Exception as error:
        marker(name, phase, event="end", outcome="error", cause=repr(error)[:500])
        raise


CANDIDATES = ("R32", "E24", "G32")
HEAP_N = 2048  # design S2: a top 2048 per question and candidate
D_RUNGS = (128, 256, 512, 1024, 2048)
S2_REQUIRED_GATES = ("g1_points_count_unchanged", "g2_pooling", "g5_no_warning", "scan_complete", "g3_client_scorer",
                     "readonly_no_refusals", "dropped_recheck_zero", "e24_identity_at_32_rows", "scope_counts_sum",
                     "c_points_all_scanned")


def checkpoint_path(dataset):
    return RES / ("s1cmp_%s_scan.json" % dataset)


def write_json_atomic(path, value):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, default=str, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def _scan(args, name, kb, full, phase, s2=False):
    pool, client = setup()
    rows = H.kb_rows()
    coll = collection(kb, rows)
    qids = sorted(q["qid"] for q in H.questions() if q["dataset_id"] == kb)
    embs = [H.load_emb(q).astype(np.float64) for q in qids]
    qstack = np.concatenate(embs)
    starts = np.cumsum([0] + [e.shape[0] for e in embs[:-1]])
    base_rss = rss_kb()
    out = {"started": now(), "dataset": name, "batch": args.batch, "limit": args.limit, "base_rss_kb": base_rss,
           "questions": len(qids), "gates": {}}
    before = counts(client, kb, rows)
    out["counts_before"] = before
    flt = H.vision_filter(kb)

    pids, qdr, scopes, ntok, drows = [], [], [], [], []
    docs, pages, e24n = [], [], []  # S2 only
    scores = []  # per batch (n_questions, B)
    e24_scores, g32_scores, e24_bad = [], [], []  # S2 only
    g2_max, g2_bad, g5_warn, dropped, single_row, missing = 0.0, [], [], 0, 0, []
    batches = []
    offset, streamed = None, 0
    t_start = time.monotonic()
    while True:
        t0 = time.monotonic()
        recs, offset = client.scroll(coll, scroll_filter=flt, limit=args.batch, offset=offset,
                                     with_payload=SCROLL_PAYLOAD, with_vectors=["vision_dense", "vision_late"])
        t_fetch = time.monotonic() - t0
        dense_batch, e24_batch, g32_batch = [], [], []
        for p in recs:
            streamed += 1
            payload = p.payload or {}
            late, dense = vec(p, "vision_late"), vec(p, "vision_dense")
            p.vector = None
            pid = str(payload["id"]) if payload.get("id") is not None else str(p.id)
            if late is None or dense is None or dense.shape[0] == 0:
                missing.append(pid)
                continue
            d = max_abs_diff(pool.rows(late, max_rows=32), dense)
            g2_max = max(g2_max, d)
            if d > G2_TOL:
                g2_bad.append({"id": pid, "diff": d})
            H.take_logs()
            g32 = pool.g32(dense)
            w = H.take_logs()
            if w:
                g5_warn.append({"id": pid, "warnings": w})
            single_row += dense.shape[0] == 1
            if not H.recheck(payload, kb):  # G2/G5 ran on it; it is not scored (gated to 0 in S2)
                dropped += 1
                continue
            scope = payload.get("vision_scope_kwd") or "page"  # point_record's default
            n = int(late.shape[0])
            pids.append(pid)
            qdr.append(str(p.id))
            scopes.append(scope)
            ntok.append(n)
            drows.append(int(dense.shape[0]))
            dense_batch.append(dense)
            if s2:
                docs.append(payload.get("doc_id", ""))
                pages.append(H.page_num(payload.get("page_num_int")))
                if scope == "page":  # E24: pages keep their stored rows
                    e24 = dense
                else:
                    r = e24_rows(n)
                    e24 = pool.rows(late, max_rows=r)
                    if r == 32 and max_abs_diff(e24, dense) > G2_TOL:
                        e24_bad.append(pid)
                e24n.append(int(e24.shape[0]))
                e24_batch.append(e24)
                g32_batch.append(g32)
            del late
        if dense_batch:
            padded, mask = pad_rows(dense_batch)
            scores.append(maxsim_batch(qstack, starts, padded, mask))
            del padded, mask, dense_batch
            for src, dst in ((e24_batch, e24_scores), (g32_batch, g32_scores)):
                if src:
                    padded, mask = pad_rows(src)
                    dst.append(maxsim_batch(qstack, starts, padded, mask))
                    del padded, mask
            del e24_batch, g32_batch
        del recs
        batches.append({"n": streamed, "fetch_s": round(t_fetch, 3), "total_s": round(time.monotonic() - t0, 3),
                        "rss_kb": rss_kb(), "peak_kb": peak_kb()})
        if offset is None or (not full and streamed >= args.limit):
            break
    elapsed = time.monotonic() - t_start
    after = counts(client, kb, rows)
    out["counts_after"] = after
    out["streamed"] = streamed
    out["kept"] = len(pids)
    out["dropped_recheck"] = dropped
    out["seconds"] = round(elapsed, 1)
    out["seconds_per_point"] = elapsed / max(streamed, 1)
    out["peak_kb"] = peak_kb()
    out["batches"] = batches
    out["g5_single_row_points"] = single_row

    def gate(gname, ok, detail=None):
        out["gates"][gname] = {"ok": bool(ok), "detail": detail}
        print("%-32s %s %s" % (gname, "OK  " if ok else "FAIL", "" if detail is None else
                                json.dumps(detail, default=str)[:300]), flush=True)

    gate("g1_points_count_unchanged", before["points_count"] == after["points_count"] == EXPECTED_POINTS[name],
         {"before": before, "after": after, "expected": EXPECTED_POINTS[name]})
    gate("g2_pooling", not g2_bad and not missing, {"max_abs_diff": g2_max, "bad": g2_bad[:10], "missing": missing[:10]})
    gate("g5_no_warning", pool.toolkit_available() and not toolkit_warnings() and not g5_warn,
         {"per_point": g5_warn[:5], "toolkit_warnings": toolkit_warnings()})
    out["setup_warnings"] = list(SETUP_LOGS)
    out["tokens"] = token_summary(scopes, ntok)

    if full:
        gate("scan_complete", streamed == before["filtered"], {"streamed": streamed, "filtered": before["filtered"]})
        allsc = np.concatenate(scores, axis=1)
        g3 = {}
        for i, qid in enumerate(qids):
            client_r = ranked(list(zip(pids, allsc[i].tolist())))[:2 * K]
            vecq = H.load_emb(qid)

            def fetch(limit):
                hits, drop = H._query(client, kb, rows, vecq, "s1", limit)
                return [(h["id"], h["score"]) for h in hits], len(hits) + drop

            band = server_band_fetch(fetch)
            res = g3_compare(client_r, band["hits"])
            res.update(limit=band["limit"], complete=band["complete"])
            res["ok"] = res["ok"] and band["complete"]
            g3[qid] = res
        gate("g3_client_scorer", all(v["ok"] for v in g3.values()),
             {"failed": {k: v for k, v in g3.items() if not v["ok"]},
              "max_score_diff_common": max(v.get("max_score_diff_common", 0.0) for v in g3.values()),
              "max_limit": max(v["limit"] for v in g3.values())})
        out["g3"] = g3
        if s2:
            del scores
            ckpt = s2_checkpoint(name, qids, pids, qdr, scopes, ntok, drows, docs, pages, e24n,
                                 {"R32": allsc, "E24": np.concatenate(e24_scores, axis=1),
                                  "G32": np.concatenate(g32_scores, axis=1)}, gate)
            del e24_scores, g32_scores
            gate("dropped_recheck_zero", dropped == 0, {"dropped_recheck": dropped})
            gate("e24_identity_at_32_rows", not e24_bad, {"bad": e24_bad[:10], "n_bad": len(e24_bad)})
            gate("scope_counts_sum", before["scope_sum_ok"] and after["scope_sum_ok"],
                 {"before": before["by_scope"], "after": after["by_scope"]})
    else:
        filtered = before["filtered"]
        proj = out["seconds_per_point"] * filtered
        out["projection"] = {"filtered": filtered, "projected_s": round(proj), "budget_s": TCM_SCAN_BUDGET_S,
                             "late_scan_available": proj <= TCM_SCAN_BUDGET_S}
    grow = out["peak_kb"] - base_rss
    out["batch_recommendation"] = {
        "target_kb": RSS_TARGET_KB, "growth_kb": grow,
        "linear": int(args.batch * (RSS_TARGET_KB - base_rss) / max(grow, 1))}
    lin = out["batch_recommendation"]["linear"]
    out["batch_recommendation"].update(batch=max(1, min(1000, lin // 10 * 10 if lin >= 10 else lin)),
                                       below_10=lin < 10)
    out["refused_requests"] = list(H.REFUSED)
    gate("readonly_no_refusals", not H.REFUSED)
    out["warnings"] = H.take_logs()
    out["ok"] = all(v["ok"] for v in out["gates"].values())
    out["ended"] = now()
    section = "%s_%s" % (phase, name)
    if s2:
        out["peak_kb"] = peak_kb()
        out["ok"] = out["ok"] and all(g in out["gates"] for g in S2_REQUIRED_GATES)
        if out["ok"]:  # the checkpoint exists only when every scan gate passed (the server phase re-checks)
            ckpt["scan"] = out
            write_json_atomic(checkpoint_path(name), ckpt)
        else:
            write_json_atomic(RES / ("s1cmp_%s_scan_failed.json" % name), out)
    else:
        merge_preflight(section, out)
    marker(name, phase, event="end", outcome="pass" if out["ok"] else "gate_fail",
           cause=None if out["ok"] else sorted(k for k, v in out["gates"].items() if not v["ok"]))
    print(section.upper(), "PASS" if out["ok"] else "FAIL", "seconds", out["seconds"], "peak_kb", out["peak_kb"])
    return 0 if out["ok"] else 1


def s2_checkpoint(name, qids, pids, qdr, scopes, ntok, drows, docs, pages, e24n, cand, gate):
    """The S2 checkpoint (design S2): per question and candidate a client top HEAP_N in M2's tie order and the ids
    inside the 1e-4 band at rank 128; per (c) top-20 point its exact rank and score under every candidate (survival
    at any k, including P's set size, which can pass HEAP_N on TCM); metadata of every point named; and the
    (doc_id, page) -> Qdrant ids index over every scanned point, which P enumerates."""
    m2 = m2_rows()
    id_arr = np.array(pids)
    pos = {pid: j for j, pid in enumerate(pids)}
    heaps = {c: {} for c in cand}
    bands = {c: {} for c in cand}
    c_ranks, need, absent = {}, set(), []
    for i, qid in enumerate(qids):
        for c, arr in cand.items():
            top = top_ranked(arr[i], pids, HEAP_N)
            heaps[c][qid] = [[pid, s] for pid, s in top]
            bands[c][qid] = band_ids(top)
            need.update(pid for pid, _ in top)
        entries = []
        for p in m2[qid]["c"]["points"]:
            j = pos.get(p["id"])
            entry = {"id": p["id"], "scope": p["scope"]}
            if j is None:
                entry["absent"] = True
                absent.append([qid, p["id"]])
            else:
                need.add(p["id"])
                for c, arr in cand.items():
                    entry[c] = {"rank": rank_of(arr[i], id_arr, j), "score": float(arr[i][j])}
            entries.append(entry)
        c_ranks[qid] = entries
    gate("c_points_all_scanned", not absent, {"absent": absent[:10], "n_absent": len(absent)})
    meta = {}
    for pid in need:
        j = pos[pid]
        meta[pid] = {"qdrant_id": qdr[j], "scope": scopes[j], "doc_id": docs[j], "page": pages[j],
                     "n_tokens": ntok[j], "dense_rows": drows[j], "e24_rows": e24n[j]}
    index = {}
    for j in range(len(pids)):
        index.setdefault(page_key(docs[j], pages[j]), []).append(qdr[j])
    kept_by_scope = {}
    for s in scopes:
        kept_by_scope[s] = kept_by_scope.get(s, 0) + 1
    return {"dataset": name, "qids": qids, "n_scanned": len(pids), "kept_by_scope": kept_by_scope,
            "heap_n": HEAP_N, "heaps": heaps, "bands_at_128": bands, "c_ranks": c_ranks, "meta": meta,
            "page_index": index}


def token_summary(scopes, ntok):
    out = {}
    for scope in sorted(set(scopes)) + ["all"]:
        ns = [n for s, n in zip(scopes, ntok) if scope == "all" or s == scope]
        if not ns:
            continue
        bins = {}
        for n in ns:
            b = d1_bin(n)
            bins[b] = bins.get(b, 0) + 1
        qs = np.percentile(ns, [10, 50, 90])
        out[scope] = {"n": len(ns), "p10": float(qs[0]), "median": float(qs[1]), "p90": float(qs[2]),
                      "max": max(ns), "unpooled": sum(n <= 32 for n in ns), "bins": bins}
    return out


# ------------------------------------------------------------------ S2 server phase
def _hits(points, kb):
    """Re-check after the limit, then score order (variant b's handling): (top TOPK records, dropped)."""
    hits, dropped = [], 0
    for p in points:
        if H.recheck(p.payload or {}, kb):
            hits.append(H.point_record(p))
        else:
            dropped += 1
    hits.sort(key=lambda h: -h["score"])
    return hits, dropped


def stage2(client, coll, kb, q, qdrant_ids):
    """The live stage 2 restricted to a stage-1 set: vision_late MaxSim with HasId plus the live condition, limit 20,
    re-check after the cutoff (G4's shape). HasId coverage is counted first."""
    from qdrant_client import models
    flt = H.vision_filter(kb)
    flt.must.append(models.HasIdCondition(has_id=list(qdrant_ids)))
    covered = client.count(coll, count_filter=flt, exact=True).count
    if covered != len(set(qdrant_ids)):
        raise RuntimeError("HasId covers %d of %d ids" % (covered, len(set(qdrant_ids))))
    res = client.query_points(collection_name=coll, query=q, using="vision_late", query_filter=flt, limit=H.TOPK,
                              with_payload=True, with_vectors=False)
    hits, dropped = _hits(res.points, kb)
    return hits[:H.TOPK], dropped


def d_query(client, coll, kb, q, k):
    """D at rung k: the live (b) shape (harness _query "b") with the prefetch limit at k."""
    from qdrant_client import models
    res = client.query_points(collection_name=coll, query=q, using="vision_late", limit=H.TOPK, with_payload=True,
                              with_vectors=False,
                              prefetch=[models.Prefetch(query=q, using="vision_dense", filter=H.vision_filter(kb),
                                                        limit=k)])
    hits, dropped = _hits(res.points, kb)
    return hits[:H.TOPK], dropped


def p_stage1(client, coll, kb, q):
    """P's stage 1: R32 over page points only (the condition plus must_not vision_scope_kwd = region, so a point
    without a scope counts as a page), limit 128, re-check after the limit."""
    from qdrant_client import models
    flt = H.vision_filter(kb)
    flt.must_not.append(models.FieldCondition(key="vision_scope_kwd", match=models.MatchValue(value="region")))
    res = client.query_points(collection_name=coll, query=q, using="vision_dense", query_filter=flt, limit=K,
                              with_payload=True, with_vectors=False)
    hits, dropped = _hits(res.points, kb)
    if any(h["scope"] == "region" for h in hits):
        raise RuntimeError("P stage 1 returned a region point")
    return hits, dropped


def server(args):
    name = args.dataset
    marker(name, "server", event="start")
    try:
        return _server(name, H.DATASETS[name])
    except Exception as error:
        marker(name, "server", event="end", outcome="error", cause=repr(error)[:500])
        raise


def _server(name, kb):
    path = checkpoint_path(name)
    if not path.exists():
        raise SystemExit("no checkpoint %s: run scan2 first" % path.name)
    ck = json.loads(path.read_text())
    sg = ck["scan"]["gates"]
    if not ck["scan"].get("ok") or not all(sg.get(g, {}).get("ok") for g in S2_REQUIRED_GATES):
        raise SystemExit("checkpoint %s has a failed or missing scan gate" % path.name)
    pre = json.loads(PREFLIGHT.read_text()).get("gates", {}) if PREFLIGHT.exists() else {}
    if not pre.get("ok"):  # S2 review F5: S1's G1, G4, G5 and D1 gates must have passed
        raise SystemExit("s1cmp_preflight.json gates did not pass")
    for stale in (RES / ("s1cmp_%s.jsonl" % name), RES / ("s1cmp_%s_server.json" % name)):
        if stale.exists():  # S2 review F2: no earlier server output survives this run
            stale.unlink()
    pool, client = setup()
    rows = H.kb_rows()
    coll = collection(kb, rows)
    m2 = m2_rows()
    out = {"started": now(), "dataset": name, "gates": {}, "failed_calls": {}}

    def gate(gname, ok, detail=None):
        out["gates"][gname] = {"ok": bool(ok), "detail": detail}
        print("%-32s %s %s" % (gname, "OK  " if ok else "FAIL", "" if detail is None else
                                json.dumps(detail, default=str)[:300]), flush=True)

    before = counts(client, kb, rows)
    out["counts_before"] = before
    scanned = ck["scan"]["counts_after"]["points_count"]
    gate("points_count_unchanged_since_scan", before["points_count"] == scanned == EXPECTED_POINTS[name],
         {"now": before["points_count"], "scan": scanned, "expected": EXPECTED_POINTS[name]})
    if not out["gates"]["points_count_unchanged_since_scan"]["ok"]:  # design S2: the dataset is void
        write_json_atomic(RES / ("s1cmp_%s_server.json" % name), dict(out, ok=False, ended=now()))
        marker(name, "server", event="end", outcome="void", cause="points_count changed after the scan")
        return 1

    meta, index, heaps = ck["meta"], ck["page_index"], ck["heaps"]
    scope_seen = {}  # scopes of server stage-1 hits that the checkpoint meta does not name

    def s1_scope(pid):
        return meta[pid]["scope"] if pid in meta else scope_seen[pid]

    def d_stage1(client, coll, kb, q, k):
        hits, dropped = H._query(client, kb, rows, np.asarray(q), "s1", k)
        hits.sort(key=lambda h: -h["score"])
        for h in hits:
            scope_seen[h["id"]] = h["scope"]
        return hits[:k], dropped

    d128 = {}
    tmp = RES / ("s1cmp_%s.jsonl.tmp" % name)
    with tmp.open("w", encoding="utf-8") as f:
        for qid in ck["qids"]:
            c_pts = m2[qid]["c"]["points"]
            cr = {e["id"]: e for e in ck["c_ranks"][qid]}
            q = H.load_emb(qid).tolist()
            row = {"qid": qid, "dataset": name, "candidates": {}, "errors": {}}

            def record(cname, pts, dropped, set_size, kept, s1_top20=None, **extra):
                row["candidates"][cname] = dict(
                    set_size=set_size, dropped_recheck=dropped, survival=survival(c_pts, kept),
                    fidelity20=fidelity(pts, c_pts), region_share_cascade20=region_share([p["scope"] for p in pts]),
                    region_share_stage1_20=None if s1_top20 is None else region_share([s1_scope(i)
                                                                                       for i in s1_top20]),
                    points=pts, **extra)

            def call(cname, fn):
                t0 = time.monotonic()
                try:
                    fn()
                    row["candidates"][cname]["seconds"] = round(time.monotonic() - t0, 2)
                except Exception as error:
                    row["errors"][cname] = repr(error)[:300]
                    out["failed_calls"][cname] = out["failed_calls"].get(cname, 0) + 1

            def rank_kept(cname, k):
                return lambda p: not cr[p["id"]].get("absent") and cr[p["id"]][cname]["rank"] <= k

            p_size = []

            def run_p():
                hits, drop1 = p_stage1(client, coll, kb, q)
                pages, ids, missing = p_set(hits, index)
                if missing:
                    raise RuntimeError("P pages missing from the scan index: %s" % missing[:3])
                p_size.append(len(ids))  # D@P runs even if P's stage 2 fails (S2 review F4)
                pts, drop2 = stage2(client, coll, kb, q, ids)
                idset = set(ids)
                record("P", pts, drop2, len(ids),
                       lambda p: not cr[p["id"]].get("absent") and meta[p["id"]]["qdrant_id"] in idset,
                       stage1_hits=len(hits), stage1_dropped=drop1, pages=len(pages),
                       stage1_top20_pages=[[h["doc_id"], h["page"]] for h in hits[:H.TOPK]])

            call("P", run_p)
            for cname in ("E24", "G32"):
                def run_c(cname=cname):
                    top = heaps[cname][qid]
                    ids = [meta[i]["qdrant_id"] for i, _ in top[:K]]
                    pts, drop = stage2(client, coll, kb, q, ids)
                    record(cname, pts, drop, len(ids), rank_kept(cname, K), s1_top20=[i for i, _ in top[:H.TOPK]],
                           band_at_128=ck["bands_at_128"][cname][qid])
                call(cname, run_c)
            rungs = [("D%d" % k, k) for k in D_RUNGS]
            if p_size:
                rungs.append(("D@P", p_size[0]))
            else:
                row["errors"]["D@P"] = "skipped: P's stage 1 failed, set size unknown"
                out["failed_calls"]["D@P"] = out["failed_calls"].get("D@P", 0) + 1
            for dname, k in rungs:
                def run_d(dname=dname, k=k):
                    # Survival is read on the server's own stage-1 set at k (S2 review F1): G3 bounds client vs
                    # server only at 128. The client rank survival is kept beside it.
                    s1hits, s1drop = d_stage1(client, coll, kb, q, k)
                    s1ids = {h["id"] for h in s1hits}
                    pts, drop = d_query(client, coll, kb, q, k)
                    record(dname, pts, drop, k, lambda p: p["id"] in s1ids,
                           s1_top20=[h["id"] for h in s1hits[:H.TOPK]], stage1_n=len(s1hits),
                           stage1_dropped=s1drop,
                           survival_client_rank=survival(c_pts, rank_kept("R32", k)))
                call(dname, run_d)
            if "D128" in row["candidates"]:  # D at 128 is the live (b): it must reproduce M2's (b) (G4's rule)
                d128[qid] = g4_compare([(p["id"], p["score"]) for p in row["candidates"]["D128"]["points"]],
                                       [(p["id"], p["score"]) for p in m2[qid]["b"]["points"]])
                row["d128_vs_m2_b"] = d128[qid]
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            f.flush()
            print(qid, sorted(row["errors"]) or "ok", flush=True)
    os.replace(tmp, RES / ("s1cmp_%s.jsonl" % name))

    after = counts(client, kb, rows)
    out["counts_after"] = after
    gate("points_count_unchanged_after_server", after["points_count"] == before["points_count"],
         {"before": before["points_count"], "after": after["points_count"]})
    # G4 asks for every question (S2 review F3): a failed D128 call fails the gate.
    gate("d128_reproduces_m2_b", all(v["ok"] for v in d128.values()) and len(d128) == len(ck["qids"]),
         {"failed": {k: v for k, v in d128.items() if not v["ok"]}, "n": len(d128), "of": len(ck["qids"])})
    every = sorted(c for c, n in out["failed_calls"].items() if n >= len(ck["qids"]))
    gate("no_candidate_failed_on_every_question", not every, {"failed_everywhere": every})
    out["refused_requests"] = list(H.REFUSED)
    gate("readonly_no_refusals", not H.REFUSED)
    out["warnings"] = H.take_logs()
    out["ok"] = all(v["ok"] for v in out["gates"].values())
    out["ended"] = now()
    write_json_atomic(RES / ("s1cmp_%s_server.json" % name), out)
    marker(name, "server", event="end", outcome="pass" if out["ok"] else "gate_fail",
           cause=None if out["ok"] else sorted(k for k, v in out["gates"].items() if not v["ok"]),
           failed_calls=out["failed_calls"])
    print("SERVER_%s" % name.upper(), "PASS" if out["ok"] else "FAIL", "failed_calls", out["failed_calls"])
    return 0 if out["ok"] else 1


# ------------------------------------------------------------------ selftest (host)
def selftest(args):
    fails = []

    def check(label, cond):
        print("%-48s %s" % (label, "ok" if cond else "FAIL"))
        if not cond:
            fails.append(label)

    # Scorer: the R2-4 example.
    q = np.array([[1.0, 0.0]])
    rows = np.array([[0.6, 0.8], [0.6, -0.8]])
    check("scorer: rows score 0.6", abs(maxsim(q, rows) - 0.6) < 1e-12)
    mean = rows.mean(0)
    check("scorer: normalised mean scores 1", abs(maxsim(q, [mean / np.linalg.norm(mean)]) - 1.0) < 1e-12)
    rng = np.random.default_rng(0)
    qa, qb = rng.normal(size=(3, 8)), rng.normal(size=(5, 8))
    pts = [rng.normal(size=(n, 8)) for n in (1, 4, 32, 7)]
    padded, mask = pad_rows(pts)
    batch = maxsim_batch(np.concatenate([qa, qb]), np.array([0, 3]), padded, mask)
    ref = np.array([[maxsim(qa, p) for p in pts], [maxsim(qb, p) for p in pts]])
    check("scorer: batch equals per-point", np.max(np.abs(batch - ref)) < 1e-12)
    # A negative-score point: padding must not win the max (zero rows would score 0).
    neg = [np.array([[-1.0, 0.0]])]
    pn, mn = pad_rows(neg, width=4)
    check("scorer: padding never scores", abs(maxsim_batch(q, np.array([0]), pn, mn)[0, 0] + 1.0) < 1e-12)

    # Bins.
    check("bins: edges", [d1_bin(n) for n in (32, 33, 128, 129, 384, 385)] ==
          [D1_BINS[0], D1_BINS[1], D1_BINS[1], D1_BINS[2], D1_BINS[2], D1_BINS[3]])

    # G2 comparator.
    dense = rng.normal(size=(32, 8))
    check("g2: equal passes", max_abs_diff(dense, dense.copy()) <= G2_TOL)
    bad = dense.copy()
    bad[5, 3] += 1e-3
    check("g2: one perturbed row fails", max_abs_diff(dense, bad) > G2_TOL)
    check("g2: shape mismatch fails", max_abs_diff(dense, dense[:31]) > G2_TOL)

    # G3 comparator: server ranks 1..200 with a band at rank 128.
    server = [("s%03d" % i, 10.0 - i * 0.01) for i in range(200)]
    server[128] = ("s128", server[127][1] - 5e-5)  # rank 129 inside the band of rank 128
    srv = ranked(server)
    check("g3: fixture band", srv[128][0] == "s128" and srv[129][1] < srv[127][1] - BAND)
    check("g3: identical passes", g3_compare(srv, srv)["ok"])
    sk_id = srv[127][0]
    band_partner = next(i for i, s in srv[128:] if abs(s - srv[127][1]) <= BAND)
    swapped = [x for x in srv[:128] if x[0] != sk_id] + [x for x in srv if x[0] == band_partner]
    check("g3: band swap passes", g3_compare(ranked(swapped), srv)["ok"])
    out_id = srv[150][0]
    swapped2 = srv[:127] + [x for x in srv if x[0] == out_id]
    check("g3: non-band swap fails", not g3_compare(ranked(swapped2), srv)["ok"])
    swapped3 = srv[:127] + [("ghost", srv[127][1])]
    check("g3: id absent from server fails", not g3_compare(ranked(swapped3), srv)["ok"])

    # Band fetch: a fake server whose band extends past 256.
    full = [("p%05d" % i, 1.0 if i < 400 else 0.5 - i * 1e-6) for i in range(5000)]

    def fetch(limit):
        return full[:limit], min(limit, len(full))

    bf = server_band_fetch(fetch)
    check("band fetch: doubles past a wide band", bf["limit"] == 512 and bf["complete"])
    bf2 = server_band_fetch(lambda limit: (full[:limit], min(limit, len(full))), start=256, cap=256)
    check("band fetch: cap reached is incomplete", not bf2["complete"])
    # A full raw page that the re-check thins below k keeps doubling (S1 review F8).
    thin = [("t%05d" % i, 1.0 - i * 1e-3) for i in range(2000)]
    bf3 = server_band_fetch(lambda limit: (thin[:limit // 4], limit))
    check("band fetch: thinned full page keeps doubling", bf3["limit"] >= 1024 and bf3["complete"])

    # G4 comparator.
    m2 = [("b%02d" % i, 1.0 - i * 0.01) for i in range(18)] + [("b18", 0.5), ("b19", 0.5)]
    check("g4: identical passes", g4_compare(list(m2), m2)["ok"])
    sw = m2[:18] + [m2[19], m2[18]]
    check("g4: equal-score swap passes", g4_compare(sw, m2)["ok"])
    r20 = m2[:19] + [("other", 0.5)]
    check("g4: rank-20 equal-score member passes", g4_compare(r20, m2)["ok"])
    r20b = m2[:19] + [("other", 0.49)]
    check("g4: rank-20 lower score fails", not g4_compare(r20b, m2)["ok"])
    sw2 = [m2[1], m2[0]] + m2[2:]
    check("g4: unequal-score swap fails", not g4_compare(sw2, m2)["ok"])
    mid = m2[:5] + [("other", m2[5][1])] + m2[6:]
    check("g4: non-rank-20 member change fails", not g4_compare(mid, m2)["ok"])
    check("g4: short list fails", not g4_compare(m2[:19], m2)["ok"])
    near = m2[:18] + [("b18", 0.5000001), ("b19", 0.5)]
    check("g4: near-tie rank-19 member change fails", not g4_compare([near[0:18][i] for i in range(18)]
                                                                     + [("other", 0.5000001), ("b19", 0.5)], near)["ok"])
    check("g4: both tied members replaced fails",
          not g4_compare(m2[:18] + [("x", 0.5), ("y", 0.5)], m2)["ok"])
    check("g4: tied partner moved to rank 19, new member at 20 passes",
          g4_compare(m2[:18] + [("b19", 0.5), ("z", 0.5)], m2)["ok"])

    # G1 comparator.
    base = {"points": [{"id": "a", "score": 1.0}, {"id": "b", "score": 0.9}], "tie_at_cutoff": True}
    check("g1: identical passes", g1_compare(base, base)["ok"])
    check("g1: tie flag differs fails", not g1_compare(dict(base, tie_at_cutoff=False), base)["ok"])
    check("g1: order differs fails",
          not g1_compare({"points": base["points"][::-1], "tie_at_cutoff": True}, base)["ok"])

    # S2: E24 row count.
    check("e24: rows at 1/24/25/744/745/768/5000 tokens", [e24_rows(n) for n in (1, 24, 25, 744, 745, 768, 5000)] ==
          [1, 1, 2, 31, 32, 32, 32])

    # S2: top_ranked and rank_of against a full sort, with ties across the cutoff and inside it.
    ids = ["p%04d" % i for i in range(300)]
    row = np.round(rng.normal(size=300), 1)  # coarse: many exact ties
    full_order = ranked(list(zip(ids, row.tolist())))
    check("top_ranked: equals the full sort's head", top_ranked(row, ids, 50) == full_order[:50])
    check("top_ranked: n past the row returns all", top_ranked(row, ids, 1000) == full_order)
    id_arr = np.array(ids)
    pos = {i: r + 1 for r, (i, _) in enumerate(full_order)}
    check("rank_of: equals the full sort's rank for every point",
          all(rank_of(row, id_arr, j) == pos[ids[j]] for j in range(300)))
    cut = full_order[49][1]
    check("top_ranked: a tie across the cutoff is cut by id",
          sum(s == cut for _, s in full_order) > sum(s == cut for _, s in full_order[:50]) and
          [i for i, s in top_ranked(row, ids, 50) if s == cut] ==
          sorted(i for i, s in full_order if s == cut)[:sum(s == cut for _, s in full_order[:50])])

    # S2: band ids at k.
    top = [("a", 1.0), ("b", 0.9), ("c", 0.89995), ("d", 0.8)]
    check("band_ids: members within the band of rank k", band_ids(top, k=2) == ["b", "c"])
    check("band_ids: short list has none", band_ids(top, k=5) == [])

    # S2: P's set from page hits.
    idx = {page_key("d1", 3): ["q1", "q2"], page_key("d1", 4): ["q3"], page_key("d2", 3): ["q4", "q5", "q6"]}
    hits = [{"doc_id": "d2", "page": 3}, {"doc_id": "d1", "page": 3}, {"doc_id": "d2", "page": 3}]
    pg, pids_p, miss = p_set(hits, idx)
    check("p_set: pages deduped in hit order, all their points", pg == [page_key("d2", 3), page_key("d1", 3)] and
          pids_p == ["q4", "q5", "q6", "q1", "q2"] and miss == [])
    check("p_set: a page missing from the index is reported",
          p_set([{"doc_id": "d9", "page": 1}], idx)[2] == [page_key("d9", 1)])

    # S2: survival, fidelity, region share.
    cpts = [{"id": "x", "scope": "page", "doc_id": "d", "page": 1, "key": "d::1"},
            {"id": "y", "scope": "region", "doc_id": "d", "page": 1, "key": "d::region::y"},
            {"id": "z", "scope": "region", "doc_id": "d", "page": 2, "key": "d::region::z"}]
    sv = survival(cpts, lambda p: p["id"] in {"x", "z"})
    check("survival: totals and by scope", sv == {"all": [2, 3], "page": [1, 1], "region": [1, 2]})
    check("fidelity: pages of the list against (c)'s pages", fidelity(cpts[:1], cpts) == 0.5 and
          fidelity(cpts, cpts) == 1.0 and fidelity([], cpts) == 0.0 and fidelity(cpts, []) is None)
    check("region_share", region_share(["page", "region", "region", "page"]) == 0.5 and region_share([]) is None)

    print("SELFTEST", "PASS" if not fails else "FAIL %s" % fails)
    return 0 if not fails else 1


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gates")
    s = sub.add_parser("scan")
    s.add_argument("--dataset", required=True, choices=sorted(H.DATASETS))
    s.add_argument("--batch", type=int, required=True)
    s.add_argument("--limit", type=int)
    s2 = sub.add_parser("scan2")
    s2.add_argument("--dataset", required=True, choices=sorted(H.DATASETS))
    s2.add_argument("--batch", type=int, required=True)
    s2.set_defaults(limit=None)
    sv =sub.add_parser("server")
    sv.add_argument("--dataset", required=True, choices=sorted(H.DATASETS))
    sub.add_parser("selftest")
    args = parser.parse_args()
    return {"gates": gates, "scan": scan, "scan2": scan, "server": server, "selftest": selftest}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
