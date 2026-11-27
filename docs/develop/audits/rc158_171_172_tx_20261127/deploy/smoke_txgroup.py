"""Live lab smoke after the RC-158/171/172 deploy (design U1-U3), on throwaway rows only.

  R. Retrieval 3/3: Psychology, music, TCM answer http 200, code 0, chunks > 0.
  1. RC-158: a throwaway folder with one uploaded text file; two commits modify it; the second commit's parent is the
     first, its create_time is above the first's, and its tree still names the file.
  2. RC-171: the file is linked to a throwaway dataset (the link runs after the answer; polled), then the file is
     deleted: code 0, the file is gone, the dataset's document from it is gone.
  3. RC-172: the throwaway dataset is deleted: code 0, it no longer lists.
  C. Cleanup: the folder (and its commit history) is deleted.

Usage: python3 -I smoke_txgroup.py <outdir>
Uses the tcm-copy API token (never printed). Lab only: API 127.0.0.1:13000.
"""
import json
import sys
import time
import urllib.request
import uuid
from pathlib import Path

API = "http://127.0.0.1:13000/api/v1"
TOKEN = Path("/home/jo/rf/config_go/secrets/identity/tcm-copy-api-token").read_text().strip()
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
log, fails = [], [0]
tag = "txsmoke-" + uuid.uuid4().hex[:8]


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
    log.append(f"{method} {path} {'<file>' if raw is not None else json.dumps(body)[:400]} -> {status} {text[:800]}")
    try:
        return status, json.loads(text)
    except ValueError:
        return status, {"raw": text[:400]}


def upload(parent_id, name, content):
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"parent_id\"\r\n\r\n{parent_id}\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
            f"Content-Type: text/plain\r\n\r\n{content}\r\n--{boundary}--\r\n").encode()
    return call("POST", "/files", raw=body, ctype=f"multipart/form-data; boundary={boundary}")


def dataset_id(name):
    _, res = call("GET", f"/datasets?name={name}&page_size=10")
    for ds in res.get("data") or []:
        if ds.get("name") == name:
            return ds["id"]
    return None


# R. retrieval
for name in ("Psychology", "music", "TCM"):
    ds = dataset_id(name)
    t0 = time.time()
    status, res = call("POST", "/retrieval", {"question": "What does this collection cover?", "dataset_ids": [ds]})
    chunks = len((res.get("data") or {}).get("chunks") or [])
    check(f"retrieval {name}", status == 200 and res.get("code") == 0 and chunks > 0,
          f"http {status} code {res.get('code')} chunks {chunks} {time.time() - t0:.1f}s")

# 1. RC-158 commit chain
status, res = call("POST", "/files", {"name": tag, "type": "folder"})
folder = (res.get("data") or {}).get("id")
check("folder created", res.get("code") == 0 and folder, f"code {res.get('code')}")
status, res = upload(folder, f"{tag}.txt", "v0")
data = res.get("data")
file_id = (data[0] if isinstance(data, list) and data else data or {}).get("id")
check("file uploaded", res.get("code") == 0 and file_id, f"code {res.get('code')}")
commits = []
for content in ("v1", "v2"):
    status, res = call("POST", f"/folders/{folder}/commits", {"message": f"smoke {content}", "files": [
        {"file_id": file_id, "file_name": f"{tag}.txt", "operation": "modify", "content": content}]})
    commits.append(res.get("data") or {})
    check(f"commit {content}", res.get("code") == 0, f"code {res.get('code')} {res.get('message', '')[:120]}")
if len(commits) == 2 and commits[0].get("id") and commits[1].get("id"):
    first, second = commits
    check("second commit chains on the first", second.get("parent_id") == first.get("id"),
          f"parent {second.get('parent_id')} first {first.get('id')}")
    check("second commit create_time above the first", (second.get("create_time") or 0) > (first.get("create_time") or 0),
          f"{first.get('create_time')} < {second.get('create_time')}")
    tree = json.loads(second.get("tree_state") or "{}")
    check("second tree names the file", file_id in tree, "")

# 2. RC-171 file delete with a dataset link
status, res = call("POST", "/datasets", {"name": tag})
kb = (res.get("data") or {}).get("id")
check("dataset created", res.get("code") == 0 and kb, f"code {res.get('code')}")
status, res = call("POST", "/files/link-to-datasets", {"file_ids": [file_id], "kb_ids": [kb]})
check("link requested", res.get("code") == 0, f"code {res.get('code')}")
docs = []
for _ in range(30):
    _, res = call("GET", f"/datasets/{kb}/documents?page_size=10")
    docs = (res.get("data") or {}).get("docs") or []
    if docs:
        break
    time.sleep(1)
check("link created a document", len(docs) == 1, f"documents {len(docs)}")
status, res = call("DELETE", "/files", {"ids": [file_id]})
check("linked file deleted", res.get("code") == 0, f"code {res.get('code')} {res.get('message', '')[:120]}")
_, res = call("GET", f"/datasets/{kb}/documents?page_size=10")
left = (res.get("data") or {}).get("docs") or []
check("its document went with it", len(left) == 0, f"documents {len(left)}")

# 3. RC-172 dataset delete
status, res = call("DELETE", "/datasets", {"ids": [kb]})
check("dataset deleted", res.get("code") == 0, f"code {res.get('code')} {res.get('message', '')[:120]}")
check("dataset no longer listed", dataset_id(tag) is None, "")

# C. cleanup
status, res = call("DELETE", "/files", {"ids": [folder]})
check("folder deleted", res.get("code") == 0, f"code {res.get('code')}")

(out / "smoke.log").write_text("\n".join(log) + "\n")
(out / "result.txt").write_text("\n".join(l for l in log if l.startswith(("PASS", "FAIL"))) + f"\nFAILS {fails[0]}\n")
print("FAILS", fails[0])
sys.exit(1 if fails[0] else 0)
