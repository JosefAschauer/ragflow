#!/usr/bin/env python3
"""RC-353 acceptance probe v2, lab only (API 127.0.0.1:13000). Design r3 "Acceptance".

T. Ask over TCM (fork-profile, token term): pass 1 (stub reply "x") records the final's reference chunks; the stub
   reply becomes a long sentence of the first kept chunk that is unique among the kept chunks; pass 2 (same
   question) must carry [ID:n] with reference chunk n containing the sentence and doc_aggs naming its document.
U. Upstream-kind throwaway dataset (?dataset_kind=upstream, one small txt, real parse + encode): the same two-pass
   Ask, then one stub chat turn on a throwaway chat over that dataset with the same sentence check.
Throwaways (search apps, chat, dataset) are deleted. Uses the tcm-copy API token (never printed).
Usage: probe2.py <out-dir>
"""
import json, re, subprocess, sys, time, uuid
import urllib.error, urllib.request
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
STUB_LLM = "lab-chat-stub@chat-stub@OpenAI-API-Compatible"
EMBED = "jinaai/jina-embeddings-v4@default@HuggingFace"
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
tag = "rc353p2-" + uuid.uuid4().hex[:8]
log, fails = [], [0]
DOC = """Lantern tortoises migrate across the Velmora salt flats every autumn in long single-file columns.
The copper bell of the Ostrava observatory was recast in 1872 after a lightning strike split its rim.
Glassblowers in the river town of Kesh cool their finished bowls slowly in banks of warm volcanic sand.
Orchard keepers in the Tamsin valley graft pear branches onto quince roots to keep the trees small.
"""


def call(method, path, body=None, raw=None, ctype="application/json", timeout=300):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            text, status = r.read().decode("utf-8", "replace"), r.status
    except urllib.error.HTTPError as e:
        text, status = e.read().decode("utf-8", "replace"), e.code
    log.append(f"{method} {path} {'<file>' if raw is not None else json.dumps(body)[:300]} -> {status} {text[:3000]}")
    try:
        return status, json.loads(text), text
    except ValueError:
        return status, {}, text


def say(line):
    print(line, flush=True); log.append(line)


def check(name, ok, detail=""):
    fails[0] += 0 if ok else 1
    say(f"{'PASS' if ok else 'FAIL'} {name} {detail}")


def stub(*a):
    return subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-chat-stub-chat-stub-1", "/lab-python/bin/python",
                           "-B", "/stub/chat_stub.py", "ctl", *a], capture_output=True, text=True)


def with_stub(run, reply, fn):
    r = stub("begin", run, json.dumps({"mode": "script", "default": reply}))
    check(f"stub {run} begun", r.returncode == 0, r.stderr.strip()[:200])
    try:
        return fn()
    finally:
        stub("end", run)


def sse(text):
    frames = []
    for part in text.split("\n\n"):
        part = part.strip()
        if part.startswith("data:"):
            try: frames.append(json.loads(part[5:]))
            except ValueError: pass
    return frames


def final_of(frames):
    finals = [f["data"] for f in frames if isinstance(f.get("data"), dict) and f["data"].get("final") is True]
    return finals[-1] if finals else None


def ref_chunks(final):
    ref = (final or {}).get("reference") or {}
    return ref.get("chunks") or [], ref.get("doc_aggs") or []


def page_texts(kb_id, question, chunks):
    """Page text of each kept chunk, from /retrieval by chunk id (the reference's content is the cited text)."""
    _, res, _ = call("POST", "/retrieval", {"question": question, "dataset_ids": [kb_id], "page_size": 100})
    by_id = {c.get("id"): c.get("content") or "" for c in ((res.get("data") or {}).get("chunks") or [])}
    return [by_id.get(c.get("id")) or c.get("content") or "" for c in chunks]


def pick_sentence(texts):
    texts = [re.sub(r" {2,}", " ", t) for t in texts]
    for i, t in enumerate(texts):
        for s in re.split(r"(?<=[.!?。])\s+|\n+", t):
            s = s.strip()
            if 60 <= len(s) <= 300 and "[" not in s and sum(s in o for o in texts) == 1:
                return i, s
    return None, None


def check_cited(name, final, sentence, chunk_id):
    ans = (final or {}).get("answer") or ""
    chunks, aggs = ref_chunks(final)
    say(f"{name} answer {ans!r}")
    ids = [int(m) for m in re.findall(r"\[ID:(\d+)\]", ans)]
    check(f"{name} has [ID:n]", bool(ids), str(ids))
    hit = [n for n in ids if n < len(chunks) and chunks[n].get("id") == chunk_id]
    check(f"{name} a marker indexes the quoted chunk", bool(hit), f"ids {ids} chunks {len(chunks)}")
    if hit:
        doc = chunks[hit[0]].get("document_id") or chunks[hit[0]].get("doc_id")
        check(f"{name} doc_aggs names the cited doc", any(a.get("doc_id") == doc for a in aggs),
              f"doc {doc} aggs {[a.get('doc_id') for a in aggs]}")


def ask_case(name, kb_id, question):
    _, res, _ = call("POST", "/searches", {"name": f"{tag}-{name}", "description": "RC-353 probe2 throwaway"})
    search = (res.get("data") or {}).get("search_id") or (res.get("data") or {}).get("id")
    check(f"{name} search app created", bool(search), str(res.get("code")))
    if not search:
        return
    try:
        _, res, _ = call("PUT", f"/searches/{search}", {"name": f"{tag}-{name}",
                                                        "search_config": {"kb_ids": [kb_id], "chat_id": STUB_LLM}})
        check(f"{name} search app configured", res.get("code") == 0, str(res.get("code")))
        ask = lambda: call("POST", f"/searches/{search}/completions", {"question": question})
        _, _, text = with_stub(f"{tag}-{name}-p1", "x", ask)
        f1 = final_of(sse(text))
        (out / f"{name}_pass1.json").write_text(json.dumps(sse(text), ensure_ascii=False, indent=1))
        chunks, _ = ref_chunks(f1)
        i, sentence = pick_sentence(page_texts(kb_id, question, chunks))
        check(f"{name} pass 1 kept chunks with a unique sentence", sentence is not None, f"chunks {len(chunks)} pick {i}")
        if sentence is None:
            return None
        say(f"{name} quoting kept chunk {i}: {sentence!r}")
        _, _, text = with_stub(f"{tag}-{name}-p2", sentence, ask)
        (out / f"{name}_pass2.json").write_text(json.dumps(sse(text), ensure_ascii=False, indent=1))
        check_cited(f"{name} ask", final_of(sse(text)), sentence, chunks[i].get("id"))
        return sentence, chunks[i].get("id")
    finally:
        _, res, _ = call("DELETE", f"/searches/{search}")
        check(f"{name} search app deleted", res.get("code") == 0, str(res.get("code")))


# T. TCM
_, res, _ = call("GET", "/datasets?name=TCM&page_size=10")
tcm = next(d["id"] for d in res["data"] if d["name"] == "TCM")
ask_case("tcm", tcm, "How did a plague affect the family of the physician who lived in Henan province?")

# U. upstream-kind throwaway dataset
_, res, _ = call("POST", "/datasets?dataset_kind=upstream", {"name": tag, "embedding_model": EMBED,
                                                             "parse_type": 1, "parser_id": "naive",
                                                             "parser_config": {"chunk_token_size": 24}})
ds = (res.get("data") or {}).get("id")
check("upstream dataset created", bool(ds) and "fork_parser_config" not in (res.get("data") or {}), str(res.get("code")))
chat = None
try:
    if ds:
        boundary = uuid.uuid4().hex
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{tag}.txt\"\r\n"
                f"Content-Type: text/plain\r\n\r\n{DOC}\r\n--{boundary}--\r\n").encode()
        _, res, _ = call("POST", f"/datasets/{ds}/documents", raw=body, ctype=f"multipart/form-data; boundary={boundary}")
        docs = res.get("data") or []
        doc = docs[0]["id"] if docs else None
        check("upstream doc uploaded", bool(doc), str(res.get("code")))
        _, res, _ = call("POST", f"/datasets/{ds}/chunks", {"document_ids": [doc]})
        check("upstream parse started", res.get("code") == 0, str(res.get("code")))
        run = None
        for _ in range(60):
            time.sleep(5)
            _, res, _ = call("GET", f"/datasets/{ds}/documents?id={doc}")
            d = ((res.get("data") or {}).get("docs") or [{}])[0]
            run = d.get("ingestion_status") or d.get("run")
            if run in ("COMPLETED", "DONE", "FAILED", "FAIL", "CANCEL", "CANCELED"):
                break
        check("upstream parse done", run in ("COMPLETED", "DONE"), f"run {run} chunks {d.get('chunk_count')}")
        if run in ("COMPLETED", "DONE"):
            sentence, chunk_id = ask_case("upstream", ds, "Where do lantern tortoises migrate every autumn?") or (None, None)
            if sentence:
                _, res, _ = call("POST", "/chats", {"name": tag, "llm_id": STUB_LLM, "dataset_ids": [ds],
                                                     "prompt_config": {"system": "You are a test assistant. {knowledge}",
                                                                       "parameters": [{"key": "knowledge", "optional": False}]}})
                chat = (res.get("data") or {}).get("id")
                check("upstream chat created", bool(chat), f"{res.get('code')} {res.get('message', '')}")
                if chat:
                    _, _, text = with_stub(f"{tag}-chat", sentence, lambda: call(
                        "POST", "/chat/completions", {"chat_id": chat, "question": "Where do lantern tortoises migrate every autumn?",
                                                      "stream": True}))
                    frames = sse(text)
                    (out / "upstream_chat.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
                    datas = [f["data"] if isinstance(f.get("data"), dict) else f for f in frames]
                    finals = [x for x in datas if x.get("final") is True]
                    check_cited("upstream chat", finals[-1] if finals else None, sentence, chunk_id)
finally:
    if chat:
        _, res, _ = call("DELETE", "/chats", {"ids": [chat]})
        check("throwaway chat deleted", res.get("code") == 0, str(res.get("code")))
    if ds:
        _, res, _ = call("DELETE", "/datasets", {"ids": [ds]})
        check("throwaway dataset deleted", res.get("code") == 0, str(res.get("code")))

log.append(f"FAILS {fails[0]}")
(out / "probe2.log").write_text("\n".join(log) + "\n")
(out / "result.txt").write_text("\n".join(x for x in log if x.startswith(("PASS", "FAIL"))) + f"\nFAILS {fails[0]}\n")
print("FAILS", fails[0])
sys.exit(1 if fails[0] else 0)
