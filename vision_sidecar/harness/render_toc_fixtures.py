"""Gate T: render the chat stub's fixtures for one document from its recorded canonical chunks.

The vendored fork's own TOC builders produce the requests: `run_toc_from_text` (split_chunks, the
TOC_FROM_TEXT prompts, the title filter, assign_toc_levels) runs over the chunks' `content_with_weight`
(sorted by page and top as TaskHandler._build_toc sorts them) with a stand-in chat model whose only job is to
turn (system, history, gen_conf) into the request body the fork's OpenAI client sends (`body_for`) and to
answer it with chat_stub.answer_for. Each scenario (a set of failure rules) is rendered separately, because a
failed batch changes the levels request; the fixture file is the union with the scenario names.

    render_toc_fixtures.py --recording <export dir or recording.json>      # the FIXTURES:<json> line is the result
        [--model lab-chat-stub] [--max-tokens 32768] [--shape toc_prod_o1_shape.json]
        [--scenario happy] [--scenario 'batch500:3'] [--scenario all500] [--scenario levels_error]
        [--harvest <run>.harvest.json]     # assert every harvested request hash is rendered with the same answer

Scenarios: happy; batch500:<first chunk> (that batch fails); all500 (every batch fails); levels_error (the levels
call answers `**ERROR**` text: the same requests as happy). A failed request answers with error text in the
renderer: the fork's real client returns "**ERROR**: ..." after its retries, which parses to nothing useful, so
the downstream requests are the same.
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, "/sidecar/harness")
sys.path.insert(0, "/sidecar")
import chat_stub  # noqa: E402

for key, value in dict(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HOME="/lab-hf", HOME="/tmp", TMPDIR="/tmp",
                       NLTK_DATA="/lab-assets/nltk_data:/lab-assets/ragflow_deps/nltk_data", DB_TYPE="mysql",
                       LITELLM_LOCAL_MODEL_COST_MAP="True", PYTHONDONTWRITEBYTECODE="1", CUDA_VISIBLE_DEVICES="", DEVICE="cpu").items():
    os.environ.setdefault(key, value)


def body_for(model, system, history, gen_conf):
    """The request body of the fork's OpenAI-compatible chat client for gen_json's call, as observed in the
    recorded run (messages, model, temperature, top_p); --harvest proves it."""
    return {"messages": [{"role": "system", "content": system}] + list(history), "model": model,
            "temperature": gen_conf["temperature"], "top_p": gen_conf["top_p"]}


class StandIn:
    def __init__(self, model, max_tokens, shape, rules):
        self.llm_name, self.max_length = model, max_tokens
        self.shape, self.rules = shape, rules
        self.entries = {}

    async def async_chat(self, system, history, gen_conf=None, **_):
        body = body_for(self.llm_name, system, history, gen_conf)
        key = chat_stub.request_hash(body)
        kind = chat_stub.kind_of(body)
        first = min(chat_stub.batch_chunks(body)) if kind == "batch" else None
        answer = chat_stub.answer_for(body, self.shape)
        self.entries[key] = {"kind": kind, "first_chunk": first, "answer": answer}
        for rule in self.rules:
            if rule["kind"] == kind and rule.get("first_chunk") in (None, first):
                return chat_stub.ERROR_TEXT
        return answer


def rules_of(scenario):
    if scenario == "happy":
        return []
    if scenario == "all500":
        return [{"kind": "batch", "action": "http500"}]
    if scenario == "levels_error":
        return [{"kind": "levels", "action": "error_text"}]
    if scenario.startswith("batch500:"):
        return [{"kind": "batch", "first_chunk": int(scenario.split(":", 1)[1]), "action": "http500"}]
    raise SystemExit("unknown scenario " + scenario)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--recording", required=True)
    parser.add_argument("--model", default="lab-chat-stub")
    parser.add_argument("--max-tokens", type=int, default=32768)
    parser.add_argument("--shape", default="/toc/toc_fixtures/toc_prod_o1_shape.json")
    parser.add_argument("--scenario", action="append")
    parser.add_argument("--harvest")
    parser.add_argument("--range", type=int, help="render only this range of the recording (default: every range)")
    args = parser.parse_args()
    path = Path(args.recording)
    path = path / "recording.json" if path.is_dir() else path
    recording = json.loads(path.read_text(encoding="utf-8"))
    shape = chat_stub.Shape(json.loads(Path(args.shape).read_text(encoding="utf-8"))["entries"])
    # Every file is read before the sidecar's bootstrap closes the file system (its audit hook denies later reads
    # and writes); the result goes to stdout.
    harvested = json.loads(Path(args.harvest).read_text(encoding="utf-8")) if args.harvest else None

    # The fork modules exactly as index mode loads them (the sidecar's own bootstrap, no stores, no network).
    import canonical_bootstrap as bootstrap
    bootstrap.isolate("index")
    bootstrap.load_index_modules()
    from rag.prompts.generator import run_toc_from_text

    entries, per_scenario = {}, {}
    for scenario in args.scenario or ["happy"]:
        rules = rules_of(scenario)
        mine = {}
        for index, rng in enumerate(recording["ranges"]):
            if args.range is not None and index != args.range:
                continue
            # TaskHandler._build_toc: sorted by (page_num_int[0], top_int[0]), stable; the content is content_with_weight.
            docs = sorted(rng["chunks"], key=lambda d: (
                d.get("page_num_int", 0)[0] if isinstance(d.get("page_num_int", 0), list) else d.get("page_num_int", 0),
                d.get("top_int", 0)[0] if isinstance(d.get("top_int", 0), list) else d.get("top_int", 0)))
            stand_in = StandIn(args.model, args.max_tokens, shape, rules)
            import rag.graphrag.utils as graphrag_utils
            graphrag_utils.get_llm_cache = lambda *a, **k: None
            graphrag_utils.set_llm_cache = lambda *a, **k: None
            toc = asyncio.run(run_toc_from_text([d["content_with_weight"] for d in docs], stand_in, lambda **k: None))
            mine.update(stand_in.entries)
            per_scenario.setdefault(scenario, []).append({"range": index, "requests": len(stand_in.entries), "toc_entries": len(toc)})
        for key, entry in mine.items():
            if key in entries and entries[key] != entry:
                raise SystemExit("two scenarios disagree on request %s" % key)
        entries.update(mine)
    result = {"schema": "gate-t-chat-stub-fixtures/1", "recording": str(path), "model": args.model, "max_tokens": args.max_tokens,
              "scenarios": per_scenario, "entries": entries}
    if args.harvest:
        missing = sorted(set(harvested) - set(entries))
        different = sorted(k for k in harvested if k in entries and harvested[k]["answer"] != entries[k]["answer"])
        result["harvest_check"] = {"harvested": len(harvested), "rendered": len(entries), "missing_from_render": missing, "answer_differs": different}
        if missing or different:
            print(json.dumps(result["harvest_check"], indent=1))
            raise SystemExit("rendered fixtures do not cover the harvested requests")
    sys.stdout.write("FIXTURES:" + json.dumps(result, sort_keys=True, ensure_ascii=False) + "\n")
    print(json.dumps({"scenarios": per_scenario, "entries": len(entries), "harvest_check": result.get("harvest_check")}, indent=1))


if __name__ == "__main__":
    main()
