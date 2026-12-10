"""S3 of design_stage1.md r2: offline verdicts from the committed S2 outputs; no service call, no container.

Reads res/s1cmp_<dataset>.jsonl, res/s1cmp_<dataset>_scan.json (checkpoint), res/s1cmp_d1.jsonl, res/runs.jsonl,
res/summary.json, res/supplement.json, res/emb/<qid>.npy (shape only) and inputs/. Writes res/s3_summary.json.
Run: python3 -B s3_analysis.py

Decision rule (design r2, fixed before the run). "X beats Y" on a dataset means all four hold:
  mean survival X > Y; improved > worse in the paired survival counts;
  mean Fidelity@20 X > Y; improved > worse in the paired fidelity counts.
Survival is compared per question on integer survivor counts (the (c) denominators are equal, asserted).
E24/G32 "helps" = beats R32 (D128) on TCM and on music; "hurts" = R32 beats it on both; else inconclusive.
Depth equivalent (helping candidate only, per dataset) = the smallest D rung (256/512/1024/2048) it does not beat.
P is read only against D@P.

D1 reading, fixed before the numbers were read (S1 caveat: the gap is a MaxSim sum over query rows):
  the gap is divided by the question's query rows (res/emb/<qid>.npy rows). Per-bin means of the normalised gap are
  descriptive. The read is per question, as sign counts across questions:
  (i) regions, highest against lowest t bin present in a question, once per question; only bins readable on that
      dataset (>= 5 region points) and never the t <= 1 control (amended after the first read, review F2; the
      first definition, adjacent contrasts over all bins, gave 26-1 / 16-0 / 10-2);
  (ii) pages against regions, within a question;
  (iii) Spearman rank correlation of gap against t over all of a question's (c) points (>= 5 points);
  (iv) music, t > 12: regions against pages at the same bin (separates t from scope), pooled normalised means and
       within-question signs.
  H predicts: (i), (ii) and (iii) mostly positive; (iv) page minus region small next to (ii)'s page minus region.
  H0 predicts: no majority sign in (i)-(iii).
  D1 judges no intervention.
"""
import json
import statistics
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
RES = HERE / "res"
DATASETS = ("TCM", "music", "Psychology")
RUNGS = ("D256", "D512", "D1024", "D2048")
CANDS = ("D128", "E24", "G32", "D256", "D512", "D1024", "D2048", "P", "D@P")
BINS = ("t<=1", "1<t<=4", "4<t<=12", "t>12")

# record_stage2.md "Raw means" (3 places): candidate -> dataset -> (survival, fidelity)
RECORDED = {
    "D128": {"TCM": (0.225, 0.329), "music": (0.248, 0.307), "Psychology": (0.762, 0.808)},
    "E24": {"TCM": (0.467, 0.522), "music": (0.811, 0.811), "Psychology": (0.895, 0.907)},
    "G32": {"TCM": (0.212, 0.310), "music": (0.232, 0.292), "Psychology": (0.740, 0.784)},
    "D256": {"TCM": (0.262, 0.359), "music": (0.348, 0.405), "Psychology": (0.897, 0.928)},
    "D512": {"TCM": (0.302, 0.385), "music": (0.530, 0.584), "Psychology": (0.963, 0.975)},
    "D1024": {"TCM": (0.350, 0.438), "music": (0.821, 0.833), "Psychology": (0.997, 1.000)},
    "D2048": {"TCM": (0.400, 0.482), "music": (0.986, 0.986), "Psychology": (1.000, 1.000)},
    "P": {"TCM": (0.668, 0.637), "music": (0.815, 0.801), "Psychology": (0.922, 0.904)},
    "D@P": {"TCM": (0.393, 0.483), "music": (0.492, 0.545), "Psychology": (0.895, 0.924)},
}
# U0 (design_stage1.md): dataset -> scope -> (survivors, total)
U0 = {"TCM": {"page": (2, 292), "region": (133, 308)}, "music": {"page": (55, 393), "region": (109, 267)},
      "Psychology": {"page": (136, 218), "region": (169, 182)}}
EPS = 1e-12


def jl(path):
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def mean(xs):
    return statistics.mean(xs) if xs else None


def r4(x):
    return None if x is None else round(x, 4)


def dedup_pages(points):
    """harness _vision_pages: dedup by key, then project to (doc_id, page) in order."""
    seen_k, seen_p, out = set(), set(), []
    for p in points:
        if p["key"] in seen_k:
            continue
        seen_k.add(p["key"])
        k = (p["doc_id"], p["page"])
        if k not in seen_p:
            seen_p.add(k)
            out.append(k)
    return out


def surv(row, cand):
    return row["candidates"][cand]["survival"]["all"][0]


def fid(row, cand):
    return row["candidates"][cand]["fidelity20"]


def paired(rows, x, y, val):
    imp = wor = eq = 0
    for r in rows:
        d = val(r, x) - val(r, y)
        if d > EPS:
            imp += 1
        elif d < -EPS:
            wor += 1
        else:
            eq += 1
    return {"improved": imp, "worse": wor, "equal": eq}


def compare(rows, x, y):
    """Four conditions of the decision rule, X against Y."""
    out = {}
    for name, val in (("survival", surv), ("fidelity", fid)):
        mx = mean([val(r, x) for r in rows])
        my = mean([val(r, y) for r in rows])
        if name == "survival":
            mx, my = mx / 20, my / 20  # denominators are 20 on every row (asserted)
        pc = paired(rows, x, y, val)
        out[name] = {"mean_x": r4(mx), "mean_y": r4(my), "mean_higher": mx > my + EPS, **pc,
                     "count_better": pc["improved"] > pc["worse"]}
    out["beats"] = all(out[m]["mean_higher"] and out[m]["count_better"] for m in ("survival", "fidelity"))
    return out


def spearman(xs, ys):
    def ranks(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        rk = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                rk[order[k]] = (i + j) / 2
            i = j + 1
        return rk
    a, b = np.array(ranks(xs)), np.array(ranks(ys))
    if a.std() == 0 or b.std() == 0:
        return None
    return float(np.corrcoef(a, b)[0, 1])


def sign_count(diffs):
    return {"positive": sum(d > EPS for d in diffs), "negative": sum(d < -EPS for d in diffs),
            "zero": sum(abs(d) <= EPS for d in diffs), "n": len(diffs)}


def main():
    rows = {ds: jl(RES / f"s1cmp_{ds}.jsonl") for ds in DATASETS}
    scans = {ds: json.loads((RES / f"s1cmp_{ds}_scan.json").read_text()) for ds in DATASETS}
    runs = {(r["dataset"], r["qid"]): r for r in jl(RES / "runs.jsonl")}
    m2sum = json.loads((RES / "summary.json").read_text())
    supp = json.loads((RES / "supplement.json").read_text())
    lead = {}
    for f in ("queries_lead_tcm.json", "queries_lead_music.json", "queries_lead_psychology.json"):
        for q in json.loads((HERE / "inputs" / f).read_text())["questions"]:
            lead[q["qid"]] = tuple(q["source_page"])
    gold = {q["qid"]: {tuple(g) for g in q["gold"]}
            for q in json.loads((HERE / "inputs/queries_captured.json").read_text())["questions"] if q["gold"]}
    checks = {}
    out = {"datasets": {}, "checks": checks}

    # ---- integrity and known answers -------------------------------------------------------------------------
    for ds in DATASETS:
        rs = rows[ds]
        assert len(rs) == {"TCM": 30, "music": 33, "Psychology": 20}[ds], ds
        for r in rs:
            assert r["errors"] == {}, (ds, r["qid"], r["errors"])
            assert set(r["candidates"]) == set(CANDS), (ds, r["qid"])
            assert r["d128_vs_m2_b"]["ok"], (ds, r["qid"])
            for c in CANDS:
                assert r["candidates"][c]["survival"]["all"][1] == 20, (ds, r["qid"], c)
            assert r["candidates"]["D@P"]["set_size"] == r["candidates"]["P"]["set_size"], (ds, r["qid"])
        for c in CANDS:
            s = mean([surv(r, c) / 20 for r in rs])
            f = mean([fid(r, c) for r in rs])
            # the record rounds to 3 places (Psychology D1024 survival 0.9975 is printed 0.997): half-unit tolerance
            assert all(abs(a - b) <= 0.0005 + 1e-9 for a, b in zip((s, f), RECORDED[c][ds])), (ds, c, s, f)
        for scope, (num, den) in U0[ds].items():
            got = [sum(r["candidates"]["D128"]["survival"].get(scope, [0, 0])[i] for r in rs) for i in (0, 1)]
            assert tuple(got) == (num, den), (ds, scope, got)
        assert round(mean([fid(r, "D128") for r in rs]), 4) == m2sum[ds]["fidelity20_b_vs_c"]["mean"], ds
    checks["raw_means_reproduce_record_stage2"] = True
    checks["u0_scope_counts_reproduced"] = True
    checks["d128_fidelity_equals_m2"] = True
    checks["errors_empty_all_rows"] = True

    for ds in DATASETS:
        rs = rows[ds]
        sc = scans[ds]
        n_filtered = sc["scan"]["kept"] if isinstance(sc["scan"]["kept"], int) else sc["n_scanned"]
        res = {"questions": len(rs), "filtered_points": n_filtered}

        # ---- primary comparisons ------------------------------------------------------------------------------
        res["vs_R32"] = {c: compare(rs, c, "D128") for c in ("E24", "G32")}
        res["R32_vs"] = {c: compare(rs, "D128", c) for c in ("E24", "G32")}
        res["ladder"] = {c: {g: compare(rs, c, g) for g in RUNGS} for c in ("E24", "G32")}
        res["P_vs_DatP"] = compare(rs, "P", "D@P")
        res["DatP_vs_P"] = compare(rs, "D@P", "P")
        res["rung_share_of_filtered"] = {g: r4(int(g[1:]) / n_filtered) for g in ("D128",) + RUNGS}

        # ---- per-scope survival, pooled and per-question ------------------------------------------------------
        scope = {}
        for c in CANDS:
            cell = {}
            for s in ("page", "region"):
                have = [r["candidates"][c]["survival"][s] for r in rs if s in r["candidates"][c]["survival"]]
                num = sum(h[0] for h in have)
                den = sum(h[1] for h in have)
                cell[s] = {"survivors": num, "total": den, "pooled": r4(num / den) if den else None,
                           "per_question_mean": r4(mean([h[0] / h[1] for h in have])),
                           "questions": len(have), "excluded_no_c_point": len(rs) - len(have)}
            scope[c] = cell
        res["scope_survival"] = scope
        # paired per-scope E24 against R32 (scope-split questions only)
        res["scope_paired_E24_vs_R32"] = {}
        for s in ("page", "region"):
            diffs = [r["candidates"]["E24"]["survival"][s][0] - r["candidates"]["D128"]["survival"][s][0]
                     for r in rs if s in r["candidates"]["D128"]["survival"]]
            res["scope_paired_E24_vs_R32"][s] = sign_count(diffs)

        # ---- band at 128: can a tie flip a paired outcome? ----------------------------------------------------
        band = {}
        for c, key in (("E24", "E24"), ("G32", "G32")):
            flips, in_band_total = [], 0
            for r in rs:
                q = r["qid"]
                band_ids = set(sc["bands_at_128"][key].get(q, []))
                # a band of one id is rank 128 alone: no tie, nothing can swap (review F1)
                c_in_band = [p for p in sc["c_ranks"][q] if p["id"] in band_ids] if len(band_ids) > 1 else []
                in_band_total += len(c_in_band)
                d = surv(r, c) - surv(r, "D128")
                if c_in_band and len(c_in_band) >= abs(d):
                    flips.append({"qid": q, "c_in_band": len(c_in_band), "survival_diff": d})
            band[c] = {"c_points_in_tied_band": in_band_total, "questions_could_flip": flips,
                       "tied_bands": sum(len(v) > 1 for v in sc["bands_at_128"][key].values())}
        res["band_at_128"] = band

        # ---- secondary measures --------------------------------------------------------------------------------
        sec = {}
        for c in CANDS:
            ss = [r["candidates"][c]["set_size"] for r in rs]
            sec[c] = {
                "region_share_cascade20": r4(mean([r["candidates"][c]["region_share_cascade20"] for r in rs
                                                   if r["candidates"][c]["region_share_cascade20"] is not None])),
                "region_share_stage1_20": r4(mean([r["candidates"][c]["region_share_stage1_20"] for r in rs
                                                   if r["candidates"][c].get("region_share_stage1_20") is not None])),
                "set_size": {"min": min(ss), "median": statistics.median(ss), "max": max(ss)},
            }
        # S1 lead source-page hit@20 and C3 captured page recall@20 per candidate, harness projection
        hits = {c: [] for c in CANDS + ("c", "b")}
        recall = {c: [] for c in CANDS + ("c", "b")}
        for r in rs:
            m2 = runs[(ds, r["qid"])]
            lists = {c: r["candidates"][c]["points"] for c in CANDS}
            lists["c"] = m2["c"]["points"]
            lists["b"] = m2["b"]["points"]
            for c, pts in lists.items():
                pages = set(dedup_pages(pts))
                if r["qid"] in lead:
                    hits[c].append(1.0 if lead[r["qid"]] in pages else 0.0)
                if r["qid"] in gold:
                    recall[c].append(len(gold[r["qid"]] & pages) / len(gold[r["qid"]]))
        if hits["b"]:
            assert round(mean(hits["b"]), 4) == supp[ds]["S1_lead_source_page_hit20"]["b"]["mean"], ds
            assert round(mean(hits["c"]), 4) == supp[ds]["S1_lead_source_page_hit20"]["c"]["mean"], ds
            assert round(mean(hits["D128"]), 4) == round(mean(hits["b"]), 4), ds
        if recall["b"]:
            assert round(mean(recall["b"]), 4) == m2sum[ds]["page_recall20_captured"]["b"]["mean"], ds
            assert round(mean(recall["c"]), 4) == m2sum[ds]["page_recall20_captured"]["c"]["mean"], ds
        for c in hits:
            sec.setdefault(c, {})
            sec[c]["S1_lead_hit20"] = {"mean": r4(mean(hits[c])), "n": len(hits[c])}
            sec[c]["C3_page_recall20"] = {"mean": r4(mean(recall[c])), "n": len(recall[c])}
        # tokens per row of stage-1 points (R32 / E24 / G32 top 128 by client rank) and of (c) points
        meta = sc["meta"]
        for c, key, rows_field in (("D128", "R32", "dense_rows"), ("E24", "E24", "e24_rows"),
                                   ("G32", "G32", "dense_rows")):
            tpr, reg = [], []
            for r in rs:
                top = [i for i, _ in sc["heaps"][key][r["qid"]][:128]]
                for i in top:
                    m = meta[i]
                    tpr.append(m["n_tokens"] / m[rows_field])
                reg.append(sum(meta[i]["scope"] == "region" for i in top) / len(top))
            sec[c]["stage1_tokens_per_row_median"] = r4(statistics.median(tpr))
            sec[c]["stage1_region_share_128"] = r4(mean(reg))
        c_tpr = {"page": [], "region": []}
        for r in rs:
            for p in sc["c_ranks"][r["qid"]]:
                m = meta[p["id"]]
                c_tpr[m["scope"]].append(m["n_tokens"] / m["dense_rows"])
        sec["c_points_tokens_per_row_R32_median"] = {s: r4(statistics.median(v)) if v else None
                                                    for s, v in c_tpr.items()}
        sec["P"]["stage1_tokens_per_row_median"] = "unavailable (checkpoint meta covers heap and (c) ids only)"
        res["secondary"] = sec
        out["datasets"][ds] = res

    checks["s1_c3_known_answers_reproduced"] = True

    # ---- verdicts --------------------------------------------------------------------------------------------
    verdicts = {}
    for c in ("E24", "G32"):
        beats = {ds: out["datasets"][ds]["vs_R32"][c]["beats"] for ds in DATASETS}
        loses = {ds: out["datasets"][ds]["R32_vs"][c]["beats"] for ds in DATASETS}
        v = ("helps" if beats["TCM"] and beats["music"] else
             "hurts" if loses["TCM"] and loses["music"] else "inconclusive")
        depth = None
        if v == "helps":
            depth = {}
            for ds in DATASETS:
                lad = out["datasets"][ds]["ladder"][c]
                not_beaten = [g for g in RUNGS if not lad[g]["beats"]]
                depth[ds] = not_beaten[0] if not_beaten else "beats every rung to D2048"
        verdicts[c] = {"verdict": v, "beats_R32": beats, "R32_beats": loses, "depth_equivalent": depth}
    verdicts["P"] = {ds: ("P beats D@P" if out["datasets"][ds]["P_vs_DatP"]["beats"] else
                          "D@P beats P" if out["datasets"][ds]["DatP_vs_P"]["beats"] else "neither")
                     for ds in DATASETS}
    out["verdicts"] = verdicts

    # ---- D1 ---------------------------------------------------------------------------------------------------
    d1 = jl(RES / "s1cmp_d1.jsonl")
    nq = {}
    for r in d1:
        if r["qid"] not in nq:
            nq[r["qid"]] = int(np.load(RES / "emb" / f"{r['qid']}.npy").shape[0])
        r["ngap"] = r["gap"] / nq[r["qid"]]
    d1out = {"query_rows": {"min": min(nq.values()), "median": statistics.median(nq.values()),
                            "max": max(nq.values())}}
    for ds in DATASETS:
        pts = [r for r in d1 if r["dataset"] == ds]
        table = {}
        for scope in ("region", "page"):
            for b in BINS:
                cell = [r["ngap"] for r in pts if r["scope"] == scope and r["bin"] == b]
                if cell:
                    table[f"{scope} {b}"] = {"n": len(cell), "mean_ngap": r4(mean(cell)),
                                             "read": len(cell) >= 5}
        byq = {}
        for r in pts:
            byq.setdefault(r["qid"], []).append(r)
        readable_reg = {b for b in BINS[1:]
                        if sum(1 for r in pts if r["scope"] == "region" and r["bin"] == b) >= 5}
        bin_up, page_reg, rho, m12 = [], [], [], []
        for q, rr in byq.items():
            reg_bins = {}
            for r in rr:
                if r["scope"] == "region":
                    reg_bins.setdefault(r["bin"], []).append(r["gap"])
            present = [b for b in BINS if b in reg_bins and b in readable_reg]
            if len(present) >= 2:
                bin_up.append(mean(reg_bins[present[-1]]) - mean(reg_bins[present[0]]))
            pg = [r["gap"] for r in rr if r["scope"] == "page"]
            rg = [r["gap"] for r in rr if r["scope"] == "region"]
            if pg and rg:
                page_reg.append(mean(pg) - mean(rg))
            if len(rr) >= 5:
                s = spearman([r["t"] for r in rr], [r["gap"] for r in rr])
                if s is not None:
                    rho.append(s)
            pg12 = [r["gap"] for r in rr if r["scope"] == "page" and r["bin"] == "t>12"]
            rg12 = [r["gap"] for r in rr if r["scope"] == "region" and r["bin"] == "t>12"]
            if pg12 and rg12:
                m12.append(mean(pg12) - mean(rg12))
        d1out[ds] = {"bins_normalised": table, "questions": len(byq),
                     "i_region_higher_bin_minus_lower": sign_count(bin_up),
                     "ii_page_minus_region": sign_count(page_reg),
                     "ii_page_minus_region_median_normalised": None,
                     "iii_spearman_gap_t": {**sign_count(rho), "median_rho": r4(statistics.median(rho)) if rho
                                            else None},
                     "iv_t_gt_12_page_minus_region": sign_count(m12)}
        # normalised magnitudes for (ii) and (iv): per-question differences / query rows
        pr_n, m12_n = [], []
        for q, rr in byq.items():
            pg = [r["ngap"] for r in rr if r["scope"] == "page"]
            rg = [r["ngap"] for r in rr if r["scope"] == "region"]
            if pg and rg:
                pr_n.append(mean(pg) - mean(rg))
            pg12 = [r["ngap"] for r in rr if r["scope"] == "page" and r["bin"] == "t>12"]
            rg12 = [r["ngap"] for r in rr if r["scope"] == "region" and r["bin"] == "t>12"]
            if pg12 and rg12:
                m12_n.append(mean(pg12) - mean(rg12))
        d1out[ds]["ii_page_minus_region_median_normalised"] = r4(statistics.median(pr_n)) if pr_n else None
        d1out[ds]["iv_page_minus_region_t_gt_12_median_normalised"] = r4(statistics.median(m12_n)) if m12_n else None
        t12 = {s: [r["t"] for r in pts if r["scope"] == s and r["bin"] == "t>12"] for s in ("page", "region")}
        d1out[ds]["t_gt_12_median_t"] = {s: r4(statistics.median(v)) if v else None for s, v in t12.items()}
    out["D1"] = d1out

    (RES / "s3_summary.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps({"verdicts": out["verdicts"], "checks": checks}, indent=1))


if __name__ == "__main__":
    main()
