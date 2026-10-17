"""Fork-side oracle of the TOC chunk's id (Gate T, slice T-b).

Runs the vendored `TaskHandler._build_toc` unchanged (only the chat model's resolver and bundle and
the model-calling `run_toc_from_text` are replaced) and prints testdata/toc_cases.json:

* ids: for TOC contents including non-ASCII, an astral character and a lone surrogate title, the
  `content_with_weight` the fork wrote, the JSON literal an HTTP client sends for it (ASCII escapes),
  the doc id and the chunk id the fork computed.

Go's TOCChunkID is pinned against that file. (The gateway does not repeat the fork's sort: it bounds the TOC
point to the attempt's own canonical rows, and the fork's choice of row is proven by the recorded replay.) Run in the lab image:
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


def row(index, doc_id="doc"):
    # An embedded chunk: the TOC row copies the last chunk carrying a dense vector (PB-3 remedy B, Q3).
    return dict(id="%016x" % (0xABC000 + index), doc_id=doc_id, kb_id="kb", content_with_weight="text %d" % index,
                marker=index, q_4_vec=[0.0] * 4)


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


if __name__ == "__main__":
    print(json.dumps(dict(ids=id_cases()), indent=1, ensure_ascii=True, sort_keys=True))
