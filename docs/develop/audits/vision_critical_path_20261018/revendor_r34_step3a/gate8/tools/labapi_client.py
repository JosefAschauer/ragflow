"""Gate 8 lab API client (runs in a helper container sharing the api's netns). stdin line 1 = Authorization value,
line 2 = {"method", "path", "body"?, "upload"?: {"file": "/in/<name>", "filename": "<name>"}, "timeout"?}.
Prints one JSON line {"http", "body", "seconds"}; never the token."""
import json, sys, time, urllib.error, urllib.request

auth = sys.stdin.readline().strip()
doc = json.loads(sys.stdin.readline())
ctype = "application/json"
data = None
if doc.get("upload"):
    up = doc["upload"]
    content = open(up["file"], "rb").read()
    boundary = "----gate8%d" % int(time.time() * 1000)
    head = ("--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"%s\"\r\nContent-Type: application/pdf\r\n\r\n"
            % (boundary, up["filename"])).encode("utf-8")
    data = head + content + ("\r\n--%s--\r\n" % boundary).encode()
    ctype = "multipart/form-data; boundary=" + boundary
elif doc.get("body") is not None:
    data = json.dumps(doc["body"]).encode()
req = urllib.request.Request("http://127.0.0.1:9380/api/v1" + doc["path"], data=data, method=doc["method"])
req.add_header("Authorization", auth)
if data is not None:
    req.add_header("Content-Type", ctype)
start = time.time()
try:
    with urllib.request.urlopen(req, timeout=doc.get("timeout", 300)) as r:
        status, raw = r.status, r.read()
except urllib.error.HTTPError as e:
    status, raw = e.code, e.read()
except Exception as e:
    print(json.dumps({"http": None, "error": "%s: %s" % (type(e).__name__, e), "seconds": round(time.time() - start, 3)}))
    sys.exit(0)
try:
    body = json.loads(raw or b"{}")
except ValueError:
    body = {"raw": raw[:2000].decode("utf-8", "replace")}
print(json.dumps({"http": status, "body": body, "seconds": round(time.time() - start, 3)}, ensure_ascii=False))
