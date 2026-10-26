"""Patch-to-Structure IoU grounding for Vision RAG.

Maps per-patch ColQwen/ColPali relevance scores to spatial bounding boxes
and compares them against parser/layout structural regions via IoU.
When the parser missed a region that the vision model focuses on,
a synthetic bounding box is returned for dynamic cropping.
"""
import logging
from typing import NamedTuple, Optional

import numpy as np

logger = logging.getLogger(__name__)

# Percentile threshold for "high-scoring" patches (invariant 206: measured at 90, RC-28 design §13)
_ACTIVE_PATCH_PERCENTILE = 90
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


class PatchLayout(NamedTuple):
    """Where the image patches sit in a stored page multivector (invariant 206).

    ``prefix`` template tokens come first, then ``rows * cols`` merged patch
    tokens in row-major order, then the template's suffix tokens.
    """

    prefix: int
    rows: int
    cols: int


def qwen2vl_patch_layout(
    image_width: int,
    image_height: int,
    num_tokens: int,
    *,
    patch_size: int,
    merge_size: int,
    min_pixels: int,
    max_pixels: int,
    prefix: int,
    suffix: int,
) -> Optional[PatchLayout]:
    """The exact patch layout of a Qwen2-VL-family page encoding, or None.

    The grid is the image processor's own ``smart_resize`` of the stored image,
    in merged patches. None when the token count does not match the template
    plus that grid (pooled tokens, a resized image, another model): a guessed
    grid shears the row-major reshape, so no layout is better than a wrong one.
    """
    if image_width <= 0 or image_height <= 0 or num_tokens <= 0:
        return None
    from transformers.models.qwen2_vl.image_processing_qwen2_vl import smart_resize

    factor = patch_size * merge_size
    try:
        resized_h, resized_w = smart_resize(image_height, image_width, factor=factor, min_pixels=min_pixels, max_pixels=max_pixels)
    except ValueError:
        return None
    rows, cols = resized_h // factor, resized_w // factor
    if prefix + rows * cols + suffix != num_tokens:
        return None
    return PatchLayout(prefix, rows, cols)


def patches_to_bbox(
    patch_scores: np.ndarray,
    grid_rows: int,
    grid_cols: int,
    image_width: int,
    image_height: int,
    percentile: float = _ACTIVE_PATCH_PERCENTILE,
) -> Optional[tuple[int, int, int, int]]:
    """The pixel box (left, top, right, bottom) of the strongest block of high-scoring patches.

    Invariant 206: the cells at or above the percentile form 8-connected blocks; the box is the block with the
    largest total score (ties: more cells, then the top-most, left-most). The span of all active cells covered
    the whole page on every measured page (RC-28 design §10, §13). None for a flat map or a short score vector.
    """
    from scipy import ndimage

    n_grid = grid_rows * grid_cols
    scores = np.asarray(patch_scores[:n_grid], dtype=np.float64)
    if n_grid <= 0 or len(scores) != n_grid or scores.max() - scores.min() < 1e-8:
        return None
    grid = scores.reshape(grid_rows, grid_cols)
    labels, count = ndimage.label(grid >= np.percentile(grid, percentile), structure=np.ones((3, 3), dtype=int))
    best = None
    for label in range(1, count + 1):
        rows, cols = np.where(labels == label)
        key = (grid[rows, cols].sum(), len(rows), -rows.min(), -cols.min())
        if best is None or key > best[0]:
            best = (key, rows, cols)
    if best is None:
        return None
    _, active_rows, active_cols = best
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
    layout: PatchLayout,
    parser_regions: list[tuple[int, int, int, int]] | None = None,
    iou_threshold: float | None = None,
    percentile: int | None = None,
) -> Optional[tuple[int, int, int, int]]:
    """Full pipeline: patch scores → bbox → IoU match or synthesized region.

    Args:
        query_multivector: Query embedding [num_query_tokens, dim]
        doc_multivector: Stored page multivector [num_tokens, dim], template tokens included
        image_width: Page image width in pixels
        image_height: Page image height in pixels
        layout: Where the patch tokens sit (invariant 206); template tokens are never scored
        parser_regions: Known structural bounding boxes from parser/layout
        iou_threshold: Minimum IoU to accept a parser region (default: _IOU_MATCH_THRESHOLD)
        percentile: Percentile threshold for "high-scoring" patches (default: _ACTIVE_PATCH_PERCENTILE)

    Returns:
        Best bounding box (left, top, right, bottom), or None if no clear focus area.
    """
    eff_percentile = percentile if percentile is not None else _ACTIVE_PATCH_PERCENTILE
    eff_iou = iou_threshold if iou_threshold is not None else _IOU_MATCH_THRESHOLD

    grid_rows, grid_cols = layout.rows, layout.cols
    num_patches = grid_rows * grid_cols
    patch_tokens = np.asarray(doc_multivector)[layout.prefix:layout.prefix + num_patches]
    if num_patches <= 0 or len(patch_tokens) != num_patches:
        return None
    patch_scores = compute_patch_scores(query_multivector, patch_tokens)
    if len(patch_scores) == 0:
        return None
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
