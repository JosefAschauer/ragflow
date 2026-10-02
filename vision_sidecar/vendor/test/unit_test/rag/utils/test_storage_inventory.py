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

from __future__ import annotations

import datetime
import inspect
from types import SimpleNamespace

import opendal

from common import settings as _settings  # noqa: F401
from rag.utils.encrypted_storage import EncryptedStorageWrapper
from rag.utils.gcs_conn import RAGFlowGCS
from rag.utils.minio_conn import RAGFlowMinio
from rag.utils.opendal_conn import OpenDALStorage
from rag.utils.s3_conn import RAGFlowS3


def _singleton_class(singleton_factory):
    for cell in singleton_factory.__closure__ or []:
        if inspect.isclass(cell.cell_contents):
            return cell.cell_contents
    raise AssertionError("Could not recover singleton class")


def _raw_instance(singleton_factory):
    cls = _singleton_class(singleton_factory)
    return object.__new__(cls)


def test_minio_iter_objects_returns_logical_bucket_and_key_for_default_bucket_mode():
    inst = _raw_instance(RAGFlowMinio)
    inst.bucket = "shared"
    inst.prefix_path = "root"
    inst.conn = SimpleNamespace(
        list_objects=lambda bucket, prefix=None, recursive=True: [
            SimpleNamespace(
                object_name="root/kb-1/a.jpg",
                size=11,
                etag="etag-a",
                last_modified=datetime.datetime(2026, 4, 16, 12, 0, 0),
            ),
            SimpleNamespace(
                object_name="root/kb-2/b.jpg",
                size=12,
                etag="etag-b",
                last_modified=datetime.datetime(2026, 4, 16, 12, 1, 0),
            ),
        ],
        list_buckets=lambda: [SimpleNamespace(name="shared")],
    )

    entries = list(inst.iter_objects())

    assert entries == [
        {
            "bucket": "kb-1",
            "key": "a.jpg",
            "size": 11,
            "etag": "etag-a",
            "last_modified_ts": datetime.datetime(2026, 4, 16, 12, 0, 0).timestamp(),
        },
        {
            "bucket": "kb-2",
            "key": "b.jpg",
            "size": 12,
            "etag": "etag-b",
            "last_modified_ts": datetime.datetime(2026, 4, 16, 12, 1, 0).timestamp(),
        },
    ]


def test_minio_rm_many_deletes_each_logical_entry():
    inst = _raw_instance(RAGFlowMinio)
    calls = []
    inst.rm = lambda bucket, key, tenant_id=None: calls.append((bucket, key, tenant_id))

    removed = inst.rm_many([("kb-1", "a.jpg"), ("kb-2", "b.jpg")], tenant_id="tenant-1")

    assert removed == 2
    assert calls == [
        ("kb-1", "a.jpg", "tenant-1"),
        ("kb-2", "b.jpg", "tenant-1"),
    ]


def test_s3_iter_objects_maps_prefixed_default_bucket_keys_back_to_logical_identity():
    class FakeS3Client:
        def __init__(self):
            self.calls = []

        def list_objects_v2(self, **params):
            self.calls.append(params)
            return {
                "Contents": [
                    {
                        "Key": "root/kb-1/a.jpg",
                        "Size": 99,
                        "ETag": '"etag-a"',
                        "LastModified": datetime.datetime(2026, 4, 16, 12, 0, 0),
                    }
                ],
                "IsTruncated": False,
            }

    inst = _raw_instance(RAGFlowS3)
    client = FakeS3Client()
    inst.conn = [client]
    inst.bucket = "shared"
    inst.prefix_path = "root"

    entries = list(inst.iter_objects(bucket="kb-1"))

    assert client.calls == [{"Bucket": "shared", "Prefix": "root/kb-1"}]
    assert entries == [
        {
            "bucket": "kb-1",
            "key": "a.jpg",
            "size": 99,
            "etag": "etag-a",
            "last_modified_ts": datetime.datetime(2026, 4, 16, 12, 0, 0).timestamp(),
        }
    ]


def test_gcs_iter_objects_parses_folder_style_keys_into_logical_bucket_and_key():
    inst = _raw_instance(RAGFlowGCS)
    inst.bucket_name = "physical-bucket"

    class FakeClient:
        def list_blobs(self, bucket_name, prefix=None):
            assert bucket_name == "physical-bucket"
            assert prefix is None
            return [
                SimpleNamespace(
                    name="kb-1/a.jpg",
                    size=1,
                    etag="etag-a",
                    updated=datetime.datetime(2026, 4, 16, 12, 0, 0),
                ),
                SimpleNamespace(
                    name="kb-2/b.jpg",
                    size=2,
                    etag="etag-b",
                    updated=datetime.datetime(2026, 4, 16, 12, 1, 0),
                ),
            ]

    inst.client = FakeClient()

    entries = list(inst.iter_objects())

    assert entries == [
        {
            "bucket": "kb-1",
            "key": "a.jpg",
            "size": 1,
            "etag": "etag-a",
            "last_modified_ts": datetime.datetime(2026, 4, 16, 12, 0, 0).timestamp(),
        },
        {
            "bucket": "kb-2",
            "key": "b.jpg",
            "size": 2,
            "etag": "etag-b",
            "last_modified_ts": datetime.datetime(2026, 4, 16, 12, 1, 0).timestamp(),
        },
    ]


def test_gcs_iter_objects_with_bucket_and_no_prefix_uses_bucket_folder_prefix():
    inst = _raw_instance(RAGFlowGCS)
    inst.bucket_name = "physical-bucket"

    class FakeClient:
        def __init__(self):
            self.calls = []

        def list_blobs(self, bucket_name, prefix=None):
            self.calls.append((bucket_name, prefix))
            return [
                SimpleNamespace(
                    name="kb-1/a.jpg",
                    size=1,
                    etag="etag-a",
                    updated=datetime.datetime(2026, 4, 16, 12, 0, 0),
                )
            ]

    inst.client = FakeClient()

    entries = list(inst.iter_objects(bucket="kb-1"))

    assert inst.client.calls == [("physical-bucket", "kb-1")]
    assert entries == [
        {
            "bucket": "kb-1",
            "key": "a.jpg",
            "size": 1,
            "etag": "etag-a",
            "last_modified_ts": datetime.datetime(2026, 4, 16, 12, 0, 0).timestamp(),
        }
    ]


def test_opendal_iter_objects_and_rm_many_follow_bucket_key_contract():
    inst = _raw_instance(OpenDALStorage)
    inst._operator = opendal.Operator("memory")
    inst._scheme = "memory"

    inst.put("kb-1", "a.jpg", b"abc")
    inst.put("kb-2", "b.jpg", b"def")

    entries = sorted(list(inst.iter_objects()), key=lambda item: (item["bucket"], item["key"]))

    assert [(entry["bucket"], entry["key"], entry["size"]) for entry in entries] == [
        ("kb-1", "a.jpg", 3),
        ("kb-2", "b.jpg", 3),
    ]

    removed = inst.rm_many([("kb-1", "a.jpg"), ("kb-2", "b.jpg")])

    assert removed == 2
    assert inst.obj_exist("kb-1", "a.jpg") is False
    assert inst.obj_exist("kb-2", "b.jpg") is False


def test_encrypted_storage_wrapper_passes_inventory_calls_through():
    class FakeStorage:
        def iter_objects(self, bucket=None, prefix=None, tenant_id=None):
            return iter([{"bucket": bucket or "kb-1", "key": prefix or "a.jpg"}])

        def rm_many(self, entries, tenant_id=None):
            self.entries = list(entries)
            self.tenant_id = tenant_id
            return len(self.entries)

    wrapper = object.__new__(EncryptedStorageWrapper)
    wrapper.storage_impl = FakeStorage()
    wrapper.encryption_enabled = True

    entries = list(wrapper.iter_objects(bucket="kb-1", prefix="a.jpg", tenant_id="tenant-1"))
    removed = wrapper.rm_many([("kb-1", "a.jpg")], tenant_id="tenant-1")

    assert entries == [{"bucket": "kb-1", "key": "a.jpg"}]
    assert removed == 1
    assert wrapper.storage_impl.entries == [("kb-1", "a.jpg")]
    assert wrapper.storage_impl.tenant_id == "tenant-1"
