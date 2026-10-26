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
"""Invariant 206 (RC-28): the vision model owns the exact patch layout of its stored page multivectors.

Production reaches jina-embeddings-v4 through HuggingFaceVisionRetrieval, either with the HuggingFace
retrieval runtime (adapter/model/processor all None) or locally (the adapter loads (model, None)). The
layout must come from neither: it needs no loaded model."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.db.services.llm_service import LLMBundle
from rag.llm import vision_retrieval_model
from rag.llm.vision_retrieval_model import HuggingFaceVisionRetrieval, RemoteVisionRetrieval
from rag.utils.patch_grounding import PatchLayout

_JINA = "jinaai/jina-embeddings-v4"
_A4 = (1191, 1684, 747)  # a stored production page point: 4 + 32*23 + 7 tokens


def test_the_retrieval_runtime_path_has_the_layout_without_a_model():
    model = HuggingFaceVisionRetrieval(key="x", model_name=_JINA, base_url="http://jina-hf-runtime:8080")
    assert model.remote_runtime is not None and model.processor is None
    assert model.patch_layout(*_A4) == PatchLayout(4, 32, 23)


def test_the_local_path_never_loads_or_reads_a_processor(monkeypatch):
    model = HuggingFaceVisionRetrieval.__new__(HuggingFaceVisionRetrieval)
    model.model_name, model.profile, model.remote_runtime = _JINA, "", None
    model.adapter = model.model = model.processor = model.device = None

    def no_load(*_a, **_kw):
        raise AssertionError("patch_layout must not load the model")

    monkeypatch.setattr(HuggingFaceVisionRetrieval, "_local_resources", no_load)
    assert model.patch_layout(*_A4) == PatchLayout(4, 32, 23)
    # the local adapter also serves a model registered under another jina-embeddings-v4 name
    model.model_name = "my-mirror/Jina-Embeddings-V4"
    assert model.patch_layout(*_A4) == PatchLayout(4, 32, 23)


def test_an_unmeasured_model_has_no_layout():
    other = HuggingFaceVisionRetrieval.__new__(HuggingFaceVisionRetrieval)
    other.model_name, other.profile = "vidore/colqwen2.5-v0.2", ""
    assert other.patch_layout(*_A4) is None
    # The vLLM route's template split has not been measured: no layout rather than a guess.
    remote = RemoteVisionRetrieval(key="x", model_name="jinaai/jina-embeddings-v4-vllm-retrieval", base_url="http://vision.example/v1")
    assert remote.patch_layout(*_A4) is None


def test_the_bundle_delegates_and_a_model_without_the_method_answers_none():
    bundle = LLMBundle.__new__(LLMBundle)
    bundle.mdl = HuggingFaceVisionRetrieval(key="x", model_name=_JINA, base_url="http://jina-hf-runtime:8080")
    assert bundle.patch_layout(*_A4) == PatchLayout(4, 32, 23)
    bundle.mdl = SimpleNamespace()
    assert bundle.patch_layout(*_A4) is None


_SNAPSHOTS = Path.home() / ".cache/huggingface/hub/models--jinaai--jina-embeddings-v4/snapshots"


def _installed_snapshot():
    found = sorted(_SNAPSHOTS.glob("*/preprocessor_config.json")) if _SNAPSHOTS.exists() else []
    return found[-1].parent if found else None


@pytest.mark.skipif(_installed_snapshot() is None, reason="jina-embeddings-v4 is not in the HuggingFace cache")
def test_the_constants_match_the_installed_model():
    snapshot = _installed_snapshot()
    config = json.loads((snapshot / "preprocessor_config.json").read_text())
    assert {key: config[key] for key in vision_retrieval_model._JINA_V4_IMAGE_PROCESSOR} == vision_retrieval_model._JINA_V4_IMAGE_PROCESSOR

    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(snapshot))
    template = (snapshot / "modeling_jina_embeddings_v4.py").read_text()
    image_template = "<|im_start|>user\n<|vision_start|><|image_pad|><|vision_end|>Describe the image.<|im_end|>\n"
    assert json.dumps(image_template)[1:-1] in template
    before, after = image_template.split("<|image_pad|>")
    assert len(tokenizer.tokenize(before)) == vision_retrieval_model._JINA_V4_TEMPLATE_PREFIX_TOKENS
    assert len(tokenizer.tokenize(after)) == vision_retrieval_model._JINA_V4_TEMPLATE_SUFFIX_TOKENS
