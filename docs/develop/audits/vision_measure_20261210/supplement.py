"""M3 supplement: offline numbers from the frozen M2 rows (res/runs.jsonl); no service call.

Not a design r2 claim. It adds, per dataset:
- S1 lead source-page hit@20: the lead wrote each question from one frozen page (inputs/queries_lead_*.json,
  `source_page`); the share of questions whose source page is in a variant's 20-point page projection.
- S2 per-question spread of Fidelity@20 (b vs c) and stage-1 survival: min, median, max.
- S3 list composition: the share of region points among each variant's 20 points.
- S4 on the captured gold (Q-C), post hoc: gold pages that (c) finds and (b) misses. Design r2 F4b says captured
  labels prove nothing about stage 1. S4 counts pages; by the stage-1 invariant below, the (c) point behind each
  one lies outside stage 1, which does not show that stage 1 kept the page out of prod's answer.
- S5 fused recall on Q-C under the `page_num` projection (one page per chunk) beside the harness's `positions`
  projection, to separate a projection effect from a fused gain.
Checks (assert, the script fails if one breaks):
- the copied projection reproduces res/summary.json's Fidelity@20 (b vs c) and stage-1 survival means;
- stage-1 invariant on every row: (b) ⊆ stage-1 ids, and every (c) id inside stage 1 is in (b). With exact scans
  and the same stage-2 MaxSim this holds by construction (barring a rank-20 tie), so it confirms the stage-1 replay
  equals the live prefetch. Given it, the (c) points behind a page (c) finds and (b) misses lie outside stage 1
  (by point; another point of that page may sit in stage 1 below (b)'s 20);
- fused (`page_num` projection) equals (b)'s page set on every row.
Page projection and dedup are the harness's own rules (harness.py dedup, _vision_pages, _fused_pages), copied here so
the script needs no vendored import. Run: python3 -B supplement.py  (writes res/supplement.json)
"""
import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(p):
    return json.loads((HERE / p).read_text())


def dedup(points):
    seen, out = set(), []
    for p in points:
        if p["key"] in seen:
            continue
        seen.add(p["key"])
        out.append(p)
    return out


def vision_pages(res):
    seen, out = set(), []
    for p in dedup(res["points"]):
        k = (p["doc_id"], p["page"])
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def fused_pages(chunks):
    seen, out = set(), []
    for c in chunks:
        for pg in c["pages"]:
            k = (c["doc_id"], pg)
            if k not in seen:
                seen.add(k)
                out.append(k)
    return out


def spread(xs):
    return {"min": round(min(xs), 4), "median": round(statistics.median(xs), 4), "max": round(max(xs), 4),
            "n": len(xs)} if xs else None


def main():
    rows = [json.loads(l) for l in (HERE / "res/runs.jsonl").read_text().splitlines() if l.strip()]
    lead = {}
    for f in ("queries_lead_tcm.json", "queries_lead_music.json", "queries_lead_psychology.json"):
        for q in load("inputs/" + f)["questions"]:
            lead[q["qid"]] = tuple(q["source_page"])
    gold = {q["qid"]: {tuple(g) for g in q["gold"]}
            for q in load("inputs/queries_captured.json")["questions"] if q["gold"]}
    out = {}
    for r in rows:
        if r["errors"]:
            continue
        ds = out.setdefault(r["dataset"], {"lead_hit": {v: [] for v in "abc"} | {"fused": []},
                                           "fid_b": [], "surv": [], "region_share": {v: [] for v in "abc"},
                                           "gold_c_not_b": [], "fused_recall": {"positions": [], "page_num": []}})
        pages = {v: vision_pages(r[v]) for v in "abc"}
        pages["fused"] = fused_pages(r["fused"])
        c_set = set(pages["c"])
        s1 = set(r["s1_ids"])
        b_ids = {p["id"] for p in r["b"]["points"]}
        assert b_ids <= s1, ("stage-1 invariant: (b) outside stage 1", r["qid"])
        assert all(p["id"] in b_ids for p in r["c"]["points"] if p["id"] in s1), ("stage-1 invariant", r["qid"])
        fused_pn = {(c["doc_id"], c["page_num"][0]) for c in r["fused"]}
        assert fused_pn == set(pages["b"]), ("fused page_num set != (b) pages", r["qid"])
        if c_set:
            ds["fid_b"].append(len(set(pages["b"]) & c_set) / len(c_set))
        c_ids = [p["id"] for p in r["c"]["points"]]
        if c_ids:
            s1 = set(r["s1_ids"])
            ds["surv"].append(sum(1 for i in c_ids if i in s1) / len(c_ids))
        for v in "abc":
            pts = r[v]["points"]
            if pts:
                ds["region_share"][v].append(sum(1 for p in pts if p["scope"] == "region") / len(pts))
        if r["qid"] in lead:
            for v in pages:
                ds["lead_hit"][v].append(1.0 if lead[r["qid"]] in set(pages[v]) else 0.0)
        if r["qid"] in gold:
            g_set = gold[r["qid"]]
            ds["fused_recall"]["positions"].append(len(g_set & set(pages["fused"])) / len(g_set))
            ds["fused_recall"]["page_num"].append(len(g_set & fused_pn) / len(g_set))
            for g in sorted(g_set & c_set - set(pages["b"])):
                ds["gold_c_not_b"].append({"qid": r["qid"], "page": list(g)})
    designed = load("res/summary.json")
    summary = {}
    for name, ds in sorted(out.items()):
        for mine, theirs in ((ds["fid_b"], "fidelity20_b_vs_c"), (ds["surv"], "stage1_survival_by_point")):
            assert round(statistics.mean(mine), 4) == designed[name][theirs]["mean"], (name, theirs)
        summary[name] = {
            "S1_lead_source_page_hit20": {v: ({"mean": round(sum(x) / len(x), 4), "n": len(x)} if x else None)
                                          for v, x in ds["lead_hit"].items()},
            "S2_fidelity20_b_vs_c": spread(ds["fid_b"]),
            "S2_stage1_survival_by_point": spread(ds["surv"]),
            "S3_region_share_of_points": {v: (round(statistics.mean(x), 4) if x else None)
                                          for v, x in ds["region_share"].items()},
            "S4_gold_found_by_c_missed_by_b": ds["gold_c_not_b"],
            "S5_fused_recall20_captured": {k: ({"mean": round(statistics.mean(x), 4), "n": len(x)} if x else None)
                                           for k, x in ds["fused_recall"].items()},
        }
    summary["checks"] = {"summary_means_reproduced": True, "stage1_invariant_all_rows": True,
                         "fused_page_num_equals_b_all_rows": True, "rows": len(rows)}
    (HERE / "res/supplement.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
