"""Seeded page sample for the lead-written Q-F questions (design r2 Query sets). Host only, read-only: scrolls the
lab vision collections at 172.20.0.2:6333 (qdrant-go by IP; never localhost:6333, which is prod).

For each dataset: list every page-scope vision point (doc_id, page_num_int), draw 40 pages with
random.Random(SEED), and print each page's stored text (the page point's content_with_weight). The lead reads
the text and writes one question per usable page into inputs/queries_lead_<dataset>.json, tagged with its source
page; a page is skipped (and the reason recorded) when it holds no answerable content (blank, index, contents,
front matter). No retrieval result is read.

Usage: python3 -I sample_pages.py <dataset name> [n]
"""
import json
import random
import sys
import urllib.request

QDRANT = "http://172.20.0.2:6333"
TENANT = "18ae692a25c011f0b40b0242ac140007"
DATASETS = {"TCM": "415b04a62bad11f1b4cf95d41b044d0b", "Psychology": "119fa2d4b2a511f181271de208d4ec14",
            "music": "fb3d6b9e7c4811f1b87fb7e4956d8186"}
SEED = 20261210


def post(path, body):
    req = urllib.request.Request(QDRANT + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)["result"]


def main():
    name = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    kb = DATASETS[name]
    coll = "ragflow_%s_%s_vision" % (TENANT, kb)
    flt = {"must": [{"key": "kb_id", "match": {"value": kb}}, {"key": "vision_scope_kwd", "match": {"value": "page"}}]}
    pages, offset = [], None
    while True:
        body = {"filter": flt, "limit": 1000, "with_payload": ["doc_id", "page_num_int", "docnm_kwd"], "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        res = post("/collections/%s/points/scroll" % coll, body)
        for p in res["points"]:
            pl = p["payload"]
            pg = pl.get("page_num_int")
            pg = pg[0] if isinstance(pg, list) else pg
            pages.append((pl["doc_id"], int(pg), pl.get("docnm_kwd", ""), p["id"]))
        offset = res.get("next_page_offset")
        if offset is None:
            break
    pages.sort()
    picked = random.Random(SEED).sample(pages, min(n, len(pages)))
    print("# %s: %d page points, %d drawn with seed %d" % (name, len(pages), len(picked), SEED))
    ids = [p[3] for p in picked]
    got = post("/collections/%s/points" % coll, {"ids": ids, "with_payload": ["content_with_weight"], "with_vector": False})
    text = {str(p["id"]): p["payload"].get("content_with_weight") or "" for p in got}
    for i, (doc, pg, docnm, pid) in enumerate(picked, 1):
        body = " ".join(text.get(str(pid), "").split())
        print("\n=== S%02d doc=%s page=%d name=%s\n%s" % (i, doc, pg, docnm, body[:1800]))


if __name__ == "__main__":
    main()
