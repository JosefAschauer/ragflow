"""Unit tests for rag/utils/patch_grounding.py"""
import numpy as np
import pytest

from rag.utils.patch_grounding import (
    PatchLayout,
    compute_iou,
    compute_patch_scores,
    ground_patches_to_region,
    patches_to_bbox,
    best_matching_region,
    qwen2vl_patch_layout,
)

_JINA = {"patch_size": 14, "merge_size": 2, "min_pixels": 3136, "max_pixels": 602112, "prefix": 4, "suffix": 7}


class TestComputePatchScores:
    def test_basic_similarity(self):
        query = np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32)
        doc = np.array([[1.0, 0.0], [0.5, 0.5], [0.0, 1.0]], dtype=np.float32)
        scores = compute_patch_scores(query, doc)
        assert scores.shape == (3,)
        assert scores.max() <= 1.0
        assert scores.min() >= 0.0
        # First doc patch aligns with first query, third with second query
        assert scores[0] >= scores[1]

    def test_empty_inputs(self):
        scores = compute_patch_scores(np.array([]), np.array([]))
        assert len(scores) == 0

    def test_single_token(self):
        query = np.array([[1.0, 0.0]], dtype=np.float32)
        doc = np.array([[1.0, 0.0]], dtype=np.float32)
        scores = compute_patch_scores(query, doc)
        assert scores.shape == (1,)


class TestQwen2vlPatchLayout:
    """Invariant 206: the exact layout from stored production points (token counts measured 2026-10-25)."""

    def test_a4_page(self):
        assert qwen2vl_patch_layout(1191, 1684, 747, **_JINA) == PatchLayout(4, 32, 23)

    def test_the_shape_the_old_guess_sheared(self):
        # The aspect-ratio guess gave 32x22 here; the processor's grid is 34x21.
        assert qwen2vl_patch_layout(704, 1122, 725, **_JINA) == PatchLayout(4, 34, 21)

    def test_landscape_and_strip(self):
        assert qwen2vl_patch_layout(1201, 922, 755, **_JINA) == PatchLayout(4, 24, 31)
        assert qwen2vl_patch_layout(1095, 182, 245, **_JINA) == PatchLayout(4, 6, 39)

    @pytest.mark.parametrize("tokens", [746, 748, (747 - 11) // 2 + 11])
    def test_a_count_off_the_grid_has_no_layout(self, tokens):
        # off by one, or a mean_2-pooled multivector
        assert qwen2vl_patch_layout(1191, 1684, tokens, **_JINA) is None

    def test_a_tiny_image_uses_the_min_pixels_grid(self):
        # 20x20 rounds to 0x0 at factor 28, below min_pixels: smart_resize scales up to 56x56 = 2x2 merged patches.
        assert qwen2vl_patch_layout(20, 20, 4 + 4 + 7, **_JINA) == PatchLayout(4, 2, 2)

    def test_no_size_has_no_layout(self):
        assert qwen2vl_patch_layout(0, 1684, 747, **_JINA) is None


class TestPatchesToBbox:
    def test_focused_patches(self):
        # Simulate a 4x4 grid where top-left quadrant has high scores
        scores = np.zeros(16, dtype=np.float32)
        scores[0] = 1.0
        scores[1] = 0.9
        scores[4] = 0.8
        scores[5] = 0.85
        bbox = patches_to_bbox(scores, 4, 4, 800, 800, percentile=50)
        assert bbox is not None
        left, top, right, bottom = bbox
        # Focus area should be in the top-left quadrant
        assert left < 400
        assert top < 400

    def test_a_flat_map_has_no_box(self):
        assert patches_to_bbox(np.zeros(16, dtype=np.float32), 4, 4, 800, 800) is None

    def test_the_strongest_block_not_the_span_of_all_active_cells(self):
        # Invariant 206: two separate hot blocks; the box is the block with the larger total score.
        scores = np.zeros(100, dtype=np.float32)
        scores[[0, 1, 10, 11]] = 0.9          # top-left block, total 3.6
        scores[[88, 89, 98, 99]] = 1.0        # bottom-right block, total 4.0
        bbox = patches_to_bbox(scores, 10, 10, 1000, 1000, percentile=93)
        assert bbox == (784, 784, 1000, 1000)

    def test_diagonal_cells_are_one_block(self):
        scores = np.zeros(100, dtype=np.float32)
        scores[[0, 11, 22]] = 1.0             # 8-connected diagonal, total 3.0
        scores[[77, 78]] = 1.0                # separate pair, total 2.0
        scores[[55]] = 0.5
        bbox = patches_to_bbox(scores, 10, 10, 1000, 1000, percentile=94)
        assert bbox == (0, 0, 316, 316)

    def test_largest_means_total_score_not_cell_count(self):
        scores = np.zeros(100, dtype=np.float32)
        scores[[0, 1, 2]] = 0.5               # three weak cells, total 1.5
        scores[[88, 89]] = 1.0                # two strong cells, total 2.0
        assert patches_to_bbox(scores, 10, 10, 1000, 1000, percentile=95) == (784, 784, 1000, 916)

    def test_ties_prefer_more_cells_then_top_left(self):
        scores = np.zeros(100, dtype=np.float32)
        scores[[0]] = 1.0
        scores[[99]] = 1.0
        assert patches_to_bbox(scores, 10, 10, 1000, 1000, percentile=98) == (0, 0, 116, 116)


class TestComputeIou:
    def test_perfect_overlap(self):
        box = (10, 10, 100, 100)
        assert compute_iou(box, box) == pytest.approx(1.0)

    def test_no_overlap(self):
        box_a = (0, 0, 50, 50)
        box_b = (100, 100, 200, 200)
        assert compute_iou(box_a, box_b) == pytest.approx(0.0)

    def test_partial_overlap(self):
        box_a = (0, 0, 100, 100)
        box_b = (50, 50, 150, 150)
        iou = compute_iou(box_a, box_b)
        # Intersection: 50x50=2500, Union: 10000+10000-2500=17500
        assert iou == pytest.approx(2500 / 17500, abs=0.01)

    def test_contained(self):
        outer = (0, 0, 200, 200)
        inner = (50, 50, 100, 100)
        iou = compute_iou(outer, inner)
        # Intersection: 50x50=2500, Union: 40000+2500-2500=40000
        assert iou == pytest.approx(2500 / 40000, abs=0.01)


class TestBestMatchingRegion:
    def test_match_above_threshold(self):
        patch_bbox = (10, 10, 110, 110)
        parser_regions = [(0, 0, 120, 120)]
        result = best_matching_region(patch_bbox, parser_regions, iou_threshold=0.3)
        assert result is not None

    def test_no_match_below_threshold(self):
        patch_bbox = (0, 0, 50, 50)
        parser_regions = [(400, 400, 500, 500)]
        result = best_matching_region(patch_bbox, parser_regions, iou_threshold=0.3)
        assert result is None

    def test_best_of_multiple(self):
        patch_bbox = (50, 50, 150, 150)
        regions = [(0, 0, 200, 200), (45, 45, 155, 155)]
        result = best_matching_region(patch_bbox, regions, iou_threshold=0.1)
        # The tighter region should win
        assert result == (45, 45, 155, 155)


def _page_tokens(rows, cols, hot_cells, *, prefix=4, suffix=7, hot_template=False, uniform=False):
    """A stored page multivector: template tokens around a rows x cols patch grid.
    Hot cells point along the query direction; cold cells are orthogonal."""
    dim = 8
    hot, cold = np.eye(dim, dtype=np.float32)[0], np.eye(dim, dtype=np.float32)[1]
    patches = np.tile(hot if uniform else cold, (rows * cols, 1))
    for r, c in hot_cells:
        patches[r * cols + c] = hot
    template = np.tile(hot if hot_template else cold, (1, 1))
    return np.vstack([np.repeat(template, prefix, axis=0), patches, np.repeat(template, suffix, axis=0)]), hot[None, :]


class TestGroundPatchesToRegion:
    """Invariant 206: the box comes from the patch tokens of the exact layout, never from template tokens."""

    def test_hot_block_maps_to_its_pixels(self):
        rows, cols = 4, 4
        hot_cells = [(2, 2), (2, 3), (3, 2), (3, 3)]
        doc, query = _page_tokens(rows, cols, hot_cells)
        bbox = ground_patches_to_region(query, doc, 400, 400, PatchLayout(4, rows, cols), percentile=75)
        # cells (2..3, 2..3) are pixels 200..400, minus the 16 px margin
        assert bbox == (184, 184, 400, 400)

    def test_template_tokens_never_move_the_box(self):
        rows, cols = 4, 4
        hot_cells = [(0, 0), (0, 1), (1, 0), (1, 1)]
        doc, query = _page_tokens(rows, cols, hot_cells, hot_template=True)
        patches_only = doc[4:4 + rows * cols]
        expected = ground_patches_to_region(query, np.vstack([patches_only]), 400, 400, PatchLayout(0, rows, cols), percentile=75)
        got = ground_patches_to_region(query, doc, 400, 400, PatchLayout(4, rows, cols), percentile=75)
        assert got == expected == (0, 0, 216, 216)

    def test_uniform_patches_ignore_the_template(self):
        rows, cols = 4, 4
        doc, query = _page_tokens(rows, cols, [], uniform=True)
        doc[:4] = np.eye(8, dtype=np.float32)[1]  # template differs from the patches
        patches_only = doc[4:4 + rows * cols]
        expected = ground_patches_to_region(query, patches_only, 400, 400, PatchLayout(0, rows, cols))
        assert ground_patches_to_region(query, doc, 400, 400, PatchLayout(4, rows, cols)) == expected

    def test_a_short_multivector_has_no_box(self):
        doc, query = _page_tokens(4, 4, [(0, 0)])
        assert ground_patches_to_region(query, doc[:10], 400, 400, PatchLayout(4, 4, 4)) is None

    def test_a_matching_parser_region_wins(self):
        rows, cols = 4, 4
        doc, query = _page_tokens(rows, cols, [(2, 2), (2, 3), (3, 2), (3, 3)])
        region = (190, 190, 400, 400)
        assert ground_patches_to_region(query, doc, 400, 400, PatchLayout(4, rows, cols), [region], percentile=75) == region
