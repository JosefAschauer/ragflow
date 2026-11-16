"""Compare the native 5.23 processor with the 4.57 remote processor on the gate's texts and pages.

Answers design section 6's first open point (does 5.x resize and tokenize like the 4.57 path) on the CPU, before
GPU time is spent. Input: the dump that `reference_457.py processor-dump` wrote. Runs in the native image:

  docker run --rm --network none --memory 6g -v /home/jo/rf/.cache:/root/.cache/huggingface:ro \
    -v <lab dir>:/lab:ro -v <dump dir>:/dump:ro --entrypoint python ragflow-go-jina-native:local -B \
    /lab/tests/processor_parity.py /dump

Exit status 0 only when every input matches: identical token ids and grids, pixel values within 1e-5.
"""

import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, "/app")
from jina_v4_native import PREFIX, build_processor, process_images, process_texts  # noqa: E402

SNAPSHOT = "/root/.cache/huggingface/hub/models--jinaai--jina-embeddings-v4/snapshots/853c867b65b749f3c3c72a06868140d842e04f06"
LAB = Path(__file__).resolve().parent.parent
PIXEL_TOLERANCE = 1e-5


def main(dump_dir: str) -> int:
    reference = json.loads((Path(dump_dir) / "processor_457.json").read_text())
    pixels = np.load(Path(dump_dir) / "processor_457_pixels.npz")
    texts = json.loads((LAB / "gate" / "texts.json").read_text())
    processor = build_processor(SNAPSHOT)
    failures = []
    for prompt_name, key in (("query", "queries"), ("passage", "passages")):
        for index, item in enumerate(texts[key]):
            ids = process_texts(processor, [item], prefix=PREFIX[prompt_name])["input_ids"][0].tolist()
            if ids != reference[key][index]:
                failures.append(f"{key}[{index}] token ids differ")
    worst = 0.0
    for entry in reference["pages"]:
        image = Image.open(LAB / "gate" / "pages" / entry["file"]).convert("RGB")
        batch = process_images(processor, [image])
        if batch["input_ids"][0].tolist() != entry["input_ids"]:
            failures.append(f"{entry['file']} token ids differ")
        if batch["image_grid_thw"][0].tolist() != entry["image_grid_thw"]:
            failures.append(f"{entry['file']} grid {batch['image_grid_thw'][0].tolist()} != {entry['image_grid_thw']}")
            continue
        native = batch["pixel_values"].float().numpy()
        expected = pixels[entry["file"]]
        if native.shape != expected.shape:
            failures.append(f"{entry['file']} pixel shape {native.shape} != {expected.shape}")
            continue
        diff = float(np.abs(native - expected).max())
        worst = max(worst, diff)
        if diff > PIXEL_TOLERANCE:
            failures.append(f"{entry['file']} pixel max abs diff {diff:.3g}")
    print(json.dumps({"texts": 2 * len(texts["queries"]), "pages": len(reference["pages"]), "pixel_max_abs_diff": worst, "failures": failures}, indent=1))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
