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

import sys
from types import SimpleNamespace

import pytest

from deepdoc.vision import ocr


class _FakeCuda:
    def __init__(self, available=True, count=1):
        self._available = available
        self._count = count

    def is_available(self):
        return self._available

    def device_count(self):
        return self._count


@pytest.fixture(autouse=True)
def clear_loaded_models():
    ocr.loaded_models.clear()
    yield
    ocr.loaded_models.clear()


def _patch_torch_cuda(monkeypatch, *, available=True, count=1):
    monkeypatch.setattr(ocr, "pip_install_torch", lambda: None)
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(cuda=_FakeCuda(available=available, count=count)),
    )


def _patch_inference_session(monkeypatch):
    calls = []

    class FakeSession:
        def __init__(self, model_file_path, *, sess_options, providers, provider_options=None):
            calls.append(
                {
                    "model_file_path": model_file_path,
                    "providers": providers,
                    "provider_options": provider_options,
                }
            )

    monkeypatch.setattr(ocr.ort, "InferenceSession", FakeSession)
    return calls


@pytest.mark.p1
def test_load_model_uses_cpu_when_onnxruntime_has_no_cuda_provider(tmp_path, monkeypatch):
    (tmp_path / "rec.onnx").write_bytes(b"fake")
    _patch_torch_cuda(monkeypatch, available=True, count=1)
    monkeypatch.setattr(ocr.ort, "get_available_providers", lambda: ["CPUExecutionProvider"])
    calls = _patch_inference_session(monkeypatch)

    ocr.load_model(str(tmp_path), "rec")

    assert calls[0]["providers"] == ["CPUExecutionProvider"]
    assert calls[0]["provider_options"] is None


@pytest.mark.p1
def test_load_model_uses_cuda_only_when_onnxruntime_provider_exists(tmp_path, monkeypatch):
    (tmp_path / "rec.onnx").write_bytes(b"fake")
    _patch_torch_cuda(monkeypatch, available=True, count=2)
    monkeypatch.setattr(
        ocr.ort,
        "get_available_providers",
        lambda: ["CUDAExecutionProvider", "CPUExecutionProvider"],
    )
    calls = _patch_inference_session(monkeypatch)

    ocr.load_model(str(tmp_path), "rec", device_id=1)

    assert calls[0]["providers"] == ["CUDAExecutionProvider"]
    assert calls[0]["provider_options"][0]["device_id"] == 1
