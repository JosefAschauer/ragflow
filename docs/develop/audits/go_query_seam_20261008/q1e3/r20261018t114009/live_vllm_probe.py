"""Q1-e3 prodbug plan §6.2 step 7: live vLLM /score contract probe through the window's rerank egress.
Sizes are width x height. Expect 1x201 -> 400 naming Qwen2VLProcessor; 1x200 + 23x411 -> 2xx with two scores."""
import base64, io, json, sys, urllib.request, urllib.error
from PIL import Image

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://q1e-rerank-egress:18080"


def data_url(w, h):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (128, 128, 128)).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def call(path, body=None):
    req = urllib.request.Request(BASE + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="GET" if body is None else "POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


st, models = call("/v1/models")
model = json.loads(models)["data"][0]["id"]
out = {"base": BASE, "models_status": st, "model": model, "cases": []}
for name, sizes, expect in (("1x201", [(1, 201)], "400"), ("1x200+23x411", [(1, 200), (23, 411)], "2xx")):
    docs = [{"content": [{"type": "image_url", "image_url": {"url": data_url(w, h)}},
                         {"type": "text", "text": "probe %dx%d" % (w, h)}]} for w, h in sizes]
    st, text = call("/score", {"model": model, "text_1": "probe", "text_2": docs})
    ok = (st == 400 and "Qwen2VLProcessor" in text) if expect == "400" else (200 <= st < 300 and
                                                                            len(json.loads(text).get("data", [])) == len(sizes))
    out["cases"].append({"case": name, "expect": expect, "status": st, "pass": ok, "body": text[:600]})
out["all_pass"] = all(c["pass"] for c in out["cases"])
print(json.dumps(out, indent=1))
