"""A CPU stand-in for the jina runtime's HTTP contract, for exercising u0b_gate.py end to end without a GPU.

Deterministic pseudo-embeddings seeded by the input; STUB_NOISE adds a perturbation (a drifting runtime),
STUB_BATCH sets the advertised batch size. Run: STUB_NOISE=0 uvicorn gate_stub:app --port 9001
"""

import base64
import hashlib
import os
from typing import Any

import numpy as np
from fastapi import FastAPI

app = FastAPI()
NOISE = float(os.environ.get("STUB_NOISE", "0"))
BATCH = int(os.environ.get("STUB_BATCH", "1"))
FAIL_PATH = os.environ.get("STUB_FAIL", "")  # this path answers 500, like a runtime error mid-gate
DROP_IMAGE = os.environ.get("STUB_DROP_IMAGE", "") == "1"  # lose one image of a multi-image request
LOADER = os.environ.get("STUB_LOADER", "")  # "jina_v4_native" for a stub playing the native runtime
INSTANCE = os.environ.get("STUB_INSTANCE") or f"stub:{os.getpid()}"


@app.middleware("http")
async def fail_on_path(request, call_next):
    if FAIL_PATH and request.url.path == FAIL_PATH:
        from fastapi.responses import JSONResponse

        return JSONResponse({"detail": "stub failure"}, status_code=500)
    return await call_next(request)


def _rng(tag: str, payload: bytes) -> np.random.Generator:
    return np.random.default_rng(int.from_bytes(hashlib.sha256(tag.encode() + payload).digest()[:8], "little"))


def _vectors(tag: str, payload: bytes, rows: int, dim: int) -> np.ndarray:
    base = _rng(tag, payload).standard_normal((rows, dim))
    if NOISE:
        base = base + NOISE * _rng("noise" + tag, payload).standard_normal((rows, dim))
    return base / np.linalg.norm(base, axis=1, keepdims=True)


def _text_mv(text: str) -> np.ndarray:
    return _vectors("mv", text.encode(), len(text.split()) + 4, 128)


def _image_mv(url: str) -> np.ndarray:
    data = base64.b64decode(url.split(",", 1)[1])
    return _vectors("img", data, len(data) % 50 + 10, 128)


@app.get("/health")
async def health():
    body = {"status": "ok", "model": "jinaai/jina-embeddings-v4", "device": "cuda", "dtype": "bfloat16", "batch_size": BATCH}
    if LOADER:  # production's /health carries no identity; the native runtime's names its loader and instance
        body.update({"loader": LOADER, "instance": INSTANCE})
    elif os.environ.get("STUB_INSTANCE"):
        body["instance"] = INSTANCE
    return body


@app.post("/embed")
async def embed(body: dict[str, Any]):
    inputs = body["inputs"] if isinstance(body["inputs"], list) else [body["inputs"]]
    return {"data": [_vectors(body.get("mode", "passage"), t.encode(), 1, 2048)[0].tolist() for t in inputs]}


@app.post("/pooling")
async def pooling(body: dict[str, Any]):
    if body.get("input") is not None:
        items = [_text_mv(t) for t in body["input"]]
    else:
        items = [_image_mv(part["image_url"]["url"]) for m in body["messages"] for part in m["content"]]
        if DROP_IMAGE and len(items) > 1:
            items = items[:-1]
    return {"data": [{"index": i, "data": v.tolist()} for i, v in enumerate(items)]}


@app.post("/score")
async def score(body: dict[str, Any]):
    query = _text_mv(body["text_1"])
    results = []
    for index, doc in enumerate(body["text_2"]):
        text = "\n".join(p["text"] for p in doc["content"] if p.get("type") == "text")
        results.append({"index": index, "relevance_score": float((query @ _text_mv(text).T).max(axis=1).sum())})
    return {"results": results}
