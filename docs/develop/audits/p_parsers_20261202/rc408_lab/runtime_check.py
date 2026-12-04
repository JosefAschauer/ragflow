#!/usr/bin/env python3
"""RC-408 runtime check (lab only, API 127.0.0.1:13000): parse one text-layer PDF whose Latin, Han and Thai paragraphs
each wrap over several lines, on two throwaway datasets, and read back the chunk text.

- fork: a plain create (fork profile, DeepDOC, vision off, extras off, chat model = the lab stub) → the vendored
  sidecar writers (`_chars_text` line join, `_naive_vertical_merge`).
- upstream: `?dataset_kind=upstream`, parser naive → the Go writer (`mergeTwoBoxes` / `wrapSeparator`).
Expected (fork invariant 297): a Latin wrap joins with one space, a Han or Thai wrap with none.
Usage: runtime_check.py <fixture.pdf> <out-dir>. Uses the tcm-copy API token (never printed). Throwaways are deleted.
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
EMBED = "jinaai/jina-embeddings-v4@default@HuggingFace"
# Each wrap of the fixture (pdfplumber lines) as (left end, right start, separator invariant 297 requires).
WRAPS = {
    "Latin": [("fox", "jumps", " "), ("lazy", "dog", " "), ("patient", "gardener", " "), ("waters", "every", " "),
              ("bed", "along", " "), ("northern", "wall", " ")],
    "Han": [("北", "墙", ""), ("阳", "光", ""), ("鸟", "儿", ""), ("里", "充", "")],
    "Thai": [("ทุกแ", "ปลง", ""), ("ก่อนพ", "ระ", ""), ("เพลงบ", "นกิ่ง", "")],
}
# Thai above/below vowels, MAI HAN-AKAT and tone marks (Mn): U+0E31, U+0E34-U+0E3A, U+0E47-U+0E4E.
THAI_MARKS = re.compile("[ัิ-ฺ็-๎]")
pdf_path, out = Path(sys.argv[1]), Path(sys.argv[2])
THAI = json.loads((pdf_path.parent / "expected.json").read_text())["Thai"]
# A fixture that ships its own wrap points (`wraps.json` beside it, e.g. `runtime2/`) replaces the fixture-1 table.
if (pdf_path.parent / "wraps.json").exists():
    WRAPS = {k: [tuple(w) for w in v] for k, v in json.loads((pdf_path.parent / "wraps.json").read_text()).items()}
out.mkdir(parents=True, exist_ok=True)
log, fails = [], [0]
tag = "rc408rt-" + uuid.uuid4().hex[:8]


def check(name, ok, detail=""):
    fails[0] += 0 if ok else 1
    line = f"{'PASS' if ok else 'FAIL'} {name} {detail}"
    print(line, flush=True)
    log.append(line)


def call(method, path, body=None, raw=None, ctype="application/json", timeout=300):
    data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Authorization": "Bearer " + TOKEN, "Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text, status = resp.read().decode("utf-8", "replace"), resp.status
    except urllib.error.HTTPError as err:
        text, status = err.read().decode("utf-8", "replace"), err.code
    log.append(f"{method} {path} {'<file>' if raw is not None else json.dumps(body, ensure_ascii=False)[:300]} "
               f"-> {status} {text[:1500]}")
    try:
        return status, json.loads(text), text
    except ValueError:
        return status, {"raw": text[:400]}, text


def run(kind, query, body):
    name = f"{tag}-{kind}"
    _, res, _ = call("POST", "/datasets" + query, dict(body, name=name))
    data = res.get("data") or {}
    kb = data.get("id")
    check(f"{kind} dataset created", res.get("code") == 0 and kb and (("fork_parser_config" in data) == (kind == "fork")),
          f"code {res.get('code')} {res.get('message', '')}")
    if not kb:
        return
    try:
        if kind == "fork":
            fpc = data["fork_parser_config"]
            check("fork settings: DeepDOC, vision off, no extras",
                  fpc.get("layout_recognize") == "DeepDOC" and fpc.get("enable_vision_rag") is False
                  and not fpc.get("auto_keywords") and not fpc.get("auto_questions") and not fpc.get("toc_extraction"),
                  json.dumps({k: fpc.get(k) for k in ("layout_recognize", "enable_vision_rag", "auto_keywords",
                                                       "auto_questions", "toc_extraction", "llm_id")}))
        boundary = uuid.uuid4().hex
        payload = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}.pdf\"\r\n"
                   f"Content-Type: application/pdf\r\n\r\n").encode() + pdf_path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        _, res, _ = call("POST", f"/datasets/{kb}/documents", raw=payload, ctype=f"multipart/form-data; boundary={boundary}")
        docs = res.get("data") or []
        doc = docs[0]["id"] if docs else None
        check(f"{kind} pdf uploaded", res.get("code") == 0 and doc, f"code {res.get('code')} {res.get('message', '')}")
        if not doc:
            return
        _, res, _ = call("POST", "/documents/ingest", {"doc_ids": [doc], "run": 1})
        check(f"{kind} ingest requested", res.get("code") == 0, f"code {res.get('code')} {res.get('message', '')}")
        state, d, deadline = None, {}, time.time() + 1200
        while time.time() < deadline:
            _, res, _ = call("GET", f"/datasets/{kb}/documents?id={doc}")
            items = (res.get("data") or {}).get("docs") or res.get("data") or []
            d = items[0] if isinstance(items, list) and items else {}
            state = d.get("ingestion_status")
            if state not in (None, "CREATED", "SCHEDULED", "RUNNING", "STOPPING"):
                break
            time.sleep(5)
        check(f"{kind} parse done", state == "COMPLETED",
              f"ingestion_status {state!r} chunks {d.get('chunk_count')} "
              f"{(d.get('latest_ingestion_event') or {}).get('message')!r}")
        if kind == "fork":
            # The Go chunk list refuses fork datasets by name ("fork datasets are retrieved through POST
            # /api/v1/retrieval"), so the fork side reads its chunks back through retrieval.
            _, res, _ = call("POST", "/retrieval", {"question": "gardener flower bed northern wall", "dataset_ids": [kb],
                                                    "document_ids": [doc], "similarity_threshold": 0.0,
                                                    "vector_similarity_weight": 0.3, "top_k": 64, "page_size": 30})
            chunks = [c for c in (res.get("data") or {}).get("chunks") or [] if c.get("document_id") == doc]
        else:
            _, res, _ = call("GET", f"/datasets/{kb}/documents/{doc}/chunks?page_size=100")
            chunks = (res.get("data") or {}).get("chunks") or []
        texts = [c.get("content", "") for c in chunks]
        (out / f"chunks_{kind}.json").write_text(json.dumps(texts, ensure_ascii=False, indent=1))
        check(f"{kind} chunks read back", len(texts) == int(d.get("chunk_count") or 0) and texts,
              f"{len(texts)} read, chunk_count {d.get('chunk_count')}")
        joined = "\n".join(texts)
        # Thai combining marks are matched apart from the separator: the wrap check strips them on both sides, and
        # their survival is reported on its own line (an INFO observation, not part of the RC-408 verdict).
        bare = THAI_MARKS.sub("", joined)
        for script, wraps in WRAPS.items():
            for left, right, sep in wraps:
                left, right = THAI_MARKS.sub("", left), THAI_MARKS.sub("", right)
                # Exactly one match: a pair that also occurs away from the wrap could pass on the wrong occurrence.
                found = re.findall(re.escape(left) + r"(\s*)" + re.escape(right), bare)
                got = found[0] if len(found) == 1 else None
                check(f"{kind} {script} wrap {left}|{right}", got == sep,
                      f"separator {got!r}, required {sep!r}, matches {len(found)}")
        expected = len(THAI_MARKS.findall(THAI))
        line = (f"INFO {kind} Thai combining marks kept: {len(THAI_MARKS.findall(joined))} of {expected}; "
                f"source paragraph verbatim: {THAI in joined}")
        print(line, flush=True)
        log.append(line)
    finally:
        _, res, _ = call("DELETE", "/datasets", {"ids": [kb]})
        check(f"{kind} throwaway dataset deleted", res.get("code") == 0, f"code {res.get('code')}")


run("fork", "", {"embedding_model": EMBED})
run("upstream", "?dataset_kind=upstream", {"embedding_model": EMBED, "parse_type": 1, "parser_id": "naive"})
log.append(f"FAILS {fails[0]}")
(out / "runtime_check_log.txt").write_text("\n".join(log) + "\n")
(out / "result.txt").write_text("\n".join(x for x in log if x.startswith(("PASS", "FAIL"))) + f"\nFAILS {fails[0]}\n")
print("FAILS", fails[0])
sys.exit(1 if fails[0] else 0)
