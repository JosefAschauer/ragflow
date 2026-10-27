"""Exercise the actual structural-unit builder without optional model imports."""

import ast
from collections import defaultdict
import json
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest
import xxhash

from rag.utils.vision_frame import CROP_VERSION, VISION_CROP_VERSION_FIELD
from rag.utils.vision_rag import VISION_REGION_CHUNK_ID_FIELD, VISION_SCOPE_FIELD, VISION_SCOPE_REGION, VISION_SOURCE_CHUNK_IDS_FIELD


def _load_builder():
    path = Path(__file__).resolve().parents[4] / "rag/svr/task_executor.py"
    tree = ast.parse(path.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_load_structural_region_vision_units")

    async def direct_exec(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    namespace = {
        "defaultdict": defaultdict, "xxhash": xxhash,
        "_parse_chunk_source_blocks": lambda chunk: json.loads(chunk["source_blocks_json"]),
        "_is_visual_block": lambda block: block["layout"] == "caption",
        "_positions_bbox": lambda positions, **kwargs: (10, 20, 325, 75),
        "_crop_page_region": lambda image, bbox: image.crop(bbox),
        "thread_pool_exec": direct_exec,
        "rag_tokenizer": SimpleNamespace(tokenize=lambda text: text),
        "VISION_SCOPE_FIELD": VISION_SCOPE_FIELD, "VISION_SCOPE_REGION": VISION_SCOPE_REGION,
        "VISION_REGION_CHUNK_ID_FIELD": VISION_REGION_CHUNK_ID_FIELD,
        "VISION_SOURCE_CHUNK_IDS_FIELD": VISION_SOURCE_CHUNK_IDS_FIELD,
        "VISION_CROP_VERSION_FIELD": VISION_CROP_VERSION_FIELD, "CROP_VERSION": CROP_VERSION,
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[node.name]


@pytest.mark.parametrize("block_text", [None, "", "Caption OCR"])
async def test_structural_region_ocr_never_borrows_parent_paragraphs(block_text):
    builder = _load_builder()
    block = {"id": "caption", "layout": "caption", "positions": [[54, 10, 325, 20, 75]]}
    if block_text is not None:
        block["text"] = block_text
    companions = {"artifact_label": "Unrelated parent label", "artifact_relation": "linked_caption",
                  "artifact_relation_ver": 3, "artifact_boundary_json": "[{\"parent\":true}]",
                  "display_img_id": "kb-parent-display", "display_position_int": [[54, 1, 500, 1, 800]]}
    chunk = {"id": "parent", "content_with_weight": "Several unrelated paragraphs",
             "source_blocks_json": json.dumps([block]), **companions}
    units, source_ids = await builder(
        {"doc_id": "doc"}, [chunk], {54: Image.new("RGB", (600, 900))}, frame_pages={54}, scale=2.0,
    )
    assert source_ids == {"parent"}
    assert len(units) == 1
    assert units[0]["image"].size == (315, 55)
    assert units[0]["content_with_weight"] == (block_text or "")
    assert units[0]["source_chunk_ids_kwd"] == ["parent"]
    assert units[0]["position_int"] == [(54, 10, 325, 20, 75)]
    assert units[0][VISION_SCOPE_FIELD] == VISION_SCOPE_REGION
    assert not set(companions).intersection(units[0])
