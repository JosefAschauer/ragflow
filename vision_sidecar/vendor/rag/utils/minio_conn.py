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

import logging
import ssl
import time
from datetime import datetime
from minio import Minio
from minio.commonconfig import CopySource
from minio.error import S3Error, ServerError, InvalidResponseError
from io import BytesIO
import urllib3
from common.decorator import singleton
from common import settings


def _build_minio_http_client():
    """
    Build an optional urllib3 HTTP client for MinIO when using SSL/TLS.
    Respects MINIO.verify (default True) to allow self-signed certificates
    when set to False.
    """
    verify = settings.MINIO.get("verify", True)
    if verify is True or verify == "true" or verify == "1":
        return None
    return urllib3.PoolManager(cert_reqs=ssl.CERT_NONE)


@singleton
class RAGFlowMinio:
    def __init__(self):
        self.conn = None
        # Use `or None` to convert empty strings to None, ensuring single-bucket
        # mode is truly disabled when not configured
        self.bucket = settings.MINIO.get("bucket", None) or None
        self.prefix_path = settings.MINIO.get("prefix_path", None) or None
        self.__open__()

    @staticmethod
    def use_default_bucket(method):
        def wrapper(self, bucket, *args, **kwargs):
            # If there is a default bucket, use the default bucket
            # but preserve the original bucket identifier so it can be
            # used as a path prefix inside the physical/default bucket.
            original_bucket = bucket
            actual_bucket = self.bucket if self.bucket else bucket
            if self.bucket:
                # pass original identifier forward for use by other decorators
                kwargs["_orig_bucket"] = original_bucket
            return method(self, actual_bucket, *args, **kwargs)

        return wrapper

    @staticmethod
    def use_prefix_path(method):
        def wrapper(self, bucket, fnm=None, *args, **kwargs):
            # Callers address the object as `fnm` (put/rm) or `filename`
            # (get/obj_exist mirror their methods' parameter name). Accept
            # both so keyword-style calls don't lose the argument into
            # **kwargs and crash with a missing-positional TypeError.
            if fnm is None and "filename" in kwargs:
                fnm = kwargs.pop("filename")
            # If a default MINIO bucket is configured, the use_default_bucket
            # decorator will have replaced the `bucket` arg with the physical
            # bucket name and forwarded the original identifier as `_orig_bucket`.
            # Prefer that original identifier when constructing the key path so
            # objects are stored under <physical-bucket>/<identifier>/...
            orig_bucket = kwargs.pop("_orig_bucket", None)

            if self.prefix_path:
                # If a prefix_path is configured, include it and then the identifier
                if orig_bucket:
                    fnm = f"{self.prefix_path}/{orig_bucket}/{fnm}"
                else:
                    fnm = f"{self.prefix_path}/{fnm}"
            else:
                # No prefix_path configured. If orig_bucket exists and the
                # physical bucket equals configured default, use orig_bucket as a path.
                if orig_bucket and bucket == self.bucket:
                    fnm = f"{orig_bucket}/{fnm}"

            return method(self, bucket, fnm, *args, **kwargs)

        return wrapper

    def __open__(self):
        try:
            if self.conn:
                self.__close__()
        except Exception:
            pass

        try:
            secure = settings.MINIO.get("secure", False)
            if isinstance(secure, str):
                secure = secure.lower() in ("true", "1", "yes")
            http_client = _build_minio_http_client()
            self.conn = Minio(
                settings.MINIO["host"],
                access_key=settings.MINIO["user"],
                secret_key=settings.MINIO["password"],
                secure=secure,
                region=settings.MINIO.get("region", None) or None,
                http_client=http_client,
            )
        except Exception:
            logging.exception("Fail to connect %s " % settings.MINIO["host"])

    def __close__(self):
        del self.conn
        self.conn = None

    def health(self):
        """
        Check MinIO service availability.
        """
        try:
            if self.bucket:
                # Single-bucket mode: check bucket exists only (no side effects)
                exists = self.conn.bucket_exists(self.bucket)

                # Historical:
                # - Previously wrote "_health_check" to verify write permissions
                # - Previously auto-created bucket if missing

                return exists
            else:
                # Multi-bucket mode: verify MinIO service connectivity
                self.conn.list_buckets()
                return True
        except (S3Error, ServerError, InvalidResponseError):
            return False
        except Exception as e:
            logging.warning(f"Unexpected error in MinIO health check: {e}")
            return False

    @use_default_bucket
    @use_prefix_path
    def put(self, bucket, fnm, binary, tenant_id=None):
        for _ in range(3):
            try:
                # Note: bucket must already exist - we don't have permission to create buckets
                if not self.bucket and not self.conn.bucket_exists(bucket):
                    self.conn.make_bucket(bucket)

                r = self.conn.put_object(bucket, fnm, BytesIO(binary), len(binary))
                return r
            except Exception:
                logging.exception(f"Fail to put {bucket}/{fnm}:")
                self.__open__()
                time.sleep(1)

    @use_default_bucket
    @use_prefix_path
    def rm(self, bucket, fnm, tenant_id=None):
        try:
            self.conn.remove_object(bucket, fnm)
        except Exception:
            logging.exception(f"Fail to remove {bucket}/{fnm}:")

    @use_default_bucket
    @use_prefix_path
    def get(self, bucket, filename, tenant_id=None):
        for _ in range(1):
            try:
                r = self.conn.get_object(bucket, filename)
                return r.read()
            except S3Error as e:
                if e.code == "NoSuchKey":
                    # Expected-miss class: derived image ids (e.g. the
                    # vision page-unit fallback) probe keys that may never
                    # have been stored. A missing key is a definitive
                    # answer, not a connection fault — reconnecting and
                    # sleeping here only adds latency per miss. A missing
                    # BUCKET is not in this class: it signals a deleted or
                    # misconfigured store and keeps the loud path below.
                    logging.warning("MinIO object missing: %s/%s (%s)", bucket, filename, e.code)
                    return
                logging.exception(f"Fail to get {bucket}/{filename}")
                self.__open__()
                time.sleep(1)
            except Exception:
                logging.exception(f"Fail to get {bucket}/{filename}")
                self.__open__()
                time.sleep(1)
        return

    @use_default_bucket
    @use_prefix_path
    def obj_exist(self, bucket, filename, tenant_id=None):
        try:
            if not self.conn.bucket_exists(bucket):
                return False
            if self.conn.stat_object(bucket, filename):
                return True
            else:
                return False
        except S3Error as e:
            if e.code in ["NoSuchKey", "NoSuchBucket", "ResourceNotFound"]:
                return False
        except Exception:
            logging.exception(f"obj_exist {bucket}/{filename} got exception")
            return False

    @use_default_bucket
    @use_prefix_path
    def obj_missing(self, bucket, filename, tenant_id=None) -> bool:
        """Whether the object is proven absent. ``obj_exist`` (and ``rm``) read a storage error as absence; a
        deletion check must not, so any error other than not-found raises (fork: invariant 208 backfill B2 purge)."""
        try:
            self.conn.stat_object(bucket, filename)
            return False
        except S3Error as e:
            if e.code in ["NoSuchKey", "NoSuchBucket", "ResourceNotFound"]:
                return True
            raise

    @use_default_bucket
    def bucket_exists(self, bucket):
        try:
            if not self.conn.bucket_exists(bucket):
                return False
            else:
                return True
        except S3Error as e:
            if e.code in ["NoSuchKey", "NoSuchBucket", "ResourceNotFound"]:
                return False
        except Exception:
            logging.exception(f"bucket_exist {bucket} got exception")
            return False

    @use_default_bucket
    @use_prefix_path
    def get_presigned_url(self, bucket, fnm, expires, tenant_id=None):
        for _ in range(10):
            try:
                return self.conn.get_presigned_url("GET", bucket, fnm, expires)
            except Exception:
                logging.exception(f"Fail to get_presigned {bucket}/{fnm}:")
                self.__open__()
                time.sleep(1)
        return

    @use_default_bucket
    def remove_bucket(self, bucket, **kwargs):
        orig_bucket = kwargs.pop("_orig_bucket", None)
        try:
            if self.bucket:
                # Single bucket mode: remove objects with prefix
                prefix = ""
                if self.prefix_path:
                    prefix = f"{self.prefix_path}/"
                if orig_bucket:
                    prefix += f"{orig_bucket}/"

                # List objects with prefix
                objects_to_delete = self.conn.list_objects(bucket, prefix=prefix, recursive=True)
                for obj in objects_to_delete:
                    self.conn.remove_object(bucket, obj.object_name)
                # Do NOT remove the physical bucket
            else:
                if self.conn.bucket_exists(bucket):
                    objects_to_delete = self.conn.list_objects(bucket, recursive=True)
                    for obj in objects_to_delete:
                        self.conn.remove_object(bucket, obj.object_name)
                    self.conn.remove_bucket(bucket)
        except Exception:
            logging.exception(f"Fail to remove bucket {bucket}")

    def _resolve_bucket_and_path(self, bucket, fnm):
        if self.bucket:
            if self.prefix_path:
                fnm = f"{self.prefix_path}/{bucket}/{fnm}"
            else:
                fnm = f"{bucket}/{fnm}"
            bucket = self.bucket
        elif self.prefix_path:
            fnm = f"{self.prefix_path}/{fnm}"
        return bucket, fnm

    def _resolve_inventory_bucket_and_prefix(self, bucket=None, prefix=None):
        prefix = (prefix or "").strip("/")
        if self.bucket:
            actual_bucket = self.bucket
            actual_prefix = ""
            if self.prefix_path:
                actual_prefix = self.prefix_path.strip("/")
            if bucket:
                actual_prefix = f"{actual_prefix}/{bucket}".strip("/")
            if prefix:
                actual_prefix = f"{actual_prefix}/{prefix}".strip("/")
            return [(actual_bucket, actual_prefix)]

        actual_prefix = ""
        if self.prefix_path:
            actual_prefix = self.prefix_path.strip("/")
        if prefix:
            actual_prefix = f"{actual_prefix}/{prefix}".strip("/")

        if bucket:
            return [(bucket, actual_prefix)]

        buckets = []
        for bucket_obj in self.conn.list_buckets():
            bucket_name = getattr(bucket_obj, "name", None)
            if bucket_name:
                buckets.append((bucket_name, actual_prefix))
        return buckets

    def _logical_inventory_entry(self, actual_bucket, object_name, requested_bucket=None):
        logical_bucket = actual_bucket
        logical_key = object_name.strip("/")

        if self.bucket:
            logical_bucket = requested_bucket or ""
            logical_key = object_name.strip("/")
            if self.prefix_path:
                prefix_root = self.prefix_path.strip("/")
                if logical_key == prefix_root:
                    logical_key = ""
                elif logical_key.startswith(f"{prefix_root}/"):
                    logical_key = logical_key[len(prefix_root) + 1:]
            if requested_bucket:
                bucket_prefix = f"{requested_bucket.strip('/')}/"
                if logical_key.startswith(bucket_prefix):
                    logical_key = logical_key[len(bucket_prefix):]
                logical_bucket = requested_bucket
            elif "/" in logical_key:
                logical_bucket, logical_key = logical_key.split("/", 1)
        elif self.prefix_path:
            prefix_root = self.prefix_path.strip("/")
            if logical_key == prefix_root:
                logical_key = ""
            elif logical_key.startswith(f"{prefix_root}/"):
                logical_key = logical_key[len(prefix_root) + 1:]

        return logical_bucket, logical_key

    def iter_objects(self, bucket=None, prefix=None, tenant_id=None):
        try:
            bucket_prefixes = self._resolve_inventory_bucket_and_prefix(bucket, prefix)
            for actual_bucket, actual_prefix in bucket_prefixes:
                for obj in self.conn.list_objects(actual_bucket, prefix=actual_prefix or None, recursive=True):
                    object_name = getattr(obj, "object_name", None)
                    if not object_name:
                        continue
                    logical_bucket, logical_key = self._logical_inventory_entry(
                        actual_bucket,
                        object_name,
                        requested_bucket=bucket,
                    )
                    yield {
                        "bucket": logical_bucket,
                        "key": logical_key,
                        "size": getattr(obj, "size", None),
                        "etag": getattr(obj, "etag", None),
                        "last_modified_ts": _datetime_to_timestamp(getattr(obj, "last_modified", None)),
                    }
        except Exception:
            logging.exception("Fail to iterate MinIO objects")
            raise

    def rm_many(self, entries, tenant_id=None):
        removed = 0
        for entry in entries:
            if not entry:
                continue
            bucket, key = entry
            self.rm(bucket, key, tenant_id=tenant_id)
            removed += 1
        return removed

    def copy(self, src_bucket, src_path, dest_bucket, dest_path):
        try:
            src_bucket, src_path = self._resolve_bucket_and_path(src_bucket, src_path)
            dest_bucket, dest_path = self._resolve_bucket_and_path(dest_bucket, dest_path)

            if not self.conn.bucket_exists(dest_bucket):
                self.conn.make_bucket(dest_bucket)

            try:
                self.conn.stat_object(src_bucket, src_path)
            except Exception as e:
                logging.exception(f"Source object not found: {src_bucket}/{src_path}, {e}")
                return False

            self.conn.copy_object(
                dest_bucket,
                dest_path,
                CopySource(src_bucket, src_path),
            )
            return True

        except Exception:
            logging.exception(f"Fail to copy {src_bucket}/{src_path} -> {dest_bucket}/{dest_path}")
            return False

    def move(self, src_bucket, src_path, dest_bucket, dest_path):
        try:
            if self.copy(src_bucket, src_path, dest_bucket, dest_path):
                self.rm(src_bucket, src_path)
                return True
            else:
                logging.error(f"Copy failed, move aborted: {src_bucket}/{src_path}")
                return False
        except Exception:
            logging.exception(f"Fail to move {src_bucket}/{src_path} -> {dest_bucket}/{dest_path}")
            return False


def _datetime_to_timestamp(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.timestamp()
    if hasattr(value, "timestamp"):
        try:
            return value.timestamp()
        except Exception:
            return None
    return None
