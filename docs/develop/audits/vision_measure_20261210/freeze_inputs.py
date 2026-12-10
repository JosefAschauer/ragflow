"""Freeze the measurement's host-side inputs (design r2, M1). Host only, read-only.

Reads:
  * a copy of prod's `/ragflow_data/evaluation/eval_citation_feedback.jsonl` (argument 1, taken with a read-only
    `docker exec ragflow_test cat`);
  * prod's `test/benchmark/test_docs/vision_chat_eval_tcm.json` (argument 2, read from the ragflow_p1 checkout);
  * the lab MySQL (SELECT only, through `docker exec ragflow-go-stack-mysql-go-1`).

Writes `inputs/kb_rows.json`, `inputs/documents.json`, `inputs/queries_captured.json` and
`inputs/queries_tcm_eval.json`. Stops on any difference from the design's label census.

Usage: python3 -I freeze_inputs.py <fb.jsonl> <vision_chat_eval_tcm.json>
"""
import collections
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUTS = HERE / "inputs"
TENANT = "18ae692a25c011f0b40b0242ac140007"
DATASETS = {
    "TCM": "415b04a62bad11f1b4cf95d41b044d0b",
    "Psychology": "119fa2d4b2a511f181271de208d4ec14",
    "music": "fb3d6b9e7c4811f1b87fb7e4956d8186",
}
MYSQL = ["docker", "exec", "-i", "ragflow-go-stack-mysql-go-1", "sh", "-c",
         "MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go --default-character-set=utf8mb4 --batch --raw --skip-column-names"]
# The label census (design r2 "Hard facts", "Captured labels"), corrected by the M1 freeze: the design says 17
# questions (14 music) and 12 cited doc_ids; the same 133-row file gives 16 (13 music) distinct question texts in
# lab datasets and 15 distinct cited doc_ids (record.md, "Census correction").
CENSUS = {"rows": 133, "correct_with_gold": 118, "wrong": 15, "gold_with_page": 107, "gold_with_region": 55,
          "lab_questions": 16, "lab_questions_music": 13, "lab_questions_tcm": 3, "cited_doc_ids": 15}


def mysql_json(sql):
    out = subprocess.run(MYSQL, input=sql, capture_output=True, text=True, timeout=60, check=True).stdout
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def freeze_kb_rows():
    ids = ",".join("'%s'" % kb for kb in DATASETS.values())
    rows = mysql_json(
        "select json_object('id', k.id, 'name', k.name, 'tenant_id', k.tenant_id, 'status', k.status, "
        "'vision_generation', k.vision_generation, 'permission', k.permission, "
        "'parser_config', cast(f.parser_config as json)) "
        "from knowledgebase k join fork_dataset_profile f on f.kb_id = k.id where k.id in (%s) order by k.id;" % ids)
    if sorted(r["id"] for r in rows) != sorted(DATASETS.values()):
        raise SystemExit("kb rows: expected the three datasets, got %s" % [r["id"] for r in rows])
    for row in rows:
        if row["tenant_id"] != TENANT:
            raise SystemExit("kb %s: tenant %s" % (row["id"], row["tenant_id"]))
    return rows


def freeze_documents():
    ids = ",".join("'%s'" % kb for kb in DATASETS.values())
    return mysql_json("select json_object('id', id, 'kb_id', kb_id, 'name', name, 'status', status) "
                      "from document where kb_id in (%s) order by kb_id, id;" % ids)


def freeze_captured(path, documents):
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    by_id = {d["id"]: d for d in documents}
    lab_kbs = set(DATASETS.values())
    counts = collections.Counter(rows=len(rows))
    excluded = collections.Counter()
    gold = collections.OrderedDict()
    cited = set()
    for row in rows:
        prov = row["provenance"]
        cit = prov.get("citation") or {}
        golds = row.get("gold_citations") or []
        if prov.get("verdict") == "wrong":
            counts["wrong"] += 1
            excluded["wrong_verdict"] += 1
            continue
        if prov.get("verdict") != "correct" or not golds:
            raise SystemExit("row %s: verdict %r with %d gold entries" % (row["id"], prov.get("verdict"), len(golds)))
        counts["correct_with_gold"] += 1
        if len(golds) != 1:
            raise SystemExit("row %s: %d gold entries (the freeze expects one)" % (row["id"], len(golds)))
        entry = golds[0]
        if entry.get("doc") != cit.get("doc_name"):
            raise SystemExit("row %s: gold doc name differs from the citation's" % row["id"])
        dataset = cit.get("dataset_id")
        if "page" in entry:
            counts["gold_with_page"] += 1
            if entry.get("region"):
                counts["gold_with_region"] += 1
            if entry["page"] != cit.get("page"):
                raise SystemExit("row %s: gold page differs from the citation's" % row["id"])
        if not dataset:
            excluded["no_dataset"] += 1
            continue
        if dataset not in lab_kbs:
            excluded["dataset_not_in_lab"] += 1
            continue
        key = (row["question"], dataset)
        doc = by_id.get(cit["doc_id"])
        # The design's fact is "the same id" (hard facts); a lab document can carry a longer stored name.
        if doc is None or doc["kb_id"] != dataset:
            raise SystemExit("row %s: cited doc %s is not in lab dataset %s" % (row["id"], cit["doc_id"], dataset))
        if doc["name"] != cit["doc_name"]:
            counts["lab_name_differs_rows"] += 1
        cited.add(cit["doc_id"])
        record = gold.setdefault(key, {"question": row["question"], "dataset_id": dataset, "gold": [],
                                       "rows": 0, "rows_without_page": 0})
        record["rows"] += 1
        if "page" not in entry:
            excluded["gold_without_page"] += 1
            record["rows_without_page"] += 1
            continue
        pair = [cit["doc_id"], int(entry["page"])]
        if pair not in record["gold"]:
            record["gold"].append(pair)
    names = {v: k for k, v in DATASETS.items()}
    per_ds = collections.Counter(names[ds] for (_, ds) in gold)
    counts["lab_questions"] = len(gold)
    counts["lab_questions_music"] = per_ds["music"]
    counts["lab_questions_tcm"] = per_ds["TCM"]
    counts["cited_doc_ids"] = len(cited)
    diff = {k: (counts[k], v) for k, v in CENSUS.items() if counts[k] != v}
    if diff:
        raise SystemExit("label census differs from the design (got, design): %s" % diff)
    questions = []
    for n, record in enumerate(gold.values(), 1):
        questions.append(dict(qid="cap-%02d" % n, source="captured", **record))
    return {"census": dict(counts), "excluded_rows": dict(excluded),
            "note": "Q-C = the questions with a non-empty gold list; Q-F takes every question.",
            "questions": questions}


def freeze_tcm_eval(path):
    data = json.load(open(path, encoding="utf-8"))
    cases = data["cases"]
    if len(cases) != 7:
        raise SystemExit("TCM eval: %d cases, the design says 7" % len(cases))
    tcm = DATASETS["TCM"]
    out = [{"qid": c["id"], "source": "tcm_eval", "question": c["question"], "dataset_id": tcm} for c in cases]
    anchors = next(c for c in cases if c["id"] == "tcm-007")["evidence_anchors"]
    return {"questions": out,
            "tcm007_anchors": [[a["document_id"], int(a["page"])] for a in anchors]}


def main():
    fb, tcm_eval = sys.argv[1], sys.argv[2]
    INPUTS.mkdir(exist_ok=True)
    kb_rows = freeze_kb_rows()
    documents = freeze_documents()
    captured = freeze_captured(fb, documents)
    tcm = freeze_tcm_eval(tcm_eval)
    anchor_docs = {d["id"]: d for d in documents}
    for doc_id, _ in tcm["tcm007_anchors"]:
        if anchor_docs.get(doc_id, {}).get("kb_id") != DATASETS["TCM"]:
            raise SystemExit("tcm-007 anchor doc %s is not in the lab TCM dataset" % doc_id)
    for name, value in (("kb_rows.json", kb_rows), ("documents.json", documents),
                        ("queries_captured.json", captured), ("queries_tcm_eval.json", tcm)):
        (INPUTS / name).write_text(json.dumps(value, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                                   encoding="utf-8")
    print(json.dumps({"census": captured["census"], "excluded": captured["excluded_rows"],
                      "kb_rows": len(kb_rows), "documents": len(documents)}))


if __name__ == "__main__":
    main()
