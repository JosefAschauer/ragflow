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
"""Token hashing in the real sparse model: a small table merges distinct terms,
the full 32-bit space keeps them apart (vision bm25, invariant 168)."""

from rag.utils.sparse_vector import TokenSparseEmbeddingModel

FORMER_SPARSE_VOCAB_SIZE = 2**17  # the table text and vision bm25 sparse used before invariants 168/169


def _colliding_pair(model):
    seen = {}
    for i in range(200_000):
        token = f"term{i}"
        index = model._token_to_index(token)
        if index in seen:
            return seen[index], token
        seen[index] = token
    raise AssertionError("no collision found")


def test_terms_sharing_a_small_table_slot_are_distinct_in_the_32_bit_space():
    small = TokenSparseEmbeddingModel(vocab_size=FORMER_SPARSE_VOCAB_SIZE)
    full = TokenSparseEmbeddingModel(vocab_size=2**32)
    first, second = _colliding_pair(small)
    assert small._token_to_index(first) == small._token_to_index(second)
    assert full._token_to_index(first) != full._token_to_index(second)
    assert max(full._token_to_index(f"term{i}") for i in range(1000)) >= FORMER_SPARSE_VOCAB_SIZE
