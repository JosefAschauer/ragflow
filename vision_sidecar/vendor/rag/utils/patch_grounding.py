"""Patch-to-Structure IoU grounding for Vision RAG.

Maps per-patch ColQwen/ColPali relevance scores to spatial bounding boxes
and compares them against parser/layout structural regions via IoU.
When the parser missed a region that the vision model focuses on,
a synthetic bounding box is returned for dynamic cropping.
"""
import logging
from typing import Optional

import numpy as np

logger = logging.getLogger(__name__)

# Minimum fraction of patches that must exceed the threshold to form a region
_MIN_ACTIVE_PATCH_FRACTION = 0.05
# Percentile threshold for "high-scoring" patches
_ACTIVE_PATCH_PERCENTILE = 75
# Minimum IoU to accept a parser region as matching the patch focus area
_IOU_MATCH_THRESHOLD = 0.3
# Margin (pixels) added around the synthesized bounding box
_SYNTH_BBOX_MARGIN = 16


def compute_patch_scores(query_multivector: np.ndarray, doc_multivector: np.ndarray) -> np.ndarray:
    """Compute per-patch relevance scores (MaxSim from query to each doc patch).

    Returns 1-D array of shape [num_doc_patches] with scores in [0, 1].
    """
    q = np.asarray(query_multivector, dtype=np.float32)
    d = np.asarray(doc_multivector, dtype=np.float32)
    if q.ndim != 2 or d.ndim != 2:
        return np.array([], dtype=np.float32)
    # Normalize
    q_norm = q / (np.linalg.norm(q, axis=1, keepdims=True) + 1e-8)
    d_norm = d / (np.linalg.norm(d, axis=1, keepdims=True) + 1e-8)
    # [num_query, num_doc] similarity matrix
    sim = q_norm @ d_norm.T
    # Per-doc-patch score = max over query tokens
    patch_scores = sim.max(axis=0)
    # Normalize to [0, 1]
    lo, hi = patch_scores.min(), patch_scores.max()
    if hi - lo > 1e-8:
        patch_scores = (patch_scores - lo) / (hi - lo)
    else:
        patch_scores = np.zeros_like(patch_scores)
    return patch_scores


def infer_patch_grid(num_patches: int, image_width: int, image_height: int) -> tuple[int, int]:
    """Infer the patch grid dimensions (rows, cols) from patch count and image aspect ratio.

    ColQwen2.5 uses 14×14 base patches with dynamic tiling.
    We estimate a grid that matches the image aspect ratio.
    """
    if num_patches <= 0:
        return 1, 1
    aspect = image_width / max(image_height, 1)
    cols = max(1, int(np.sqrt(num_patches * aspect)))
    rows = max(1, num_patches // cols)
    # Adjust to use as many patches as possible
    while rows * cols < num_patches and cols < num_patches:
        cols += 1
    if rows * cols > num_patches:
        rows = max(1, num_patches // cols)
    return rows, cols


def patches_to_bbox(
    patch_scores: np.ndarray,
    grid_rows: int,
    grid_cols: int,
    image_width: int,
    image_height: int,
    percentile: float = _ACTIVE_PATCH_PERCENTILE,
) -> Optional[tuple[int, int, int, int]]:
    """Convert high-scoring patches to a pixel bounding box (left, top, right, bottom).

    Returns None if too few patches are active.
    """
    n_grid = grid_rows * grid_cols
    scores = patch_scores[:n_grid]
    if len(scores) == 0:
        return None
    threshold = np.percentile(scores, percentile)
    active = scores >= threshold
    if active.sum() < max(1, n_grid * _MIN_ACTIVE_PATCH_FRACTION):
        return None
    grid = active.reshape(grid_rows, grid_cols) if len(active) == n_grid else None
    if grid is None:
        return None
    active_rows, active_cols = np.where(grid)
    if len(active_rows) == 0:
        return None
    cell_w = image_width / grid_cols
    cell_h = image_height / grid_rows
    left = int(active_cols.min() * cell_w) - _SYNTH_BBOX_MARGIN
    top = int(active_rows.min() * cell_h) - _SYNTH_BBOX_MARGIN
    right = int((active_cols.max() + 1) * cell_w) + _SYNTH_BBOX_MARGIN
    bottom = int((active_rows.max() + 1) * cell_h) + _SYNTH_BBOX_MARGIN
    left = max(0, left)
    top = max(0, top)
    right = min(image_width, right)
    bottom = min(image_height, bottom)
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def compute_iou(
    box_a: tuple[int, int, int, int],
    box_b: tuple[int, int, int, int],
) -> float:
    """Compute Intersection-over-Union between two (left, top, right, bottom) boxes."""
    x1 = max(box_a[0], box_b[0])
    y1 = max(box_a[1], box_b[1])
    x2 = min(box_a[2], box_b[2])
    y2 = min(box_a[3], box_b[3])
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    area_a = max(0, box_a[2] - box_a[0]) * max(0, box_a[3] - box_a[1])
    area_b = max(0, box_b[2] - box_b[0]) * max(0, box_b[3] - box_b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def best_matching_region(
    patch_bbox: tuple[int, int, int, int],
    parser_regions: list[tuple[int, int, int, int]],
    iou_threshold: float = _IOU_MATCH_THRESHOLD,
) -> Optional[tuple[int, int, int, int]]:
    """Find the parser region with highest IoU against the patch-derived bbox.

    Returns the parser region if IoU >= threshold, else None (meaning we should
    use the synthesized patch_bbox instead).
    """
    if not parser_regions:
        return None
    best_iou = 0.0
    best_region = None
    for region in parser_regions:
        iou = compute_iou(patch_bbox, region)
        if iou > best_iou:
            best_iou = iou
            best_region = region
    if best_iou >= iou_threshold:
        return best_region
    return None


def ground_patches_to_region(
    query_multivector: np.ndarray,
    doc_multivector: np.ndarray,
    image_width: int,
    image_height: int,
    parser_regions: list[tuple[int, int, int, int]] | None = None,
    iou_threshold: float | None = None,
    percentile: int | None = None,
) -> Optional[tuple[int, int, int, int]]:
    """Full pipeline: patch scores → bbox → IoU match or synthesized region.

    Args:
        query_multivector: Query embedding [num_query_tokens, dim]
        doc_multivector: Document page embedding [num_doc_patches, dim]
        image_width: Page image width in pixels
        image_height: Page image height in pixels
        parser_regions: Known structural bounding boxes from parser/layout
        iou_threshold: Minimum IoU to accept a parser region (default: _IOU_MATCH_THRESHOLD)
        percentile: Percentile threshold for "high-scoring" patches (default: _ACTIVE_PATCH_PERCENTILE)

    Returns:
        Best bounding box (left, top, right, bottom), or None if no clear focus area.
    """
    eff_percentile = percentile if percentile is not None else _ACTIVE_PATCH_PERCENTILE
    eff_iou = iou_threshold if iou_threshold is not None else _IOU_MATCH_THRESHOLD

    patch_scores = compute_patch_scores(query_multivector, doc_multivector)
    if len(patch_scores) == 0:
        return None
    grid_rows, grid_cols = infer_patch_grid(len(patch_scores), image_width, image_height)
    patch_bbox = patches_to_bbox(patch_scores, grid_rows, grid_cols, image_width, image_height, percentile=eff_percentile)
    if patch_bbox is None:
        return None
    if parser_regions:
        matched = best_matching_region(patch_bbox, parser_regions, iou_threshold=eff_iou)
        if matched is not None:
            logger.debug("Patch bbox %s matched parser region %s", patch_bbox, matched)
            return matched
    logger.debug("Synthesized region from patches: %s (grid %dx%d)", patch_bbox, grid_rows, grid_cols)
    return patch_bbox
