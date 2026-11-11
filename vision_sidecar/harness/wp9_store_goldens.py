"""WP9 U6 store goldens: what the fork's own store services answer.

  python -B harness/wp9_store_goldens.py   -> testdata/wp9_store_goldens.json

The vendored services (api/db/services/eval_feedback_service.py, gold_set_service.py, artifact_gold_service.py,
abstain_eval_service.py) run here over fixture files in a temporary tree (EVAL_CITATION_FEEDBACK_PATH,
GOLD_SET_DIR, ARTIFACT_GOLD_DIR), with the clock frozen at FROZEN. Every input and output is carried as json.dumps
text (NaN/Infinity allowed), so the Go test (internal/forkeval/store) reads it with pyvalue.JSONLoads and keeps the
Python value domain. An exception is recorded as [type, str(exc)]; the fork's path inside a message is replaced by
"<dir>". R9 cells are the route's int() check plus build_citation_feedback_entry over a conversation of the regular
layout (each assistant message at an odd index), which the lab's per-message reference reproduces (wp9_design.md
§3.7). test_wp9_store_goldens.py reruns this generator and diffs (lab runtime).
"""
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SIDECAR = HERE.parent
sys.path.insert(0, str(SIDECAR))

FROZEN = 1731240000.5
DS = "c0ffee01c0ffee01c0ffee01c0ffee01"
OTHER = "c0ffee02c0ffee02c0ffee02c0ffee02"


def dumps(value):
    return json.dumps(value, sort_keys=False)


def exc(e, root):
    return [type(e).__name__, str(e).replace(root, "<dir>")]


def r9_conv(answer="see [ID:0] and [2]\nline two [ID:2]\n[1] other", chunks=None, prologue=True):
    chunks = chunks if chunks is not None else [
        {"doc_id": "d1", "kb_id": DS, "docnm_kwd": "Book.pdf", "page_num": [12], "image_id": "img-1",
         "positions": [[12, 1, 2, 3, 4]]},
        {"document_id": "d2", "dataset_id": DS, "document_name": "Other.pdf", "page_num_int": "7", "img_id": "img-2",
         "position_int": [[9, 1, 2, 3, 4]]},
        {"doc_id": "d3", "kb_id": DS, "docnm_kwd": "", "page": True, "positions": [["x", 1]]},
        {"doc_id": "", "kb_id": DS, "positions": [[5.9, 0]]},
        {"doc_id": "d5", "kb_id": DS, "page_num": [], "page_num_int": [3.7]},
    ]
    messages = [{"id": "m0", "role": "assistant", "content": "Hi"}] if prologue else []
    messages += [{"id": "u1", "role": "user", "content": "What is it?"},
                 {"id": "a1", "role": "assistant", "content": answer}]
    # One reference per answered question (the fork's conv["reference"]); the prologue has none, so the answer's
    # reference is at (message index - 1) // 2 in both layouts.
    references = [{"chunks": chunks}]
    return {"id": "s1", "dialog_id": "chat1", "message": messages, "reference": references}


R9_CASES = [
    ("wrong, verdict padded and upper", r9_conv(), "a1", {"verdict": " Wrong ", "citation_index": 0}),
    ("missing without an index", r9_conv(), "a1", {"verdict": "missing"}),
    ("wrong without an index", r9_conv(), "a1", {"verdict": "wrong"}),
    ("index out of range", r9_conv(), "a1", {"verdict": "correct", "citation_index": 9}),
    ("index negative", r9_conv(), "a1", {"verdict": "correct", "citation_index": -1}),
    ("index true", r9_conv(), "a1", {"verdict": "correct", "citation_index": True}),
    ("index 3.7", r9_conv(), "a1", {"verdict": "correct", "citation_index": 3.7}),
    ("index ' 1 '", r9_conv(), "a1", {"verdict": "correct", "citation_index": " 1 "}),
    ("index '3.0'", r9_conv(), "a1", {"verdict": "correct", "citation_index": "3.0"}),
    ("index [1]", r9_conv(), "a1", {"verdict": "correct", "citation_index": [1]}),
    ("index NaN", r9_conv(), "a1", {"verdict": "correct", "citation_index": float("nan")}),
    ("index Infinity", r9_conv(), "a1", {"verdict": "correct", "citation_index": float("inf")}),
    ("bad verdict", r9_conv(), "a1", {"verdict": "great", "citation_index": 0}),
    ("unknown message", r9_conv(), "zz", {"verdict": "correct", "citation_index": 0}),
    ("the user message's id", r9_conv(), "u1", {"verdict": "correct", "citation_index": 0}),
    ("correct with doc, page list, region", r9_conv(), "a1", {"verdict": "correct", "citation_index": 0}),
    ("correct, fallback keys, page string", r9_conv(), "a1", {"verdict": "correct", "citation_index": 1}),
    ("correct, page bool skipped, positions not numeric", r9_conv(), "a1", {"verdict": "correct", "citation_index": 2}),
    ("correct without doc name or id", r9_conv(), "a1", {"verdict": "correct", "citation_index": 3}),
    ("page from an empty list then a float", r9_conv(), "a1", {"verdict": "wrong", "citation_index": 4}),
    ("figure label only", r9_conv(), "a1", {"verdict": "missing", "figure_label": "Fig. 1"}),
    ("figure label and subject, truncated", r9_conv(), "a1",
     {"verdict": "missing", "figure_label": " " + "L" * 130, "figure_subject": "S" * 310 + " "}),
    ("note truncated, non-string note", r9_conv(), "a1", {"verdict": "missing", "note": "n" * 2100}),
    ("note a number", r9_conv(), "a1", {"verdict": "missing", "note": 5}),
    ("excerpt [2] lines", r9_conv(), "a1", {"verdict": "wrong", "citation_index": 2}),
    ("excerpt truncated at 800", r9_conv(answer=("x [ID:0] " + "é" * 900)), "a1", {"verdict": "wrong", "citation_index": 0}),
    ("excerpt fallback head, splitlines separators", r9_conv(answer="a\x0bb [9] c\r\nd"), "a1",
     {"verdict": "wrong", "citation_index": 1}),
    ("no prologue", r9_conv(prologue=False), "a1", {"verdict": "correct", "citation_index": 0}),
]

R10_CASES = [
    ("correct with doc name, page, region", {"question": " Q? ", "verdict": "CORRECT", "doc_id": "d1",
                                             "doc_name": "Book.pdf", "page": 12, "image_id": "img", "citation_index": "2"}),
    ("correct with doc id only", {"question": "Q", "verdict": "correct", "doc_id": "d1"}),
    ("correct without doc", {"question": "Q", "verdict": "correct", "page": 3}),
    ("page an object, stored verbatim", {"question": "Q", "verdict": "wrong", "doc_name": "B", "page": {"x": 1}}),
    ("page a float", {"question": "Q", "verdict": "correct", "doc_name": "B", "page": 1.0}),
    ("question blank", {"question": "  ", "verdict": "wrong"}),
    ("verdict invalid", {"question": "Q", "verdict": "nope"}),
    ("index a list", {"question": "Q", "verdict": "wrong", "citation_index": [1]}),
    ("index an object", {"question": "Q", "verdict": "wrong", "citation_index": {}}),
    ("index unparsable", {"question": "Q", "verdict": "wrong", "citation_index": "x"}),
    ("index Infinity", {"question": "Q", "verdict": "wrong", "citation_index": float("inf")}),
    ("index true", {"question": "Q", "verdict": "wrong", "citation_index": True}),
    ("excerpt and note truncated, figure", {"question": "Q", "verdict": "missing", "answer_excerpt": "a" * 900,
                                            "note": "n" * 2001, "figure_label": "F", "figure_subject": "S"}),
    ("numbers as text fields", {"question": 7, "verdict": "wrong", "doc_name": 1.5, "image_id": 0, "note": True}),
]


def entry(question, verdict, ds=DS, **citation_fields):
    citation = {"index": None, "doc_id": "", "dataset_id": ds, "doc_name": "", "page": None, "image_id": "",
                "positions": []}
    citation.update(citation_fields)
    return {"id": "fb-1", "question": question, "provenance": {"source": "direct_feedback", "verdict": verdict,
                                                                  "citation": citation}}


def jl(*entries, raw_lines=()):
    return "\n".join([json.dumps(e, ensure_ascii=False) for e in entries] + list(raw_lines)) + "\n"


GOLD_CASES = [
    ("managed only", None, {"cases": [{"id": "m1", "question": " Q1 ", "gold_citations": [{"doc": "a"}], "extra": 1}]}),
    ("captured only", jl(entry("Q1", "correct", doc_name="A.pdf", page=3, image_id="r1"),
                         entry("Q1", "wrong", doc_name="B.pdf"),
                         entry("Q2", "missing", doc_id="dX"),
                         entry("Q1", "correct", doc_name="A.pdf", page=3, image_id="r1")), None),
    ("both: managed wins scalars, lists unioned, 1 and 1.0 one citation",
     jl(entry("Q1", "correct", doc_name="A.pdf", page=1)),
     [{"question": "Q1", "gold_citations": [{"doc": "A.pdf", "page": 1.0}, {"doc": "C"}], "id": "m9", "note": "x"}]),
    ("turns key", None, {"cases": [{"turns": [" hi ", "", 3]}, {"turns": "ab"}, {"question": "", "turns": []}]}),
    ("corrupt managed reads empty", jl(entry("Q1", "correct", doc_name="A")), "{not json"),
    ("partial journal line, other dataset, blank lines, CRLF",
     "\r\n".join([json.dumps(entry("Q1", "correct", doc_name="A")), '{"id": "x", "quest',
                  json.dumps(entry("Q1", "wrong", ds=OTHER, doc_name="Z")), "   ",
                  json.dumps(entry("Q3", "correct", ds=" " + DS + " ", doc_name="D"))]) + "\r\n", None),
    ("missing with citation {} joins nothing", jl({"id": "e", "question": "Q1", "provenance": {"verdict": "missing",
                                                                                             "citation": {}}}), None),
    ("correct without doc keeps an empty doc", jl(entry("Q1", "correct")), None),
    ("entry gold_citations used, region from image_id",
     jl({"id": "g", "question": "Q1", "gold_citations": [{"doc": "G", "page": 2}],
         "provenance": {"verdict": "correct", "citation": {"dataset_id": DS, "doc_name": "X", "image_id": "im"}}}), None),
    ("NaN items deduplicated by identity", jl({"id": "n", "question": "Q1", "figure_targets": [float("nan")],
                                                "provenance": {"verdict": "missing", "citation": {"dataset_id": DS}}},
                                               {"id": "n2", "question": "Q1", "figure_targets": [float("nan")],
                                                "provenance": {"verdict": "missing", "citation": {"dataset_id": DS}}}),
     [{"question": "Q1", "figure_targets": [float("nan")], "answer_contains": "ab"}]),
    ("managed list form, non-objects and keyless dropped, source replaced", None,
     [{"question": "Q", "source": "x"}, "str", 3, {"id": "k"}, {"question": "Q", "id": "second", "gold_facts": ["f"]}]),
    ("question not a string", None, [{"question": 5}, {"question": True, "id": "b"}]),
    ("journal entry not an object raises", jl(raw_lines=["[1, 2]"]), None),
    ("provenance a string raises", jl({"id": "p", "question": "Q", "provenance": "x"}), None),
    ("verdict mixed case", jl({"id": "v", "question": "Q", "provenance": {"verdict": "WrOng",
                                                                        "citation": {"dataset_id": DS, "doc_id": "d"}}}),
     None),
]

WRITE_CASES = [
    ("source stripped, keyless and non-objects dropped", [{"question": "Q", "source": "managed", "x": 1.0},
                                                          {"id": "k"}, "s", {"turns": ["t"], "source": "both"}]),
    ("empty", []),
]

ABSTAIN_CASES = [
    ("no files", DS, None, None),
    ("dict form, labels counted", DS,
     {"records": [{"candidate_key": "a", "label": "merge", "score": 1.0}, {"candidate_key": "b", "label": "split"},
                  {"candidate_key": "c", "label": "unsure"}, {"candidate_key": "d", "label": None},
                  {"candidate_key": "e", "label": "Merge"}, {"candidate_key": "f"}, {"label": "merge"},
                  {"candidate_key": "", "label": "merge"}, "x"]},
     {"model_id": "m", "decisions": {"a": "merge"}, "ab_result": {"n": 1.0}}),
    ("list form", DS, [{"candidate_key": "a", "label": "split"}], [1, 2]),
    ("corrupt records", DS, "{bad", None),
    ("corrupt A/B", DS, [], "{bad"),
    ("records null", DS, {"records": None}, None),
    ("id stripped", " " + DS + " ", [{"candidate_key": "a", "label": "merge"}], None),
    ("unsafe id", "../x", None, None),
    ("empty id", "  ", None, None),
]


def main():
    from canonical_bootstrap import write_inert_config
    from lab_imports import activate
    write_inert_config()
    activate(resource_base="/lab-assets")
    root = tempfile.mkdtemp(prefix="wp9-store-")
    os.environ["EVAL_CITATION_FEEDBACK_PATH"] = os.path.join(root, "fb.jsonl")
    os.environ["GOLD_SET_DIR"] = os.path.join(root, "gold_sets")
    os.environ["ARTIFACT_GOLD_DIR"] = os.path.join(root, "artifact_gold")
    import time as real_time
    from api.db.services import abstain_eval_service as ab
    from api.db.services import artifact_gold_service as ag
    from api.db.services import eval_feedback_service as fb
    from api.db.services import gold_set_service as gs
    fb.time = SimpleNamespace(time=lambda: FROZEN, gmtime=lambda: real_time.gmtime(FROZEN), strftime=real_time.strftime)
    out = {"frozen": FROZEN, "r9": [], "r10": [], "journal_line": [], "gold": [], "write_managed": [], "abstain": []}

    for name, conv, message_id, body in R9_CASES:
        cell = {"name": name, "conv_json": dumps(conv), "message_id": message_id, "body_json": dumps(body)}
        try:
            index = body.get("citation_index")
            if index is not None:
                try:
                    index = int(index)
                except (TypeError, ValueError):
                    raise ValueError("citation_index must be an integer")
            e = fb.build_citation_feedback_entry(conv, message_id=message_id, verdict=str(body.get("verdict") or ""),
                                                 citation_index=index, note=str(body.get("note") or ""),
                                                 figure_label=str(body.get("figure_label") or ""),
                                                 figure_subject=str(body.get("figure_subject") or ""))
            cell["entry_json"] = dumps(e)
        except ValueError as v:
            cell["error"] = str(v)
        except Exception as e:
            cell["exc"] = exc(e, root)
        out["r9"].append(cell)

    for name, body in R10_CASES:
        cell = {"name": name, "body_json": dumps(body)}
        try:
            e = fb.build_direct_feedback_entry(
                question=str(body.get("question") or ""), dataset_id=DS, verdict=str(body.get("verdict") or ""),
                doc_id=str(body.get("doc_id") or ""), doc_name=str(body.get("doc_name") or ""), page=body.get("page"),
                image_id=str(body.get("image_id") or ""), citation_index=body.get("citation_index"),
                answer_excerpt=str(body.get("answer_excerpt") or ""), note=str(body.get("note") or ""),
                figure_label=str(body.get("figure_label") or ""), figure_subject=str(body.get("figure_subject") or ""))
            cell["entry_json"] = dumps(e)
        except ValueError as v:
            cell["error"] = str(v)
        except Exception as e:
            cell["exc"] = exc(e, root)
        out["r10"].append(cell)

    for name, e in (("non-ASCII, float page, big int", {"id": "fb-1", "question": "Ω 督脉 é", "provenance": {
            "citation": {"page": 1.0, "index": 12345678901234567890123, "positions": [[1.5, -0.0]]}, "note": "<&>"}}),
                    ("escapes", {"id": "fb-2", "question": "tab\there \"q\" \\   \x7f"})):
        out["journal_line"].append({"name": name, "entry_json": dumps(e), "line": json.dumps(e, ensure_ascii=False) + "\n"})

    for name, journal, managed in GOLD_CASES:
        for path in (os.environ["EVAL_CITATION_FEEDBACK_PATH"], gs._managed_path(DS)):
            if os.path.exists(path):
                os.unlink(path)
        if journal is not None:
            Path(os.environ["EVAL_CITATION_FEEDBACK_PATH"]).write_text(journal, encoding="utf-8", newline="")
        managed_text = None
        if managed is not None:
            os.makedirs(os.environ["GOLD_SET_DIR"], exist_ok=True)
            managed_text = managed if isinstance(managed, str) else json.dumps(managed)
            Path(gs._managed_path(DS)).write_text(managed_text, encoding="utf-8")
        cell = {"name": name, "journal_text": journal, "managed_text": managed_text}
        try:
            cell["managed_json"] = dumps(gs.read_managed_cases(DS))
            cell["captured_json"] = dumps(gs.captured_cases_for_dataset(DS))
            cell["gold_set_json"] = dumps(gs.get_gold_set(DS))
        except Exception as e:
            cell["exc"] = exc(e, root)
        out["gold"].append(cell)

    for name, cases in WRITE_CASES:
        gs.write_managed_cases(DS, cases)
        written = json.loads(Path(gs._managed_path(DS)).read_text(encoding="utf-8"))
        out["write_managed"].append({"name": name, "cases_json": dumps(cases), "written_json": dumps(written),
                                     "read_json": dumps(gs.read_managed_cases(DS))})

    for name, ds, records, abtest in ABSTAIN_CASES:
        directory = os.environ["ARTIFACT_GOLD_DIR"]
        os.makedirs(directory, exist_ok=True)
        for f in os.listdir(directory):
            os.unlink(os.path.join(directory, f))
        stem = ds.strip()
        for suffix, value in ((".json", records), (".abtest.json", abtest)):
            if value is not None and "/" not in stem and stem:
                text = value if isinstance(value, str) else json.dumps(value)
                Path(directory, stem + suffix).write_text(text, encoding="utf-8")
        cell = {"name": name, "dataset_id": ds,
                "records_text": records if records is None or isinstance(records, str) else json.dumps(records),
                "ab_text": abtest if abtest is None or isinstance(abtest, str) else json.dumps(abtest)}
        for key, call in (("records_json", lambda: ag.read_records(ds)),
                          ("summary_json", lambda: ag.gold_summary(ds)),
                          ("labelled_json", lambda: ag.labelled_records(ds)),
                          ("ab_json", lambda: ab.read_ab_result(ds))):
            try:
                cell[key] = dumps(call())
            except Exception as e:
                cell[key.replace("_json", "_exc")] = exc(e, root)
        out["abstain"].append(cell)
    return out


if __name__ == "__main__":
    os.chdir(SIDECAR)
    result = main()
    sys.stdout.write(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
