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
"""Pin the GraphRAG oversized-chunk split guard.

Ingestion can keep a giant table as ONE chunk; without splitting it produces a
prompt that overflows the model context and the whole chunk (all its entities)
is dropped — the 523-skip regression on the TCM corpus. `_split_content_to_token_limit`
must cap every piece at the batch budget, losslessly.
"""
import pytest

from rag.graphrag.general.index import _split_content_to_token_limit
from common.token_utils import num_tokens_from_string


def test_small_content_returned_unchanged():
    text = "A short herb description with a few tokens."
    assert _split_content_to_token_limit(text, 100) == [text]


@pytest.mark.parametrize("max_tokens", [64, 200, 512])
def test_oversized_content_split_under_limit_and_lossless(max_tokens):
    # A big table-like blob, many newline-separated rows, well over max_tokens.
    content = "".join(f"<tr><td>Herb {i}</td><td>enters Kidney channel, clears heat</td></tr>\n" for i in range(4000))
    assert num_tokens_from_string(content) > max_tokens  # precondition: it IS oversized

    pieces = _split_content_to_token_limit(content, max_tokens)

    assert len(pieces) > 1
    # every piece fits the budget (the whole point — no prompt overflow)
    for p in pieces:
        assert num_tokens_from_string(p) <= max_tokens
    # lossless: pieces are contiguous slices that reassemble the original
    assert "".join(pieces) == content


def test_single_line_longer_than_limit_is_hard_split():
    # No newline to snap to: one giant "line" must still be broken to fit.
    content = "x" * 200000
    pieces = _split_content_to_token_limit(content, 128)
    assert len(pieces) > 1
    for p in pieces:
        assert num_tokens_from_string(p) <= 128
    assert "".join(pieces) == content
