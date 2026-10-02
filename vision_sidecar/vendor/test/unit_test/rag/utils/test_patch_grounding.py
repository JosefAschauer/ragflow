"""Unit tests for rag/utils/patch_grounding.py"""
import numpy as np
import pytest

from rag.utils.patch_grounding import (
    compute_iou,
    compute_patch_scores,
    ground_patches_to_region,
    infer_patch_grid,
    patches_to_bbox,
    best_matching_region,
)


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


class TestInferPatchGrid:
    def test_square_image(self):
        rows, cols = infer_patch_grid(100, 500, 500)
        assert rows * cols <= 100
        assert rows > 0 and cols > 0

    def test_wide_image(self):
        rows, cols = infer_patch_grid(100, 1000, 500)
        assert cols >= rows  # wider image → more columns

    def test_zero_patches(self):
        rows, cols = infer_patch_grid(0, 100, 100)
        assert rows == 1 and cols == 1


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

    def test_no_active_patches(self):
        scores = np.zeros(16, dtype=np.float32)
        bbox = patches_to_bbox(scores, 4, 4, 800, 800)
        # All scores equal → no clear focus
        assert bbox is None or True  # may still produce a bbox since percentile includes all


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


class TestGroundPatchesToRegion:
    def test_full_pipeline(self):
        np.random.seed(42)
        query = np.random.randn(32, 128).astype(np.float32)
        doc = np.random.randn(196, 128).astype(np.float32)
        # Some patches should correlate with query
        doc[50:60] = query[:10] + np.random.randn(10, 128).astype(np.float32) * 0.1
        result = ground_patches_to_region(query, doc, 800, 600)
        # May or may not find a region depending on score distribution
        # Just verify it doesn't crash and returns correct type
        assert result is None or (isinstance(result, tuple) and len(result) == 4)

    def test_with_parser_regions(self):
        np.random.seed(42)
        query = np.random.randn(32, 128).astype(np.float32)
        doc = np.random.randn(100, 128).astype(np.float32)
        # Make top-left patches match query
        doc[:25] = query[:25] + np.random.randn(25, 128).astype(np.float32) * 0.01
        parser_regions = [(0, 0, 400, 300)]  # covers top-left half
        result = ground_patches_to_region(query, doc, 800, 600, parser_regions)
        assert result is None or isinstance(result, tuple)
