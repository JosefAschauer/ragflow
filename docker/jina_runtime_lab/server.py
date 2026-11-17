#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#  You may obtain a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
#  Unless required by applicable law or agreed to in writing, software
#  distributed under the License is distributed on an "AS IS" BASIS,
#  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#

from __future__ import annotations

import base64
import logging
import os
import socket
import time
from io import BytesIO
from typing import Any, Iterable

import numpy as np
import requests
import torch
import uvicorn
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from PIL import Image

from jina_v4_native import load_jina_v4


LOGGER = logging.getLogger("jina-runtime")
# Which runtime answers /health: the equivalence gate refuses to compare a runtime with itself.
LOADER = "jina_v4_native"
INSTANCE = f"{socket.gethostname()}:{os.getpid()}:{time.time_ns()}"

# Set when the model could not be restored to its configured device after a CPU
# fallback. The process is then serving from an unknown device, so `/health` must
# stop claiming otherwise — an orchestrator that keeps routing to a silently
# CPU-bound encoder is worse than one that restarts it.
RUNTIME_FAULT: str | None = None
logging.basicConfig(level=os.getenv("JINA_RUNTIME_LOG_LEVEL", "INFO"))

MODEL_NAME = os.getenv("HF_RUNTIME_MODEL", "jinaai/jina-embeddings-v4").strip()
MODEL_REVISION = os.getenv("HF_RUNTIME_REVISION", "").strip()
DEVICE = os.getenv("HF_RUNTIME_DEVICE", "cuda" if torch.cuda.is_available() else "cpu").strip()
DTYPE_NAME = os.getenv("HF_RUNTIME_DTYPE", "bfloat16" if DEVICE.startswith("cuda") else "float32").strip().lower()
PORT = int(os.getenv("PORT", "8080"))
API_KEY = os.getenv("JINA_RUNTIME_API_KEY", "").strip()
# All sibling knobs use the HF_RUNTIME_ prefix (and the README / docker-compose
# document HF_RUNTIME_MAX_BATCH_SIZE), so read that first. JINA_RUNTIME_MAX_BATCH_SIZE
# is kept as a back-compat alias. Previously only the JINA_ name was read, so a
# compose-supplied HF_RUNTIME_MAX_BATCH_SIZE was silently ignored and the runtime
# batched at the default 8 — multiplying activation memory and causing CUDA OOM on
# a shared GPU.
MAX_BATCH_SIZE = max(
    1,
    int(
        os.getenv("HF_RUNTIME_MAX_BATCH_SIZE")
        or os.getenv("JINA_RUNTIME_MAX_BATCH_SIZE")
        or "8"
    ),
)


def _resolve_dtype(dtype_name: str) -> torch.dtype:
    mapping = {
        "float16": torch.float16,
        "half": torch.float16,
        "bfloat16": torch.bfloat16,
        "float32": torch.float32,
        "float": torch.float32,
    }
    if dtype_name not in mapping:
        raise ValueError(f"Unsupported HF runtime dtype: {dtype_name}")
    return mapping[dtype_name]


DTYPE = _resolve_dtype(DTYPE_NAME)

# HF_RUNTIME_CPU_FALLBACK=0 answers a GPU OOM with 503 instead of moving the model to the CPU as float32
# (about 15 GB of host memory); the lab instance runs with it off.
CPU_FALLBACK = os.getenv("HF_RUNTIME_CPU_FALLBACK", "1").strip() != "0"
# The native loader runs sdpa unless told otherwise; flash-attn is not installed in this image.
ATTN_IMPLEMENTATION = os.getenv("HF_RUNTIME_ATTN_IMPLEMENTATION", "").strip() or "sdpa"

LOGGER.info(
    "Loading %s on %s (%s) revision=%s attn=%s",
    MODEL_NAME,
    DEVICE,
    DTYPE_NAME,
    MODEL_REVISION,
    ATTN_IMPLEMENTATION,
)
# Pass the dtype on every device: the CPU default resolves to float32, and numpy has no bfloat16.
# An unset HF_RUNTIME_REVISION raises RevisionMissing here, before anything is fetched.
MODEL = load_jina_v4(MODEL_NAME, MODEL_REVISION, dtype=DTYPE, attn_implementation=ATTN_IMPLEMENTATION)
MODEL = MODEL.to(DEVICE)
MODEL.eval()
LOGGER.info("Model loaded")


class EmbedRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str | None = None
    inputs: str | list[str]
    mode: str = Field(default="passage", pattern="^(passage|query)$")
    task: str = "retrieval"


class PoolingRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str | None = None
    input: str | list[str] | None = None
    messages: list[dict[str, Any]] | None = None
    task: str = "token_embed"
    encoding_format: str = "float"


class ScoreRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    model: str | None = None
    text_1: str
    text_2: list[dict[str, Any]]


app = FastAPI(title="Jina HuggingFace Retrieval Runtime")


def _ensure_authorized(authorization: str | None, x_api_key: str | None) -> None:
    if not API_KEY:
        return None
    bearer = (authorization or "").strip()
    if bearer.lower().startswith("bearer "):
        bearer = bearer[7:].strip()
    provided = bearer or (x_api_key or "").strip()
    if provided != API_KEY:
        raise HTTPException(status_code=401, detail="Unauthorized")


def _ensure_serviceable() -> None:
    """Refuse inference once the model's device is unknown.

    A fault that only annotates `/health` is passive: nothing in this repo polls
    this runtime's health and the compose service defines no healthcheck, so the
    process would keep answering `/embed`, `/pooling` and `/score` from a model
    stranded on the CPU — or mixed across devices — and the answers would look
    perfectly normal. Vectors produced that way get compared by MaxSim against
    vectors produced on the GPU, so serving them quietly is worse than serving
    nothing (codex review 2026-08-01).
    """
    if RUNTIME_FAULT is not None:
        raise HTTPException(status_code=503, detail=RUNTIME_FAULT)


def _validate_model_name(requested_model: str | None) -> None:
    if requested_model and requested_model.strip() and requested_model.strip() != MODEL_NAME:
        raise HTTPException(
            status_code=400,
            detail=f"Model mismatch: runtime serves {MODEL_NAME!r}, request asked for {requested_model!r}.",
        )


def _strip_retrieval_prefix(text: str) -> tuple[str, str]:
    raw = (text or "").strip()
    lowered = raw.lower()
    if lowered.startswith("query:"):
        return raw[6:].lstrip(), "query"
    if lowered.startswith("passage:"):
        return raw[8:].lstrip(), "passage"
    return raw, "query"


def _batched(items: list[Any]) -> Iterable[list[Any]]:
    for start in range(0, len(items), MAX_BATCH_SIZE):
        yield items[start : start + MAX_BATCH_SIZE]


def _token_usage(texts: list[str]) -> dict[str, int]:
    prompt_tokens = sum(max(1, len(text.split())) for text in texts if text is not None)
    return {"prompt_tokens": prompt_tokens, "total_tokens": prompt_tokens}


def _decode_image_url(image_url: str) -> Image.Image:
    if image_url.startswith("data:"):
        _, b64data = image_url.split(",", 1)
        return Image.open(BytesIO(base64.b64decode(b64data))).convert("RGB")
    response = requests.get(image_url, timeout=30)
    response.raise_for_status()
    return Image.open(BytesIO(response.content)).convert("RGB")


def _extract_images_from_content(content: list[dict[str, Any]] | None) -> list[Image.Image]:
    images: list[Image.Image] = []
    for part in content or []:
        if part.get("type") != "image_url":
            continue
        image_url = part.get("image_url") or {}
        url = image_url.get("url")
        if not url:
            continue
        images.append(_decode_image_url(url))
    return images


def _extract_text_from_content(content: list[dict[str, Any]] | None) -> str:
    texts: list[str] = []
    for part in content or []:
        if part.get("type") != "text":
            continue
        text = str(part.get("text") or "").strip()
        if text:
            texts.append(text)
    return "\n".join(texts)


def _normalize_multivector(multivector: np.ndarray) -> np.ndarray:
    arr = np.asarray(multivector, dtype=np.float32)
    if arr.ndim != 2:
        raise HTTPException(status_code=400, detail=f"Expected 2D multivector output, got shape {arr.shape}.")
    if arr.size == 0:
        return arr
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    valid = arr[np.linalg.norm(arr, axis=1) > 0]
    if len(valid) > 0:
        arr = valid
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
    return arr / np.maximum(norms, 1e-12)


def _maxsim_score(query_multivector: np.ndarray, doc_multivector: np.ndarray) -> float:
    query_arr = _normalize_multivector(query_multivector)
    doc_arr = _normalize_multivector(doc_multivector)
    if query_arr.size == 0 or doc_arr.size == 0:
        return 0.0
    return float((query_arr @ doc_arr.T).max(axis=1).sum())


def _to_numpy(item: Any) -> np.ndarray:
    if isinstance(item, torch.Tensor):
        item = item.detach().to("cpu", dtype=torch.float32)
    return np.asarray(item, dtype=np.float32)


def _place_model(device: str, dtype: torch.dtype) -> None:
    """Move the model and cast its parameters only. Buffers keep the dtype they were loaded with: the rotary
    inv_freq buffers are fp32, and MODEL.to(device, dtype=bfloat16) would round them to bf16 for every later
    request, which rounds the vision positions and shifts every page vector (RC-185)."""
    MODEL.to(device)
    for parameter in MODEL.parameters():
        parameter.data = parameter.data.to(dtype)


def _encode_with_cpu_fallback(run):
    """Run an encode, falling back to the CPU when it does not fit in VRAM.

    Activation memory scales with the input's token count, and this GPU is
    shared — a vLLM server holds a static 50% reservation, leaving roughly a
    gigabyte of headroom. Measured on the live corpora: a 10,000-character chunk
    encodes, 17,145 does not, and the largest real chunk is a 39,400-character
    VLM description of a single map. Those are not junk inputs to be discarded;
    the map description is the most figure-relevant text on its page, and the
    others are tables spanning 5 and 11 pages.

    So an input too big for VRAM is encoded on the CPU rather than dropped. The
    same computation, at a different precision — CPU inference runs float32
    where the GPU runs bfloat16, so results are numerically close but NOT
    bit-identical. The weight round-trip itself is lossless (every bf16 value is
    representable in fp32) and MaxSim compares normalized vectors, but this is a
    fallback for inputs that would otherwise be lost, not a second equivalent
    path. No truncation and no windowing approximation.

    Moving the shared model is safe here because no other forward pass can be in
    flight: the endpoints call these encoders SYNCHRONOUSLY from `async def`
    handlers that never await around them, and the runtime runs a single uvicorn
    worker. That is the load-bearing property — not the batch size.

    The move is a transaction. Both directions are inside the same guarded
    scope, because a failure partway through the move to CPU would otherwise
    leave the model stranded there with no attempt to bring it back, and a
    failed restore would leave `/health` advertising CUDA while every later
    request silently ran on the CPU or died on a mixed-device model. If the
    restore fails there is no honest way to keep serving, so the runtime is
    marked unhealthy and the failure is raised.
    """
    try:
        return run()
    except torch.OutOfMemoryError:
        if not DEVICE.startswith("cuda"):
            raise
        if not CPU_FALLBACK:
            torch.cuda.empty_cache()
            raise HTTPException(status_code=503, detail="encode did not fit in VRAM; CPU fallback disabled")
        LOGGER.warning("encode did not fit in VRAM; retrying this input on the CPU", exc_info=True)
        torch.cuda.empty_cache()
        global RUNTIME_FAULT
        try:
            _place_model("cpu", torch.float32)
            return run()
        finally:
            try:
                _place_model(DEVICE, DTYPE)
                torch.cuda.empty_cache()
            except Exception:
                RUNTIME_FAULT = (
                    f"model could not be restored to {DEVICE} after a CPU fallback; "
                    "the process is serving from an unknown device and must be restarted"
                )
                LOGGER.critical(RUNTIME_FAULT, exc_info=True)
                raise


def _encode_text_batch(texts: list[str], *, mode: str, multivector: bool) -> list[np.ndarray]:
    prompt_name = "query" if mode == "query" else "passage"
    outputs: list[np.ndarray] = []
    for batch in _batched(texts):
        def _run(batch=batch):
            with torch.inference_mode():
                return MODEL.encode_text(
                    texts=batch,
                    task="retrieval",
                    prompt_name=prompt_name,
                    return_multivector=multivector,
                    return_numpy=True,
                )

        embeddings = _encode_with_cpu_fallback(_run)
        outputs.extend(_to_numpy(item) for item in embeddings)
        if DEVICE.startswith("cuda"):
            torch.cuda.empty_cache()
    return outputs


def _encode_image_batch(images: list[Image.Image]) -> list[np.ndarray]:
    outputs: list[np.ndarray] = []
    for batch in _batched(images):
        # A high-resolution page can exceed the headroom the same way a long text
        # does, and ingestion has no drop-and-name equivalent — an OOM here fails
        # the document outright.
        def _run(batch=batch):
            with torch.inference_mode():
                return MODEL.encode_image(
                    images=batch,
                    task="retrieval",
                    return_multivector=True,
                    return_numpy=True,
                )

        embeddings = _encode_with_cpu_fallback(_run)
        outputs.extend(_to_numpy(item) for item in embeddings)
        if DEVICE.startswith("cuda"):
            torch.cuda.empty_cache()
    return outputs


@app.get("/health")
async def health():
    body = {
        "status": "ok" if RUNTIME_FAULT is None else "degraded",
        "model": MODEL_NAME,
        "device": DEVICE,
        "dtype": DTYPE_NAME,
        "batch_size": MAX_BATCH_SIZE,
        "loader": LOADER,
        "instance": INSTANCE,
    }
    if RUNTIME_FAULT is not None:
        # `device` above is what was CONFIGURED; say plainly that it is no longer
        # what the model is on.
        body["fault"] = RUNTIME_FAULT
        raise HTTPException(status_code=503, detail=body)
    return body


@app.post("/embed")
async def embed(
    req: EmbedRequest,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
):
    _ensure_authorized(authorization, x_api_key)
    _ensure_serviceable()
    _validate_model_name(req.model)
    texts = [req.inputs] if isinstance(req.inputs, str) else list(req.inputs)
    embeddings = _encode_text_batch(texts, mode=req.mode, multivector=False)
    return {
        "model": MODEL_NAME,
        "data": [embedding.tolist() for embedding in embeddings],
        "usage": _token_usage(texts),
    }


@app.post("/pooling")
async def pooling(
    req: PoolingRequest,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
):
    _ensure_authorized(authorization, x_api_key)
    _ensure_serviceable()
    _validate_model_name(req.model)
    if req.input is not None:
        inputs = [req.input] if isinstance(req.input, str) else list(req.input)
        texts = []
        for item in inputs:
            stripped_text, mode = _strip_retrieval_prefix(item)
            if mode != "query":
                raise HTTPException(status_code=400, detail="The Jina retrieval runtime only supports query multivectors on /pooling input.")
            texts.append(stripped_text)
        embeddings = _encode_text_batch(texts, mode="query", multivector=True)
        return {
            "model": MODEL_NAME,
            "data": [{"index": index, "data": embedding.tolist()} for index, embedding in enumerate(embeddings)],
            "usage": _token_usage(texts),
        }

    if req.messages:
        images: list[Image.Image] = []
        for message in req.messages:
            images.extend(_extract_images_from_content(message.get("content")))
        if not images:
            raise HTTPException(status_code=400, detail="No images found in /pooling messages payload.")
        embeddings = _encode_image_batch(images)
        return {
            "model": MODEL_NAME,
            "data": [{"index": index, "data": embedding.tolist()} for index, embedding in enumerate(embeddings)],
            "usage": {"prompt_tokens": len(images), "total_tokens": len(images)},
        }

    raise HTTPException(status_code=400, detail="Expected either input or messages for /pooling.")


@app.post("/score")
async def score(
    req: ScoreRequest,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
):
    _ensure_authorized(authorization, x_api_key)
    _ensure_serviceable()
    _validate_model_name(req.model)

    query_text, _ = _strip_retrieval_prefix(req.text_1)
    query_multivector = _encode_text_batch([query_text], mode="query", multivector=True)[0]

    image_docs: list[tuple[int, Image.Image]] = []
    text_docs: list[tuple[int, str]] = []
    for doc_index, doc in enumerate(req.text_2):
        content = doc.get("content")
        images = _extract_images_from_content(content)
        if images:
            # Image-bearing entries are scored by the visual document. Text
            # parts in the same entry are usually OCR/context hints from the
            # caller; keep local scoring comparable to the existing visual path.
            image_docs.extend((doc_index, image) for image in images)
            continue
        text = _extract_text_from_content(content)
        if text:
            text_docs.append((doc_index, text))
    if not image_docs and not text_docs:
        raise HTTPException(status_code=400, detail="No scoreable images or text found in /score payload.")

    scores_by_doc: dict[int, float] = {}
    if image_docs:
        try:
            image_multivectors = _encode_image_batch([image for _, image in image_docs])
        finally:
            for _, image in image_docs:
                try:
                    image.close()
                except Exception:
                    pass
        for (doc_index, _), image_multivector in zip(image_docs, image_multivectors, strict=False):
            score = _maxsim_score(query_multivector, image_multivector)
            scores_by_doc[doc_index] = max(scores_by_doc.get(doc_index, 0.0), score)

    if text_docs:
        texts = [text for _, text in text_docs]
        text_multivectors = _encode_text_batch(texts, mode="passage", multivector=True)
        for (doc_index, _), text_multivector in zip(text_docs, text_multivectors, strict=False):
            score = _maxsim_score(query_multivector, text_multivector)
            scores_by_doc[doc_index] = max(scores_by_doc.get(doc_index, 0.0), score)

    results = [
        {"index": doc_index, "relevance_score": score}
        for doc_index, score in sorted(scores_by_doc.items())
    ]
    usage = _token_usage([query_text] + [text for _, text in text_docs])
    usage["prompt_tokens"] += len(image_docs)
    usage["total_tokens"] = usage["prompt_tokens"]
    return {"model": MODEL_NAME, "results": results, "usage": usage}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT)
