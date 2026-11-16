"""Reference data from the production environment: transformers 4.57.6 and the checkpoint's remote code.

Runs in `rf-jina-hf-runtime:latest` (production's image, never its container), network none, HF cache read-only:

  docker run --rm --network none --memory 6g -e HF_HUB_OFFLINE=1 -e HF_MODULES_CACHE=/tmp/hfmod \
    -v /home/jo/rf/.cache:/root/.cache/huggingface:ro -v <lab dir>:/lab -v <out>:/out \
    --entrypoint python rf-jina-hf-runtime:latest -B /lab/tests/reference_457.py rope-golden /lab/tests/fixtures
  ... reference_457.py processor-dump /out          (the gate's texts and pages; for processor_parity.py)

rope-golden: two synthetic images of different sizes through the remote processor, then the frozen
`get_rope_index` (`qwen2_5_vl.py`) on its output. Writes rope_*.png and rope_golden.json.
processor-dump: the remote processor's output for the gate's texts (query and passage prefixes) and pages.
"""

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch
from PIL import Image
from transformers import AutoProcessor

SNAPSHOT = Path(
    "/root/.cache/huggingface/hub/models--jinaai--jina-embeddings-v4/snapshots/853c867b65b749f3c3c72a06868140d842e04f06"
)
LAB = Path(__file__).resolve().parent.parent
ROPE_IMAGE_SIZES = [(84, 56), (140, 112)]


def remote_processor():
    return AutoProcessor.from_pretrained(str(SNAPSHOT), trust_remote_code=True, use_fast=True)


def frozen_get_rope_index():
    spec = importlib.util.spec_from_file_location("frozen_qwen2_5_vl", SNAPSHOT / "qwen2_5_vl.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # its decorators resolve the defining file through sys.modules
    spec.loader.exec_module(module)
    owners = [cls for cls in vars(module).values() if isinstance(cls, type) and "get_rope_index" in vars(cls)]
    if len(owners) != 1:
        raise SystemExit(f"expected one class defining get_rope_index, got {[c.__name__ for c in owners]}")
    return owners[0].get_rope_index


def stub_self():
    raw = json.loads((SNAPSHOT / "config.json").read_text())
    vision = SimpleNamespace(**raw["vision_config"])
    return SimpleNamespace(
        config=SimpleNamespace(
            vision_config=vision,
            image_token_id=raw["image_token_id"],
            video_token_id=raw["video_token_id"],
            vision_start_token_id=raw["vision_start_token_id"],
        )
    )


def synthetic_image(width: int, height: int) -> Image.Image:
    y, x = np.mgrid[0:height, 0:width]
    pixels = np.stack([(x * 7) % 256, (y * 5) % 256, ((x + y) * 3) % 256], axis=-1).astype(np.uint8)
    return Image.fromarray(pixels, "RGB")


def rope_golden(out_dir: str) -> None:
    out = Path(out_dir)
    images = []
    for index, (width, height) in enumerate(ROPE_IMAGE_SIZES):
        image = synthetic_image(width, height)
        image.save(out / f"rope_{index}.png", format="PNG")
        images.append(Image.open(out / f"rope_{index}.png").convert("RGB"))
    batch = remote_processor().process_images(images)
    position_ids, _ = frozen_get_rope_index()(
        stub_self(),
        input_ids=batch["input_ids"],
        image_grid_thw=batch["image_grid_thw"],
        attention_mask=batch["attention_mask"],
    )
    golden = {
        "source": "transformers 4.57.6 + jina-embeddings-v4@853c867b remote processor and frozen get_rope_index",
        "images": [f"rope_{index}.png" for index in range(len(images))],
        "input_ids": batch["input_ids"].tolist(),
        "attention_mask": batch["attention_mask"].tolist(),
        "image_grid_thw": batch["image_grid_thw"].tolist(),
        "position_ids": position_ids.tolist(),
    }
    (out / "rope_golden.json").write_text(json.dumps(golden) + "\n")
    print("rope golden", golden["image_grid_thw"], position_ids.shape)


def processor_dump(out_dir: str) -> None:
    out = Path(out_dir)
    processor = remote_processor()
    texts = json.loads((LAB / "gate" / "texts.json").read_text())
    dump = {}
    for prefix, key in (("Query", "queries"), ("Passage", "passages")):
        for item in texts[key]:
            batch = processor.process_texts([item], prefix=prefix)
            dump.setdefault(key, []).append(batch["input_ids"][0].tolist())
    manifest = json.loads((LAB / "gate" / "pages" / "pages_manifest.json").read_text())
    arrays = {}
    for entry in manifest:
        image = Image.open(LAB / "gate" / "pages" / entry["file"]).convert("RGB")
        batch = processor.process_images([image])
        offset = int(batch["image_grid_thw"][0, 1] * batch["image_grid_thw"][0, 2])
        dump.setdefault("pages", []).append(
            {"file": entry["file"], "input_ids": batch["input_ids"][0].tolist(), "image_grid_thw": batch["image_grid_thw"][0].tolist()}
        )
        arrays[entry["file"]] = batch["pixel_values"][0][:offset].to(torch.float32).numpy()
    (out / "processor_457.json").write_text(json.dumps(dump) + "\n")
    np.savez_compressed(out / "processor_457_pixels.npz", **arrays)
    print("dumped", {k: len(v) for k, v in dump.items()})


if __name__ == "__main__":
    {"rope-golden": rope_golden, "processor-dump": processor_dump}[sys.argv[1]](sys.argv[2])
