#!/usr/bin/env python3
"""Post-deploy smoke for Go binary 32d0999d (RC-282, RC-344, RC-343), lab only (API 127.0.0.1:13000).

R. One retrieval per test dataset (Psychology, music, TCM): http 200, code 0, chunks > 0.
L. RC-282: a throwaway chat without datasets on lab-chat-stub answers one legacy stream turn; the last answer
   frame says final:true and carries the stub's answer; the frames before it say final:false.
P. RC-343: a throwaway upstream dataset parses a one-line text-layer PDF "pre- and post-hyphen words"; the chunk
   text keeps "pre- and post-" (before the fix: "preand post-").
Throwaways are deleted at the end. Uses the tcm-copy API token (never printed). Usage: smoke.py <out-dir>
"""
import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
STUB_LLM = "lab-chat-stub@chat-stub@OpenAI-API-Compatible"
EMBED = "jinaai/jina-embeddings-v4@default@HuggingFace"
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
log, fails = [], [0]
tag = "smoke1129-" + uuid.uuid4().hex[:8]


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
    log.append(f"{method} {path} {'<file>' if raw is not None else json.dumps(body)[:400]} -> {status} {text[:1500]}")
    try:
        return status, json.loads(text), text
    except ValueError:
        return status, {"raw": text[:400]}, text


def dataset_id(name):
    _, res, _ = call("GET", f"/datasets?name={name}&page_size=10")
    for d in res.get("data") or []:
        if d.get("name") == name:
            return d["id"]
    return None


def one_line_pdf(text):
    """A one-page PDF whose text layer is one Tj run (encoded spaces) in Helvetica 12."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    pdf, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(pdf))
        pdf += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(pdf)
    pdf += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    pdf += b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    pdf += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return pdf


def stub(*args):
    return subprocess.run(["timeout", "30", "docker", "exec", "ragflow-go-chat-stub-chat-stub-1", "/lab-python/bin/python",
                           "-B", "/stub/chat_stub.py", "ctl", *args], capture_output=True, text=True)


# R. retrieval
for name in ("Psychology", "music", "TCM"):
    ds = dataset_id(name)
    t0 = time.time()
    status, res, _ = call("POST", "/retrieval", {"question": "What does this collection cover?", "dataset_ids": [ds]})
    chunks = len((res.get("data") or {}).get("chunks") or [])
    check(f"retrieval {name}", status == 200 and res.get("code") == 0 and chunks > 0,
          f"http {status} code {res.get('code')} chunks {chunks} {time.time() - t0:.1f}s")

# L. RC-282 legacy stream turn on the chat stub
chat = None
answer = "Stub legacy answer."
status, res, _ = call("POST", "/chats", {"name": tag, "llm_id": STUB_LLM, "dataset_ids": [],
                                          "prompt_config": {"system": "You are a test assistant.", "parameters": []}})
chat = (res.get("data") or {}).get("id")
check("stub chat created", res.get("code") == 0 and chat, f"code {res.get('code')} {res.get('message', '')}")
if chat:
    run = tag + "-legacy"
    r = stub("begin", run, json.dumps({"mode": "script", "default": answer}))
    check("stub run begun", r.returncode == 0, r.stderr.strip()[:200])
    status, _, text = call("POST", "/chat/completions", {"chat_id": chat, "question": "Say the line.",
                                                         "stream": True, "legacy": True})
    stub("end", run)
    frames = []
    for part in text.split("\n\n"):
        part = part.strip()
        if part.startswith("data:"):
            try:
                frames.append(json.loads(part[5:]))
            except ValueError:
                pass
    answers = [f["data"] for f in frames if isinstance(f.get("data"), dict)]
    (out / "legacy_frames.json").write_text(json.dumps(frames, ensure_ascii=False, indent=1))
    check("legacy stream answered", status == 200 and len(answers) >= 2, f"http {status} answer frames {len(answers)}")
    if answers:
        last = answers[-1]
        check("closing frame final:true", last.get("final") is True, f"final {last.get('final')!r}")
        check("closing frame carries the answer", answer in (last.get("answer") or ""), repr((last.get("answer") or "")[:80]))
        check("closing frame chat_id", last.get("chat_id") == chat, repr(last.get("chat_id")))
        check("deltas final:false", all(a.get("final") is False for a in answers[:-1]),
              str([a.get("final") for a in answers[:-1]]))

# P. RC-343 throwaway parse through the deployed ingestor
status, res, _ = call("POST", "/datasets?dataset_kind=upstream",
                      {"name": tag, "embedding_model": EMBED, "parse_type": 1, "parser_id": "naive"})
kb = (res.get("data") or {}).get("id")
check("upstream dataset created", res.get("code") == 0 and kb and "fork_parser_config" not in (res.get("data") or {}),
      f"code {res.get('code')} {res.get('message', '')}")
if kb:
    pdf = one_line_pdf("Both pre- and post-hyphen words stay apart.")
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{tag}.pdf\"\r\n"
            f"Content-Type: application/pdf\r\n\r\n").encode() + pdf + f"\r\n--{boundary}--\r\n".encode()
    status, res, _ = call("POST", f"/datasets/{kb}/documents", raw=body, ctype=f"multipart/form-data; boundary={boundary}")
    docs = res.get("data") or []
    doc = docs[0]["id"] if docs else None
    check("pdf uploaded", res.get("code") == 0 and doc, f"code {res.get('code')} {res.get('message', '')}")
    if doc:
        status, res, _ = call("POST", "/documents/ingest", {"doc_ids": [doc], "run": 1})
        check("ingest requested", res.get("code") == 0, f"code {res.get('code')} {res.get('message', '')}")
        run_state, deadline = None, time.time() + 900
        while time.time() < deadline:
            _, res, _ = call("GET", f"/datasets/{kb}/documents?id={doc}")
            items = (res.get("data") or {}).get("docs") or res.get("data") or []
            d = items[0] if isinstance(items, list) and items else {}
            # The Go document list reports ingestion_status (CREATED/SCHEDULED/RUNNING/COMPLETED/...), no `run`.
            run_state = d.get("ingestion_status")
            if run_state not in (None, "CREATED", "SCHEDULED", "RUNNING", "STOPPING"):
                break
            time.sleep(5)
        check("parse done", run_state == "COMPLETED",
              f"ingestion_status {run_state!r} chunks {d.get('chunk_count')} {(d.get('latest_ingestion_event') or {}).get('message')!r}")
        _, res, _ = call("GET", f"/datasets/{kb}/documents/{doc}/chunks?page_size=50")
        chunks = (res.get("data") or {}).get("chunks") or []
        texts = " | ".join(c.get("content", "") for c in chunks)
        (out / "parse_chunks.txt").write_text(texts)
        check("chunk keeps the same-line hyphen", "pre- and post-" in texts, repr(texts[:160]))
    status, res, _ = call("DELETE", "/datasets", {"ids": [kb]})
    check("throwaway dataset deleted", res.get("code") == 0, f"code {res.get('code')}")
if chat:
    status, res, _ = call("DELETE", "/chats", {"ids": [chat]})
    check("throwaway chat deleted", res.get("code") == 0, f"code {res.get('code')} {res.get('message', '')}")

log.append(f"FAILS {fails[0]}")
(out / "smoke.log").write_text("\n".join(log) + "\n")
(out / "result.txt").write_text("\n".join(x for x in log if x.startswith(("PASS", "FAIL"))) + f"\nFAILS {fails[0]}\n")
print("FAILS", fails[0])
sys.exit(1 if fails[0] else 0)
