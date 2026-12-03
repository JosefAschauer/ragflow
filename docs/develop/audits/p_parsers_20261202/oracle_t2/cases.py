"""P-PARSERS T2 oracle runs O1 to O4b (design 10.4): each run's parser config and chat stub script, ready to run.

    python3 -B cases.py <O1|O2|O3|O4|O4b> [--form long|delimiter] [--chat2-llm-id <composite id>]

prints {"case", "parser_config", "stub", "models_chat2"} as JSON. The same parser config goes to both sides (the lab
document's fork_document_config and the oracle seed's doc and kb parser configs, as oracle_t1/scripts/oraclecase.sh
reads them back from the lab rows); the stub spec brackets one stub run per side (oracle_t1/scripts/stubctl.sh,
labcase.sh). `models_chat2` is true for O2, whose models.json needs the `chat2` block (oracle_run.seed): a second chat model under
the chat block's provider and instance, its id and model name copied from the lab's row.

Replies are matched by content, never by arrival order: each reply's `contains` names one extra's template phrase
(vendor/rag/prompts/keyword_prompt.md, question_prompt.md, meta_data.md) and one page's marker. Every chunk (one per
page, F-FIX) therefore gets its own keyword, question and metadata reply; the metadata replies differ per chunk and
per range (pages 1-12 range A, 13-14 range B).

The fixture (make_t2_pdf.py) is NOT fit yet: see T2_PINS.md, U8, "fixture". No run may start before F-FIX passes on
the fork side of a dry parse.
"""
import argparse
import json
import sys

PAGES = 14
CHUNK_TOKEN_NUM = 32
DELIMITERS = {"long": "\n", "delimiter": "`@@T2@@`"}
KEYWORD_PHRASE = "important keywords/phrases"
QUESTION_PHRASE = "propose the top"
METADATA_PHRASE = "Metadata extraction expert"


def marker(page):
    return "MARKER-P%d-%s" % (page, "A" if page <= 12 else "B")


def keyword_reply(page):
    return "kw-p%d-alpha, kw-p%d-beta, kw-p%d-gamma" % (page, page, page)


def question_reply(page):
    return "What does page %d count?\nWho counted page %d?" % (page, page)


def metadata_reply(page):
    # Differs per chunk (region, tags) and per range (kind); the enum key takes one of its enum values.
    return json.dumps({"region": "region-p%d" % page, "tags": ["tag-p%d" % page, "tag-shared"],
                       "kind": "alpha" if page <= 12 else "beta"})


METADATA_LIST = [  # a metadata list: a closed schema (turn2jsonschema of a list)
    {"key": "region", "description": "The region the page names"},
    {"key": "tags", "description": "Tags of the page"},
    {"key": "kind", "description": "The kind of the page", "enum": ["alpha", "beta"]},
]
METADATA_OPEN = {  # a JSON schema object without additionalProperties false: an open schema (O4b)
    "type": "object",
    "properties": {"region": {"type": "string", "description": "The region the page names"},
                   "tags": {"type": "array", "items": {"type": "string"}, "description": "Tags of the page"},
                   "kind": {"type": "string", "enum": ["alpha", "beta"], "description": "The kind of the page"}},
}
BUILT_IN = [{"key": "update_time", "type": "time"}, {"key": "file_name", "type": "string"}]
# The chunk whose reply fails in O4 and O4b (a page of range A).
FAIL_PAGE = 5


def replies(metadata):
    out = []
    for page in range(1, PAGES + 1):
        out.append({"contains": [KEYWORD_PHRASE, marker(page)], "text": keyword_reply(page)})
        out.append({"contains": [QUESTION_PHRASE, marker(page)], "text": question_reply(page)})
        if metadata:
            out.append({"contains": [METADATA_PHRASE, marker(page)], "text": metadata_reply(page)})
    return out


def reply_index(script, phrase, page):
    return next(i for i, r in enumerate(script) if r["contains"] == [phrase, marker(page)])


def case(name, form="long", chat2_llm_id=None):
    config = {"layout_recognize": "DeepDOC", "chunk_token_num": CHUNK_TOKEN_NUM, "delimiter": DELIMITERS[form],
              "auto_keywords": 3, "auto_questions": 2}
    metadata = name in ("O3", "O4b")
    if name == "O2":
        if not chat2_llm_id:
            raise SystemExit("O2 needs --chat2-llm-id (the second chat model's composite id)")
        config["llm_id"] = chat2_llm_id
    if metadata:
        config.update(enable_metadata=True, built_in_metadata=BUILT_IN,
                      metadata=METADATA_OPEN if name == "O4b" else METADATA_LIST)
    elif name not in ("O1", "O2", "O4"):
        raise SystemExit("case: O1, O2, O3, O4 or O4b")
    script = replies(metadata)
    stub = {"mode": "script", "replies": script, "default": None}
    if name == "O4":
        stub["fail"] = [{"kind": "batch", "reply": reply_index(script, KEYWORD_PHRASE, FAIL_PAGE), "action": "http500"}]
    if name == "O4b":
        stub["fail"] = [{"kind": "batch", "reply": reply_index(script, METADATA_PHRASE, FAIL_PAGE), "action": "http500"}]
    return {"case": name, "parser_config": config, "stub": stub, "models_chat2": name == "O2"}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("case")
    parser.add_argument("--form", default="long", choices=sorted(DELIMITERS))
    parser.add_argument("--chat2-llm-id")
    args = parser.parse_args(argv)
    json.dump(case(args.case, args.form, args.chat2_llm_id), sys.stdout, indent=1, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
