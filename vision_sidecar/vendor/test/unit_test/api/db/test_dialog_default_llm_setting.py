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
"""Pin invariant 202 (b): a new chat dialog stores no presence/frequency penalty by default (upstream: 0.7/0.4).

A dialog sends only the values it stores (`_llm_generation_config`), so the default decided whether every uncited
chat request carried 0.7/0.4."""

from api.db.db_models import Dialog


def test_the_dialog_default_has_no_penalties():
    default = Dialog.llm_setting.default
    default = default() if callable(default) else default
    assert default == {"temperature": 0.1, "top_p": 0.3, "max_tokens": 512}
