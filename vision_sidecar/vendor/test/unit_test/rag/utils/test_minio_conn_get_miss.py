#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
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
"""
Pinning tests for RAGFlowMinio.get on missing keys.

A NoSuchKey/NoSuchBucket S3Error is a definitive answer (the object does not
exist), not a connection fault. Derived image ids — e.g. the vision
page-unit fallback `vision::<doc_id>::<page>` — probe keys that may never
have been stored (text-only docs have no page renders), so a miss is an
expected outcome on the chat path. `get` must return None immediately:
no client reconnect, no 1-second sleep, no ERROR-level traceback.
Connection-shaped failures keep the reconnect-and-sleep behavior.
"""

import logging
from unittest.mock import MagicMock, patch

from minio.error import S3Error


def _ragflow_minio_cls():
    """Unwrap the @singleton factory to reach the underlying class."""
    import common.settings  # noqa: F401  — break the settings↔storage import cycle
    from rag.utils.minio_conn import RAGFlowMinio

    for cell in RAGFlowMinio.__closure__:
        if isinstance(cell.cell_contents, type):
            return cell.cell_contents
    raise AssertionError("RAGFlowMinio class not found in singleton closure")


def _bare_instance(cls):
    obj = object.__new__(cls)
    obj.conn = MagicMock()
    obj.bucket = None
    obj.prefix_path = None
    obj.__open__ = MagicMock(name="__open__")
    return obj


def _s3_error(code):
    return S3Error(
        code=code,
        message="test",
        resource="/b/k",
        request_id="rid",
        host_id="hid",
        response=MagicMock(),
    )


class TestGetMissingKey:
    def test_no_such_key_returns_none_without_reconnect_or_sleep(self, caplog):
        cls = _ragflow_minio_cls()
        obj = _bare_instance(cls)
        obj.conn.get_object.side_effect = _s3_error("NoSuchKey")

        with patch("rag.utils.minio_conn.time.sleep") as mock_sleep:
            with caplog.at_level(logging.WARNING, logger="root"):
                result = cls.get(obj, "kb-bucket", "missing-object")

        assert result is None
        obj.__open__.assert_not_called()
        mock_sleep.assert_not_called()
        assert any("MinIO object missing" in r.message for r in caplog.records)
        assert not any(r.levelno >= logging.ERROR for r in caplog.records)

    def test_no_such_bucket_keeps_reconnect_and_sleep(self):
        # A missing bucket signals a deleted/misconfigured store, not an
        # expected content miss — it must keep the loud reconnect path.
        cls = _ragflow_minio_cls()
        obj = _bare_instance(cls)
        obj.conn.get_object.side_effect = _s3_error("NoSuchBucket")

        with patch("rag.utils.minio_conn.time.sleep") as mock_sleep:
            result = cls.get(obj, "kb-bucket", "missing-object")

        assert result is None
        obj.__open__.assert_called_once()
        mock_sleep.assert_called_once()

    def test_other_s3_error_keeps_reconnect_and_sleep(self):
        cls = _ragflow_minio_cls()
        obj = _bare_instance(cls)
        obj.conn.get_object.side_effect = _s3_error("InternalError")

        with patch("rag.utils.minio_conn.time.sleep") as mock_sleep:
            result = cls.get(obj, "kb-bucket", "some-object")

        assert result is None
        obj.__open__.assert_called_once()
        mock_sleep.assert_called_once()

    def test_generic_exception_keeps_reconnect_and_sleep(self):
        cls = _ragflow_minio_cls()
        obj = _bare_instance(cls)
        obj.conn.get_object.side_effect = ConnectionError("boom")

        with patch("rag.utils.minio_conn.time.sleep") as mock_sleep:
            result = cls.get(obj, "kb-bucket", "some-object")

        assert result is None
        obj.__open__.assert_called_once()
        mock_sleep.assert_called_once()
