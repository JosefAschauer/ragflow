# syntax=docker/dockerfile:1
# Lab copy of the jina runtime: jina-embeddings-v4 on transformers 5.23.0's own Qwen2.5-VL class,
# without the checkpoint's remote code. Built offline from the local production base image
# (Python 3.11, torch 2.6.0+cu124, torchvision 0.21.0+cu124) and the wheels in ./wheels (see README.md).
# The base is pinned by image ID. A local image has no repo digest, so BuildKit cannot resolve `FROM name@sha256:`;
# build.sh retags production's image under this lab-owned name only when its ID is the pinned one, and refuses
# to build when the tag points anywhere else.
FROM ragflow-go-jina-base:1ba661f0e60e

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True \
    HF_HUB_OFFLINE=1

WORKDIR /app

COPY requirements.txt .
# peft, qwen-vl-utils and einops were imported only by the checkpoint's remote code.
RUN --mount=type=bind,source=wheels,target=/tmp/wheels \
    pip uninstall -y peft qwen-vl-utils einops \
    && pip install --no-index --find-links /tmp/wheels -r requirements.txt \
    && pip check

COPY jina_v4_native.py server.py ./

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]
