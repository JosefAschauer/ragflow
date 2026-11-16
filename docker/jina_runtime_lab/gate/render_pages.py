"""Render the U0b gate's page fixtures deterministically.

Run in the lab app image (it has pypdfium2), network none:
  docker run --rm --network none -v <repo>:/repo:ro -v <out>:/out --entrypoint /ragflow/.venv/bin/python \
    ragflow-go-lab-app:local -B -I /repo/docker/jina_runtime_lab/gate/render_pages.py /repo /out
Pages differ in size and aspect ratio on purpose: some stay under the image processor's max_pixels
(602112), some are scaled down by it, two are landscape crops. Writes PNGs and pages_manifest.json.
"""

import hashlib
import json
import sys
from pathlib import Path

import pypdfium2 as pdfium

# (pdf relative to the repo, zero-based page, render scale, crop) - crop "top" keeps the upper half.
PAGES = [
    ("test/benchmark/test_docs/Doc1.pdf", 0, 1.0, None),
    ("test/benchmark/test_docs/Doc2.pdf", 0, 0.8, None),
    ("test/benchmark/test_docs/Doc3.pdf", 0, 1.3, None),
] + [
    ("docs/develop/audits/vision_critical_path_20261018/artifact_enrichment/p4_a2/stux_p138-161.pdf", index, scale, crop)
    for index, scale, crop in [
        (0, 2.0, None), (1, 1.0, None), (2, 0.6, None), (3, 1.5, None),
        (4, 2.0, "top"), (5, 1.0, None), (6, 0.6, None), (7, 1.5, None),
        (8, 2.0, None), (9, 1.0, "top"), (10, 0.6, None), (11, 1.5, None),
        (12, 2.0, None), (13, 1.0, None), (14, 0.5, None), (15, 1.5, None),
        (16, 1.2, None),
    ]
]


def main(repo: str, out: str) -> None:
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = []
    for number, (pdf, index, scale, crop) in enumerate(PAGES):
        document = pdfium.PdfDocument(str(Path(repo) / pdf))
        image = document[index].render(scale=scale).to_pil().convert("RGB")
        if crop == "top":
            image = image.crop((0, 0, image.width, image.height // 2))
        name = f"page_{number:02d}.png"
        image.save(out_dir / name, format="PNG")
        manifest.append(
            {
                "file": name,
                "source": pdf,
                "page": index,
                "scale": scale,
                "crop": crop,
                "size": [image.width, image.height],
                "sha256": hashlib.sha256((out_dir / name).read_bytes()).hexdigest(),
            }
        )
    (out_dir / "pages_manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps([[m["file"], m["size"]] for m in manifest]))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
