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
import pytest


@pytest.fixture(autouse=True)
def _no_database_dataset_lookup(monkeypatch):
    """Dealer.retrieval resolves the datasets' language (invariant 181, F-Q-14) through
    KnowledgebaseService.get_by_ids. Unit tests must not reach the database: by default no
    dataset is found (English default). A test that needs datasets patches it itself."""
    from api.db.services.knowledgebase_service import KnowledgebaseService

    monkeypatch.setattr(KnowledgebaseService, "get_by_ids", lambda pids, cols=None: [])
