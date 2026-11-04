#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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

import base64
import logging
from functools import partial
from io import BytesIO

import numpy as np
from PIL import Image


from common.misc_utils import thread_pool_exec
from rag.utils.lazy_image import open_image_for_processing

test_image_base64 = "iVBORw0KGgoAAAANSUhEUgAAAGQAAABkCAIAAAD/gAIDAAAA6ElEQVR4nO3QwQ3AIBDAsIP9d25XIC+EZE8QZc18w5l9O+AlZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBWYFZgVmBT+IYAHHLHkdEgAAAABJRU5ErkJggg=="
test_image = base64.b64decode(test_image_base64)


async def image2id(
    d: dict,
    storage_put_func: partial,
    objname: str,
    bucket: str = "imagetemps",
    *,
    fail_closed: bool = True,
):
    """Encode and persist `d["image"]`, then set `d["img_id"]`.

    Fail-closed contract (default `fail_closed=True`):

    When the chunk's image is part of the chunk's primary evidence (figure
    crop, table image, vision page unit), encoding or upload failure MUST
    surface as a `RuntimeError`. Silently dropping `img_id` and indexing
    the chunk as text-only is a contract violation: it converts visual
    evidence into a "replacement TEXT" record that retrieval cannot
    distinguish from a deliberately-text chunk, and the operator never
    learns that the visual content was lost.

    Best-effort callers (e.g. supplemental previews where the chunk has
    other valid content) may pass `fail_closed=False` to opt out and
    accept silent degradation.
    """
    import logging
    from io import BytesIO
    from rag.svr.task_executor_limiter import minio_limiter

    if "image" not in d:
        return
    if not d["image"]:
        del d["image"]
        return

    image = d.pop("image")

    def encode_image():
        img, close_after = open_image_for_processing(image, allow_bytes=False)

        if isinstance(img, bytes):
            return bytes(img)

        if not isinstance(img, Image.Image):
            return None

        owned_images = [img] if close_after else []
        try:
            img.load()
            if img.mode in ("RGBA", "P"):
                converted = img.convert("RGB")
                owned_images.append(converted)
                img = converted
            elif img.mode in ("LA", "PA"):
                # Composited onto white so dark line art on transparency stays visible.
                rgba = img.convert("RGBA")
                converted = Image.new("RGB", rgba.size, (255, 255, 255))
                converted.paste(rgba, mask=rgba.getchannel("A"))
                owned_images.extend((rgba, converted))
                img = converted
            elif img.mode.startswith("I;16") or img.mode in ("I", "F"):
                # 16-bit samples scale to 8 bits; I and F have no fixed depth, so
                # their value range is stretched to 8 bits.
                values = np.asarray(img, dtype=np.float64)
                if img.mode.startswith("I;16"):
                    values = values / 257
                else:
                    low, high = (values.min(), values.max()) if values.size else (0, 0)
                    values = (values - low) * (255 / (high - low)) if high > low else values * 0
                converted = Image.fromarray(np.rint(values).clip(0, 255).astype(np.uint8))
                owned_images.append(converted)
                img = converted

            # Our guard, kept on upstream's cleaner encode path: a 0x0 image
            # saves as a corrupt JPEG that fails downstream with no useful error.
            if img.size[0] == 0 or img.size[1] == 0:
                logging.warning("Skipping empty image (0x0)")
                return None

            try:
                with BytesIO() as buf:
                    img.save(buf, format="JPEG")
                    return buf.getvalue()
            except (OSError, ValueError) as e:
                logging.warning(f"Saving image as {img.mode} failed ({e}); retrying as RGB")
                converted = img.convert("RGB")
                owned_images.append(converted)
                with BytesIO() as buf:
                    converted.save(buf, format="JPEG")
                    return buf.getvalue()
        except (OSError, ValueError) as e:
            logging.warning(f"Saving image exception: {e}")
            return None
        finally:
            for owned_img in owned_images:
                try:
                    owned_img.close()
                except Exception:
                    pass

    jpeg_binary = await thread_pool_exec(encode_image)
    if jpeg_binary is None:
        # (upstream now pops `image` above, so there is nothing left to delete
        # here — a `del d["image"]` would KeyError.)
        if fail_closed:
            raise RuntimeError(
                f"image2id: failed to encode image for {bucket}/{objname}. "
                "Vision-enabled ingestion is fail-closed; the chunk cannot be "
                "indexed without its image. Inspect the source image (likely "
                "corrupt, empty, or unsupported format) and retry."
            )
        logging.warning(
            "image2id: failed to encode image for %s/%s, skipping img_id (best-effort)",
            bucket, objname,
        )
        return

    async with minio_limiter:
        result = await thread_pool_exec(lambda: storage_put_func(bucket=bucket, fnm=objname, binary=jpeg_binary))

    if result is None:
        # (as above: `image` was popped from `d` before encoding — no del here)
        if fail_closed:
            raise RuntimeError(
                f"image2id: upload failed for {bucket}/{objname} after retries. "
                "Vision-enabled ingestion is fail-closed; the chunk cannot be "
                "indexed without its image stored. Check storage backend "
                "(MinIO/S3) connectivity, bucket permissions, and quota, then "
                "retry the ingestion."
            )
        logging.warning(
            "image2id: upload failed for %s/%s, skipping img_id (best-effort)",
            bucket, objname,
        )
        return

    d["img_id"] = f"{bucket}-{objname}"


def parse_storage_composite_id(composite_id: str) -> tuple[str, str] | None:
    """Split a ``{bucket}-{object_key}`` storage ID on the first hyphen only.

    ``image2id`` stores ``img_id`` as ``f"{bucket}-{objname}"``. The object key
    may contain additional hyphens (e.g. ``page-1.jpg``).

    Args:
        composite_id: Composite storage identifier.

    Returns:
        ``(bucket, object_key)`` when valid, otherwise ``None``.
    """
    parts = composite_id.split("-", 1)
    if len(parts) != 2 or not parts[0] or not parts[1] or composite_id.endswith("-"):
        return None
    return parts[0], parts[1]


def id2image(image_id: str | None, storage_get_func: partial):
    """Load a PIL image from storage using a composite ``img_id``.

    Args:
        image_id: Value produced by ``image2id`` (``{bucket}-{object_key}``).
        storage_get_func: Callable ``(bucket=, fnm=)`` returning raw bytes.

    Returns:
        A PIL ``Image`` instance, or ``None`` when the ID is invalid or load fails.
    """
    if not image_id:
        return
    parsed = parse_storage_composite_id(image_id)
    if not parsed:
        logging.debug("Invalid image_id composite format: %s", image_id)
        return
    bkt, nm = parsed
    try:
        blob = storage_get_func(bucket=bkt, fnm=nm)
        if not blob:
            return
        return Image.open(BytesIO(blob))
    except Exception as e:
        logging.exception(e)


def img_id_exists(image_id: str | None, storage_obj_exist_func: partial) -> bool:
    """Check whether a stored image_id has a backing object in storage.

    Returns True only when the storage backend confirms the object exists.
    Used at indexing time to verify chunk-level `img_id` references before
    they get committed — chunks with stale img_ids (a common artefact of
    re-ingestion against a wiped storage backend) point at missing objects
    and produce NoSuchKey errors at retrieval time.
    """
    if not image_id:
        return False
    arr = image_id.split("-", 1)
    if len(arr) != 2:
        return False
    bkt, nm = arr
    try:
        return bool(storage_obj_exist_func(bucket=bkt, filename=nm))
    except Exception as exc:
        logging.warning("img_id_exists check failed for %s: %s", image_id, exc)
        return False
