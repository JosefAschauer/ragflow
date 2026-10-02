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
#  WITHOUT WARRANTIES OF CONDITIONS OF ANY KIND, either express or implied.
#  See the License for the specific language governing permissions and
#  limitations under the License.
#
"""The files-view grouping indicator reads document.artifact_enrichment_version
from the list payload. get_cls_model_fields is the whitelist; omitting the
column means the UI can never see a completed stamp."""


def test_get_cls_model_fields_includes_artifact_enrichment_version():
    from api.db.services.document_service import DocumentService

    names = [getattr(f, "name", None) for f in DocumentService.get_cls_model_fields()]
    assert "artifact_enrichment_version" in names
