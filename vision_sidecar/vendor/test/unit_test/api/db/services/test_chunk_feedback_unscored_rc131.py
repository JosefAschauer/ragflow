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
"""Fork pins (RC-131): relevance-weighted chunk feedback never gives a chunk
without a retrieval signal more weight than the scored chunks.

An unscored chunk (no score key, or every score missing, zero or negative)
weighs the mean of the scored chunks; only when no chunk is scored do all
chunks weigh the same. The budget is conserved in every case.
"""

from api.db.services.chunk_feedback_service import _allocate_deltas_relevance


def _rows(*chunks):
    return [(f"c{i}", "kb1", ch) for i, ch in enumerate(chunks)]


def _deltas(rows, budget):
    return [d for _cid, _kb, d in _allocate_deltas_relevance(rows, budget)]


def test_unscored_chunk_does_not_take_the_single_unit():
    # Budget 1 (the live upvote): the best scored chunk takes the unit, not the
    # chunk with no score keys (before RC-131 it weighed 1.0 and won).
    rows = _rows({"similarity": 0.6}, {"similarity": 0.4}, {})
    assert _deltas(rows, 1) == [1, 0, 0]


def test_unscored_chunk_weighs_the_mean_of_scored_chunks():
    # Weights 0.9, 0.1 and mean 0.5 -> raw 6.0, 0.67, 3.33 of 10.
    rows = _rows({"similarity": 0.9}, {"vector_similarity": 0.1}, {"similarity": None})
    assert _deltas(rows, 10) == [6, 1, 3]


def test_float_rounding_of_the_mean_never_favours_the_unscored_chunk():
    # The float mean of three 0.1 scores is 0.10000000000000002; unbounded it
    # would hand the unscored chunk (last) the single unit.
    rows = _rows({"similarity": 0.1}, {"similarity": 0.1}, {"similarity": 0.1}, {})
    assert _deltas(rows, 1) == [1, 0, 0, 0]
    assert _deltas(rows, -1) == [-1, 0, 0, 0]


def test_zeroed_scores_count_as_unscored():
    # A copy whose scores were reset to 0.0 is unscored, not weight 1.0.
    rows = _rows({"similarity": 0.8}, {"similarity": 0.0, "vector_similarity": 0.0, "term_similarity": 0.0})
    assert _deltas(rows, 1) == [1, 0]
    assert _deltas(rows, 4) == [2, 2]


def test_no_scored_chunk_splits_equally_and_keeps_the_sign():
    rows = _rows({}, {"similarity": 0.0}, {"term_similarity": "n/a"})
    assert _deltas(rows, 3) == [1, 1, 1]
    assert _deltas(rows, -3) == [-1, -1, -1]


def test_all_scored_chunks_stay_proportional():
    rows = _rows({"similarity": 0.75}, {"term_similarity": 0.25})
    assert _deltas(rows, 4) == [3, 1]
    assert _deltas(rows, -4) == [-3, -1]


def test_budget_is_conserved_with_mixed_rows():
    rows = _rows({"similarity": 0.33}, {}, {"vector_similarity": 0.71}, {"similarity": -0.2})
    for budget in (1, 2, 5, 7):
        assert sum(_deltas(rows, budget)) == budget
        assert sum(_deltas(rows, -budget)) == -budget
