"""Fork-side oracle of the TOC chunk's id and source row (Gate T, slice T-b).

Runs the vendored `TaskHandler._build_toc` unchanged (only the chat model's resolver and bundle and
the model-calling `run_toc_from_text` are replaced) and prints testdata/toc_cases.json:

* ids: for TOC contents including non-ASCII, an astral character and a lone surrogate title, the
  `content_with_weight` the fork wrote, the JSON literal an HTTP client sends for it (ASCII escapes),
  the doc id and the chunk id the fork computed;
* sorts: for rows with different page_num_int/top_int shapes, which row `docs[-1]` is after the fork's
  stable sort (its marker), or the exception the sort raised.

Go's TOCChunkID and the gateway's source-row choice are pinned against that file. Run in the lab image:
    docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000 \
      --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar \
      --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B harness/gen_toc_cases.py
"""
import asyncio
import contextlib
import json
import sys
from types import SimpleNamespace

sys.path.insert(0, "/sidecar")
import canonical_bootstrap as b  # noqa: E402

b.isolate("index")
modules = b.load_index_modules()
task_handler = modules["task_handler"]


class Bundle(contextlib.AbstractContextManager):
    def __init__(self, *args, **kwargs):
        pass

    def __exit__(self, *exc):
        return False


def build(docs, toc, doc_ctx=None):
    """_build_toc over docs with the model replaced by `toc` (the list run_toc_from_text returns)."""
    async def run_toc_from_text(chunks, chat_mdl, callback=None):
        return [dict(item) for item in toc]

    task_handler.resolve_model_config = lambda *args: {}
    task_handler.LLMBundle = Bundle
    task_handler.run_toc_from_text = run_toc_from_text
    ctx = SimpleNamespace(tenant_id="tenant", llm_id="chat@d@F", language="English")
    return task_handler.TaskHandler._build_toc(ctx, docs, lambda **kwargs: None)


def row(index, doc_id="doc", **keys):
    return dict(id="%016x" % (0xABC000 + index), doc_id=doc_id, kb_id="kb", content_with_weight="text %d" % index,
                marker=index, **keys)


def id_cases():
    titles = {
        "ascii": ["Introduction", "Methods"],
        "cjk": ["第一章 绪论", "第二章 方法"],
        "accents": ["Café été", "Café"],
        "astral": ["Chapter \U0001F600 one"],
        "lone surrogate": ["Broken \ud800 title"],
        "lone low surrogate": ["Broken \udfff title"],
        "surrogate pair spelled as two escapes": ["Pair 😀"],
        "quotes and backslashes": ['He said "hi" \\ and left', "tab\there", "line\nbreak"],
        "slash and control": ["a/b", "\u0001ctl", "\u007f"],
        "empty-looking": [" "],
    }
    cases = []
    for name, names in titles.items():
        for doc_id in ("doc", "b30afb8817bd11f192c52fc662030096"):
            docs = [row(i, doc_id) for i in range(3)]
            toc = [{"level": "1", "title": title, "chunk_id": str(i % 3)} for i, title in enumerate(names)]
            chunk = build(docs, toc)
            content = chunk["content_with_weight"]
            cases.append(dict(name=name, doc_id=doc_id, wire=json.dumps(content), id=chunk["id"],
                              entries=json.loads(content), chunk_ids=[d["id"] for d in docs]))
    return cases


SORTS = {
    "lists in order": [dict(page_num_int=[1], top_int=[10]), dict(page_num_int=[1], top_int=[20]), dict(page_num_int=[2], top_int=[5])],
    "lists reversed": [dict(page_num_int=[2], top_int=[5]), dict(page_num_int=[1], top_int=[20]), dict(page_num_int=[1], top_int=[10])],
    "max in the middle": [dict(page_num_int=[1], top_int=[10]), dict(page_num_int=[9], top_int=[1]), dict(page_num_int=[2], top_int=[50])],
    "equal keys keep canonical order": [dict(page_num_int=[3], top_int=[7]), dict(page_num_int=[3], top_int=[7]), dict(page_num_int=[1], top_int=[9])],
    "tie on page, top decides": [dict(page_num_int=[4], top_int=[30]), dict(page_num_int=[4], top_int=[31]), dict(page_num_int=[4], top_int=[29])],
    "all keys missing": [dict(), dict(), dict()],
    "missing page only": [dict(top_int=[5]), dict(top_int=[9]), dict(top_int=[7])],
    "missing top only": [dict(page_num_int=[2]), dict(page_num_int=[2]), dict(page_num_int=[1])],
    "scalars": [dict(page_num_int=2, top_int=3), dict(page_num_int=1, top_int=8), dict(page_num_int=2, top_int=4)],
    "mixed list and scalar": [dict(page_num_int=[2], top_int=3), dict(page_num_int=2, top_int=[4]), dict(page_num_int=[1], top_int=9)],
    "first entry only": [dict(page_num_int=[1, 99], top_int=[5, 99]), dict(page_num_int=[2, 0], top_int=[1, 0]), dict(page_num_int=[1, 500], top_int=[6])],
    "floats and ints": [dict(page_num_int=[1], top_int=[72.5]), dict(page_num_int=[1], top_int=[72]), dict(page_num_int=[1], top_int=[72.25])],
    "equal int and float": [dict(page_num_int=[1], top_int=[72.0]), dict(page_num_int=[1], top_int=[72]), dict(page_num_int=[0], top_int=[99])],
    "negative and zero": [dict(page_num_int=[-1], top_int=[0]), dict(page_num_int=[0], top_int=[-5]), dict(page_num_int=[0], top_int=[-6])],
    "huge integers": [dict(page_num_int=[10 ** 30], top_int=[1]), dict(page_num_int=[10 ** 30 + 1], top_int=[0]), dict(page_num_int=[10 ** 29], top_int=[9])],
    "booleans": [dict(page_num_int=[True], top_int=[False]), dict(page_num_int=[1], top_int=[1]), dict(page_num_int=[False], top_int=[True])],
    "single row": [dict(page_num_int=[5], top_int=[5])],
    "single row, empty page list": [dict(page_num_int=[], top_int=[5])],
    "empty page list among many": [dict(page_num_int=[1], top_int=[5]), dict(page_num_int=[], top_int=[5]), dict(page_num_int=[2], top_int=[5])],
    "empty top list among many": [dict(page_num_int=[1], top_int=[5]), dict(page_num_int=[1], top_int=[]), dict(page_num_int=[2], top_int=[5])],
    "empty list on the maximum row": [dict(page_num_int=[1], top_int=[5]), dict(page_num_int=[9], top_int=[]), dict(page_num_int=[2], top_int=[5])],
    "null page, one row": [dict(page_num_int=None, top_int=[5])],
    "null page, several rows": [dict(page_num_int=None, top_int=[5]), dict(page_num_int=[1], top_int=[5])],
    "string pages": [dict(page_num_int=["2"], top_int=[1]), dict(page_num_int=["10"], top_int=[1]), dict(page_num_int=["1"], top_int=[1])],
    "nested list": [dict(page_num_int=[[1]], top_int=[5]), dict(page_num_int=[[2]], top_int=[5])],
}

# Sort shapes where the fork succeeds but Go does not model the comparison (non-numeric keys): Go has
# no source row and refuses a TOC point, which fails closed.
GO_REFUSES = {"null page, one row", "string pages", "nested list"}


def sort_cases():
    cases = []
    for name, keys in SORTS.items():
        docs = [row(i, **k) for i, k in enumerate(keys)]
        rows = json.loads(json.dumps(docs))
        try:
            chunk = build(docs, [{"level": "1", "title": "T", "chunk_id": "0"}])
            outcome = {"marker": chunk["marker"]}
        except BaseException as error:  # the fork's own failure of the sort
            outcome = {"error": type(error).__name__}
        cases.append(dict(name=name, rows=rows, fork=outcome, go_refuses=name in GO_REFUSES))
    return cases


if __name__ == "__main__":
    print(json.dumps(dict(ids=id_cases(), sorts=sort_cases()), indent=1, ensure_ascii=True, sort_keys=True))
