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

import io
import sys
import types

import pytest
from PIL import Image


# Stub out the limiter module BEFORE importing `image2id`, because `image2id`
# lazy-imports `minio_limiter` from there. The real limiter is a loop-local
# async semaphore; these unit tests are validating image persistence semantics,
# not asyncio limiter behavior.
class _NoOpAsyncCM:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


_fake_task_executor_limiter = types.ModuleType("rag.svr.task_executor_limiter")
_fake_task_executor_limiter.minio_limiter = _NoOpAsyncCM()
sys.modules.setdefault("rag.svr.task_executor_limiter", _fake_task_executor_limiter)

import rag.utils.base64_image as base64_image_module  # noqa: E402
from rag.utils.base64_image import id2image, image2id, img_id_exists, test_image  # noqa: E402


@pytest.fixture(autouse=True)
def _run_thread_pool_inline(monkeypatch):
    async def _inline_thread_pool_exec(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(base64_image_module, "thread_pool_exec", _inline_thread_pool_exec)


def test_id2image_accepts_multi_hyphen_object_names():
    calls = []

    def _storage_get(*, bucket, fnm):
        calls.append((bucket, fnm))
        return test_image

    image = id2image("imagetemps-region-5", _storage_get)

    try:
        assert calls == [("imagetemps", "region-5")]
        assert image is not None
        assert image.size == (100, 100)
    finally:
        if image is not None:
            image.close()


def test_img_id_exists_returns_true_when_storage_has_object():
    calls = []

    def _obj_exist(*, bucket, filename):
        calls.append((bucket, filename))
        return True

    # img_id splits on the FIRST dash (matches `id2image` behaviour) so the
    # storage backend gets the kb-bucket as `bucket` and the rest as `filename`.
    assert img_id_exists("kbbucket-region-5", _obj_exist) is True
    assert calls == [("kbbucket", "region-5")]


def test_img_id_exists_returns_false_when_storage_missing_object():
    def _obj_exist(*, bucket, filename):
        return False

    assert img_id_exists("kb-1-stale-id", _obj_exist) is False


def test_img_id_exists_returns_false_for_malformed_image_id():
    def _obj_exist(*, bucket, filename):
        # Should never be called for malformed ids
        raise AssertionError("storage should not be queried for malformed img_id")

    assert img_id_exists("nodash", _obj_exist) is False
    assert img_id_exists("", _obj_exist) is False
    assert img_id_exists(None, _obj_exist) is False


def test_img_id_exists_returns_false_when_storage_call_raises():
    def _obj_exist(*, bucket, filename):
        raise RuntimeError("MinIO connection refused")

    # Storage failures must not propagate as True — the contract is "we
    # could not confirm existence, so don't trust the reference."
    assert img_id_exists("kb-1-region-5", _obj_exist) is False


@pytest.mark.asyncio
async def test_image2id_fail_closed_raises_when_upload_fails():
    """Vision-enabled ingestion is fail-closed: when the storage put returns
    None (after retries), `image2id` MUST raise rather than silently dropping
    the img_id. Indexing a chunk as text-only when its image is part of the
    primary evidence is a contract violation."""
    image = Image.new("RGB", (10, 10), color="red")
    chunk = {"image": image}

    def _failing_put(*, bucket, fnm, binary):
        return None

    with pytest.raises(RuntimeError, match="upload failed"):
        await image2id(chunk, _failing_put, "obj-1", "kb-1")
    # Image must be cleaned up even when raising.
    assert "image" not in chunk
    assert "img_id" not in chunk


@pytest.mark.asyncio
async def test_image2id_best_effort_skips_silently_when_fail_closed_disabled():
    """Best-effort callers (e.g. supplemental previews) opt out of fail-closed
    by passing `fail_closed=False`. The function must NOT raise; it logs and
    leaves img_id unset."""
    image = Image.new("RGB", (10, 10), color="red")
    chunk = {"image": image}

    def _failing_put(*, bucket, fnm, binary):
        return None

    await image2id(chunk, _failing_put, "obj-1", "kb-1", fail_closed=False)
    assert "image" not in chunk
    assert "img_id" not in chunk


@pytest.mark.asyncio
async def test_image2id_fail_closed_raises_when_encoding_fails():
    """Encoding-side failures (corrupt or unsupported source image) must also
    surface under fail-closed. Without this, an empty/0×0 image silently
    produces a text-only chunk."""
    # Empty image — encode_image() returns None.
    image = Image.new("RGB", (0, 0))
    chunk = {"image": image}

    def _put(*, bucket, fnm, binary):
        return object()

    with pytest.raises(RuntimeError, match="failed to encode image"):
        await image2id(chunk, _put, "obj-1", "kb-1")
    assert "image" not in chunk
    assert "img_id" not in chunk


@pytest.mark.asyncio
async def test_image2id_success_sets_img_id():
    image = Image.new("RGB", (10, 10), color="red")
    chunk = {"image": image}
    captured = {}

    def _put(*, bucket, fnm, binary):
        captured["bucket"] = bucket
        captured["fnm"] = fnm
        captured["len"] = len(binary)
        return object()

    await image2id(chunk, _put, "obj-1", "kb-1")
    assert chunk["img_id"] == "kb-1-obj-1"
    assert "image" not in chunk
    assert captured["bucket"] == "kb-1"
    assert captured["fnm"] == "obj-1"
    assert captured["len"] > 0


async def _stored_jpeg(image):
    stored = {}

    def _put(*, bucket, fnm, binary):
        stored["binary"] = binary
        return object()

    await image2id({"image": image}, _put, "obj-1", "kb-1")
    return stored["binary"]


def _pattern(mode, size=(8, 8)):
    image = Image.new(mode, size)
    bands = len(image.getbands())
    for x in range(size[0]):
        for y in range(size[1]):
            value = (x * 37 + y * 11) % 256
            image.putpixel((x, y), value if bands == 1 else tuple((value + 60 * b) % 256 for b in range(bands)))
    return image


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["RGBA", "P", "L", "RGB", "CMYK", "1", "YCbCr", "RGBX"])
async def test_image2id_stores_todays_bytes_for_modes_that_encode_today(mode):
    # The encoding before the LA/PA/16-bit/32-bit rules: RGBA and P via RGB, the rest as is.
    image = _pattern(mode)
    reference = image.convert("RGB") if mode in ("RGBA", "P") else image
    with io.BytesIO() as buf:
        reference.save(buf, format="JPEG")
        expected = buf.getvalue()
    assert await _stored_jpeg(image) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["LA", "PA"])
async def test_image2id_composites_la_and_pa_onto_white(mode):
    # Left half opaque black, right half transparent black.
    image = Image.new(mode, (16, 16), (0, 0))
    if mode == "PA":
        image.putpalette([0, 0, 0] * 256)
    for x in range(8):
        for y in range(16):
            image.putpixel((x, y), (0, 255))
    stored = Image.open(io.BytesIO(await _stored_jpeg(image)))
    assert stored.format == "JPEG"
    assert stored.convert("L").getpixel((2, 8)) < 30
    assert stored.convert("L").getpixel((13, 8)) > 225


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode, low, high, want_low, want_high",
    # 16-bit: a fixed scale (32896 is mid-grey); I and F: the value range stretched to 0..255.
    [("I;16", 0, 32896, 0, 128), ("I;16B", 0, 32896, 0, 128), ("I", 1000, 3000, 0, 255), ("F", -1.5, 2.5, 0, 255)],
)
async def test_image2id_scales_wide_samples_to_eight_bits(mode, low, high, want_low, want_high):
    image = Image.new(mode, (16, 16), low)
    for x in range(8, 16):
        for y in range(16):
            image.putpixel((x, y), high)
    stored = Image.open(io.BytesIO(await _stored_jpeg(image))).convert("L")
    assert abs(stored.getpixel((2, 8)) - want_low) <= 10
    assert abs(stored.getpixel((13, 8)) - want_high) <= 10


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["RGBa", "HSV", "LAB"])
async def test_image2id_retries_a_mode_jpeg_cannot_write_as_rgb(mode):
    stored = Image.open(io.BytesIO(await _stored_jpeg(Image.new(mode, (6, 6)))))
    assert stored.format == "JPEG" and stored.size == (6, 6)


@pytest.mark.asyncio
async def test_image2id_fails_closed_when_the_rgb_retry_fails_too():
    # Pillow cannot convert La to RGB: after the one retry the encode fails as before.
    with pytest.raises(RuntimeError, match="failed to encode image"):
        await _stored_jpeg(Image.new("La", (6, 6)))


@pytest.mark.p2
class TestParseStorageCompositeId:
    """Tests for parse_storage_composite_id."""

    def test_hyphenated_object_key(self):
        """Object keys with hyphens split only on the first separator."""
        result = base64_image_module.parse_storage_composite_id("kb12345678901234567890123456789012-page-1.png")
        assert result == ("kb12345678901234567890123456789012", "page-1.png")

    def test_single_hyphen(self):
        """Simple bucket-key pairs still parse correctly."""
        assert base64_image_module.parse_storage_composite_id("bucket-file.jpg") == (
            "bucket",
            "file.jpg",
        )

    def test_invalid_ids(self):
        """Missing separator or empty parts return None."""
        assert base64_image_module.parse_storage_composite_id("nohyphen") is None
        assert base64_image_module.parse_storage_composite_id("-only-key") is None
        assert base64_image_module.parse_storage_composite_id("only-bucket-") is None
        assert base64_image_module.parse_storage_composite_id("") is None


@pytest.mark.p2
class TestId2ImageCompositeIds:
    """Tests for id2image loading via composite IDs."""

    def test_loads_image_when_object_key_contains_hyphens(self):
        """id2image resolves bucket/key when objname includes hyphens."""
        storage_calls = []

        def fake_get(*, bucket, fnm):
            storage_calls.append((bucket, fnm))
            return base64_image_module.test_image

        image_id = "imagetemps-page-1.jpg"
        img = id2image(image_id, fake_get)
        assert storage_calls == [("imagetemps", "page-1.jpg")]
        assert isinstance(img, Image.Image)

    def test_returns_none_for_invalid_composite_id(self):
        """Invalid composite IDs short-circuit without calling storage."""
        called = []

        def fake_get(*, bucket, fnm):
            called.append((bucket, fnm))
            return base64_image_module.test_image

        assert id2image("invalid", fake_get) is None
        assert called == []
