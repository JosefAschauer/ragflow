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
"""A length-stopped completion must never look like a finished answer."""
from pathlib import Path

import pytest

from rag.llm.chat_model import LENGTH_NOTIFICATION_CN, LENGTH_NOTIFICATION_EN, Base


@pytest.mark.p1
def test_length_stop_appends_the_visible_notice():
    notice = Base._length_stop(object(), "partial answer")
    assert notice.startswith("partial answer")
    assert LENGTH_NOTIFICATION_EN in notice or LENGTH_NOTIFICATION_CN in notice


@pytest.mark.p1
def test_every_length_finish_reason_site_attaches_the_notice():
    text = (Path(__file__).resolve().parents[4] / "rag/llm/chat_model.py").read_text()
    sites = text.split('finish_reason == "length"')
    assert len(sites) > 3, "expected several provider length-stop branches"
    for fragment in sites[1:]:
        window = fragment[:400]
        assert (
            "_length_stop" in window
            or "LENGTH_NOTIFICATION_EN" in window
            or "LENGTH_NOTIFICATION_CN" in window
        ), window
