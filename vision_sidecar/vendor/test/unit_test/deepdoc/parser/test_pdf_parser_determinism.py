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
"""Invariant 183 (F-D6-2): the DeepDOC parser makes the same language and column decisions on every run."""

import warnings
from pathlib import Path

SOURCE = (Path(__file__).resolve().parents[4] / "deepdoc/parser/pdf_parser.py").read_text()


def test_the_language_samples_are_deterministic():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # pdf_parser pulls model runtimes that warn at import
        from deepdoc.parser.pdf_parser import _stride_sample

    assert _stride_sample(list("abcdefghij"), 5) == list("acegi")
    assert _stride_sample(list("abcdefghij"), 5) == _stride_sample(list("abcdefghij"), 5)
    assert _stride_sample(list("ab"), 30) == list("ab")
    assert _stride_sample([], 3) == []
    # spread over the whole input, not its first k items (150 chars, 100 samples)
    assert _stride_sample(list(range(150)), 100)[-1] == 148


def test_no_unseeded_randomness_remains():
    assert "random.choices(" not in SOURCE
    assert SOURCE.count("KMeans(") == 2
    assert SOURCE.count('KMeans(n_clusters=k, n_init="auto", random_state=0)') == 2
