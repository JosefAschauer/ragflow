#
#  Copyright 2024 The InfiniFlow Authors. All Rights Reserved.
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
import asyncio
import base64
import copy
import logging
import re
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import ClassVar

logger = logging.getLogger(__name__)

import xxhash
from peewee import JOIN, fn

from api.db import KNOWLEDGEBASE_FOLDER_NAME, SKILLS_FOLDER_NAME, FileType
from api.db.db_models import DB, Document, File, File2Document, Knowledgebase, Task
from api.db.services import duplicate_name
from api.db.services.common_service import CommonService, retry_deadlock_operation
from api.db.services.document_service import DocumentService
from api.db.services.file2document_service import File2DocumentService
from api.db.services.knowledgebase_service import KnowledgebaseService
from api.db.services.task_service import TaskService
from api.utils.file_utils import filename_type, read_potential_broken_pdf, sanitize_path, thumbnail_img
from common import settings
from common.constants import MAXIMUM_PAGE_NUMBER, FileSource, ParserType
from common.misc_utils import get_uuid
from common.ssrf_guard import assert_url_is_safe
from common.time_utils import current_timestamp, datetime_format
from rag.utils.ocr_config import normalize_ocr_config
from rag.llm.cv_model import GptV4
from rag.nlp.delim import DEFAULT_DELIMITER


class FileService(CommonService):
    # Service class for managing file operations and storage
    model = File

    @classmethod
    @DB.connection_context()
    def get_by_pf_id(cls, tenant_id, pf_id, page_number, items_per_page, orderby, desc, keywords, exclude_skills):
        # Get files by parent folder ID with pagination and filtering
        # Args:
        #     tenant_id: ID of the tenant
        #     pf_id: Parent folder ID
        #     page_number: Page number for pagination
        #     items_per_page: Number of items per page
        #     orderby: Field to order by
        #     desc: Boolean indicating descending order
        #     keywords: Search keywords
        #     exclude_skills: Whether to exclude the skills folder directly under pf_id
        # Returns:
        #     Tuple of (file_list, total_count)
        if keywords:
            # Keyword search covers the whole subtree under pf_id so files and
            # folders nested in sub-folders can be found too.
            subtree_ids = cls.get_subtree_ids(tenant_id, pf_id)
            files = cls.model.select().where(
                (cls.model.tenant_id == tenant_id), (cls.model.parent_id.in_(subtree_ids)), (fn.LOWER(cls.model.name).contains(keywords.lower())), ~(cls.model.id == pf_id)
            )
        else:
            files = cls.model.select().where((cls.model.tenant_id == tenant_id), (cls.model.parent_id == pf_id), ~(cls.model.id == pf_id))
        if exclude_skills:
            files = files.where(~((cls.model.parent_id == pf_id) & (cls.model.name == SKILLS_FOLDER_NAME)))
        count = files.count()
        if desc:
            files = files.order_by(cls.model.getter_by(orderby).desc())
        else:
            files = files.order_by(cls.model.getter_by(orderby).asc())

        files = files.paginate(page_number, items_per_page)

        res_files = list(files.dicts())
        # Deduplicate by file ID as a safety net against any leftover duplicate rows
        # (e.g. duplicate 'skills' or '.knowledgebase' folders created by race conditions).
        seen_ids = set()
        unique_files = []
        for file in res_files:
            if file["id"] not in seen_ids:
                seen_ids.add(file["id"])
                unique_files.append(file)
        res_files = unique_files
        for file in res_files:
            if file["type"] == FileType.FOLDER.value:
                file["size"] = cls.get_folder_size(file["id"])
                file["kbs_info"] = []
                children = list(
                    cls.model.select()
                    .where(
                        (cls.model.tenant_id == tenant_id),
                        (cls.model.parent_id == file["id"]),
                        ~(cls.model.id == file["id"]),
                    )
                    .dicts()
                )
                file["has_child_folder"] = any(value["type"] == FileType.FOLDER.value for value in children)
                continue
            kbs_info = cls.get_kb_id_by_file_id(file["id"])
            file["kbs_info"] = kbs_info

        return res_files, count

    @classmethod
    @DB.connection_context()
    def get_subtree_ids(cls, tenant_id, pf_id):
        # Return pf_id itself plus the IDs of all entries nested under it
        # (folders and files), used to scope recursive keyword searches.
        rows = list(cls.model.select(cls.model.id, cls.model.parent_id).where(cls.model.tenant_id == tenant_id).dicts())
        children = {}
        for row in rows:
            children.setdefault(row["parent_id"], []).append(row["id"])

        ids = [pf_id]
        in_tree = {pf_id}
        queue = deque([pf_id])
        while queue:
            current = queue.popleft()
            for child in children.get(current, []):
                if child in in_tree:
                    continue
                in_tree.add(child)
                ids.append(child)
                queue.append(child)
        return ids

    @classmethod
    @DB.connection_context()
    def get_kb_id_by_file_id(cls, file_id):
        # Get dataset IDs associated with a file
        # Args:
        #     file_id: File ID
        # Returns:
        #     List of dictionaries containing dataset IDs and names
        kbs = (
            cls.model.select(*[Knowledgebase.id, Knowledgebase.name, File2Document.document_id])
            .join(File2Document, on=(File2Document.file_id == file_id))
            .join(Document, on=(File2Document.document_id == Document.id))
            .join(Knowledgebase, on=(Knowledgebase.id == Document.kb_id))
            .where(cls.model.id == file_id)
        )
        if not kbs:
            return []
        kbs_info_list = []
        for kb in list(kbs.dicts()):
            kbs_info_list.append({"kb_id": kb["id"], "kb_name": kb["name"], "document_id": kb["document_id"]})
        return kbs_info_list

    @classmethod
    @DB.connection_context()
    def get_by_pf_id_name(cls, id, name):
        # Get file by parent folder ID and name
        # Args:
        #     id: Parent folder ID
        #     name: File name
        # Returns:
        #     File object or None if not found
        file = cls.model.select().where((cls.model.parent_id == id) & (cls.model.name == name))
        if file.count():
            e, file = cls.get_by_id(file[0].id)
            if not e:
                raise RuntimeError("Database error (File retrieval)!")
            return file
        return None

    @classmethod
    @DB.connection_context()
    def get_id_list_by_id(cls, id, name, count, res):
        # Recursively get list of file IDs by traversing folder structure
        # Args:
        #     id: Starting folder ID
        #     name: List of folder names to traverse
        #     count: Current depth in traversal
        #     res: List to store results
        # Returns:
        #     List of file IDs
        if count < len(name):
            file = cls.get_by_pf_id_name(id, name[count])
            if file:
                res.append(file.id)
                return cls.get_id_list_by_id(file.id, name, count + 1, res)
            else:
                return res
        else:
            return res

    @classmethod
    @DB.connection_context()
    def get_all_innermost_file_ids(cls, folder_id, result_ids):
        # Get IDs of all files in the deepest level of folders
        # Args:
        #     folder_id: Starting folder ID
        #     result_ids: List to store results
        # Returns:
        #     List of file IDs
        subfiles = cls.model.select().where((cls.model.parent_id == folder_id) & (cls.model.id != folder_id))
        for subfile in subfiles:
            if subfile.type == FileType.FOLDER.value:
                cls.get_all_innermost_file_ids(subfile.id, result_ids)
            else:
                result_ids.append(subfile.id)
        return result_ids

    @classmethod
    @DB.connection_context()
    def get_all_file_ids_by_tenant_id(cls, tenant_id):
        fields = [cls.model.id]
        files = cls.model.select(*fields).where(cls.model.tenant_id == tenant_id)
        files = files.order_by(cls.model.create_time.asc())
        offset, limit = 0, 100
        res = []
        while True:
            file_batch = files.offset(offset).limit(limit)
            _temp = list(file_batch.dicts())
            if not _temp:
                break
            res.extend(_temp)
            offset += limit
        return res

    @classmethod
    @DB.connection_context()
    def create_folder(cls, file, parent_id, name, count, tenant_id, created_by):
        # Recursively create folder structure
        # Args:
        #     file: Current file object
        #     parent_id: Parent folder ID
        #     name: List of folder names to create
        #     count: Current depth in creation
        #     tenant_id: Tenant ID
        #     created_by: Created by user ID
        # Returns:
        #     Created file object
        if count > len(name) - 2:
            return file
        else:
            file = cls.insert(
                {"id": get_uuid(), "parent_id": parent_id, "tenant_id": tenant_id, "created_by": created_by, "name": name[count], "location": "", "size": 0, "type": FileType.FOLDER.value}
            )
            return cls.create_folder(file, file.id, name, count + 1, tenant_id, created_by)

    @classmethod
    @DB.connection_context()
    def is_parent_folder_exist(cls, parent_id):
        # Check if parent folder exists
        # Args:
        #     parent_id: Parent folder ID
        # Returns:
        #     Boolean indicating if folder exists
        parent_files = cls.model.select().where(cls.model.id == parent_id)
        return bool(parent_files.count())

    @classmethod
    @DB.connection_context()
    def get_root_folder(cls, tenant_id):
        # Get or create root folder for tenant
        # Args:
        #     tenant_id: Tenant ID
        # Returns:
        #     Root folder dictionary
        for file in cls.model.select().where((cls.model.tenant_id == tenant_id), (cls.model.parent_id == cls.model.id)):
            return file.to_dict()

        file_id = get_uuid()
        file = {
            "id": file_id,
            "parent_id": file_id,
            "tenant_id": tenant_id,
            "created_by": tenant_id,
            "name": "/",
            "type": FileType.FOLDER.value,
            "size": 0,
            "location": "",
        }
        cls.save(**file)
        return file

    @classmethod
    @DB.connection_context()
    def get_kb_folder(cls, tenant_id):
        # Get dataset folder for tenant
        # Args:
        #     tenant_id: Tenant ID
        # Returns:
        #     Knowledge base folder dictionary
        root_folder = cls.get_root_folder(tenant_id)
        root_id = root_folder["id"]
        kb_folder = cls.model.select().where((cls.model.tenant_id == tenant_id), (cls.model.parent_id == root_id), (cls.model.name == KNOWLEDGEBASE_FOLDER_NAME)).first()
        if not kb_folder:
            kb_folder = cls.new_a_file_from_kb(tenant_id, KNOWLEDGEBASE_FOLDER_NAME, root_id)
            return kb_folder
        return kb_folder.to_dict()

    @classmethod
    @DB.connection_context()
    def new_a_file_from_kb(cls, tenant_id, name, parent_id, ty=FileType.FOLDER.value, size=0, location=""):
        # Create a new file from dataset, or return the existing one.
        # Includes deduplication to handle race conditions where concurrent
        # requests may have created duplicate entries.
        # Args:
        #     tenant_id: Tenant ID
        #     name: File name
        #     parent_id: Parent folder ID
        #     ty: File type
        #     size: File size
        #     location: File location
        # Returns:
        #     Created or existing file dictionary
        existing = list(cls.model.select().where((cls.model.tenant_id == tenant_id) & (cls.model.parent_id == parent_id) & (cls.model.name == name)).order_by(cls.model.create_time.asc()))
        if existing:
            if len(existing) > 1:
                logger.warning(
                    "Found %d duplicate entries named '%s' under parent %s, keeping only the first",
                    len(existing),
                    name,
                    parent_id,
                )
                keep_id = existing[0].id
                with DB.atomic():
                    for dup in existing[1:]:
                        File.update(parent_id=keep_id).where(File.parent_id == dup.id).execute()
                        cls.delete_by_id(dup.id)
            return existing[0].to_dict()
        file = {
            "id": get_uuid(),
            "parent_id": parent_id,
            "tenant_id": tenant_id,
            "created_by": tenant_id,
            "name": name,
            "type": ty,
            "size": size,
            "location": location,
            "source_type": FileSource.KNOWLEDGEBASE,
        }
        cls.save(**file)
        return file

    @classmethod
    @DB.connection_context()
    def init_skills_folder(cls, root_id, tenant_id):
        # Initialize skills folder if not exists.
        # Deduplicates duplicate entries that may have been created
        # by concurrent race conditions (TOCTOU).
        # Args:
        #     root_id: Root folder ID
        #     tenant_id: Tenant ID
        existing = list(cls.model.select().where((cls.model.name == SKILLS_FOLDER_NAME) & (cls.model.parent_id == root_id) & (cls.model.tenant_id == tenant_id)).order_by(cls.model.create_time.asc()))
        if existing:
            if len(existing) > 1:
                logger.warning(
                    "Found %d duplicate '%s' folders under root %s, keeping only the first",
                    len(existing),
                    SKILLS_FOLDER_NAME,
                    root_id,
                )
                keep_id = existing[0].id
                with DB.atomic():
                    for dup in existing[1:]:
                        cls.model.update(parent_id=keep_id).where(cls.model.parent_id == dup.id).execute()
                        cls.delete_by_id(dup.id)
            return
        file_id = get_uuid()
        file = {
            "id": file_id,
            "parent_id": root_id,
            "tenant_id": tenant_id,
            "created_by": tenant_id,
            "name": SKILLS_FOLDER_NAME,
            "type": FileType.FOLDER.value,
            "size": 0,
            "location": "",
        }
        cls.save(**file)

    @classmethod
    @DB.connection_context()
    def init_knowledgebase_docs(cls, root_id, tenant_id):
        # Initialize dataset documents.
        # Deduplicates duplicate entries that may have been created
        # by concurrent race conditions (TOCTOU).
        # Args:
        #     root_id: Root folder ID
        #     tenant_id: Tenant ID
        existing = list(
            cls.model.select().where((cls.model.name == KNOWLEDGEBASE_FOLDER_NAME) & (cls.model.parent_id == root_id) & (cls.model.tenant_id == tenant_id)).order_by(cls.model.create_time.asc())
        )
        if existing:
            if len(existing) > 1:
                logger.warning(
                    "Found %d duplicate '%s' folders under root %s, keeping only the first",
                    len(existing),
                    KNOWLEDGEBASE_FOLDER_NAME,
                    root_id,
                )
                keep_id = existing[0].id
                with DB.atomic():
                    for dup in existing[1:]:
                        cls.model.update(parent_id=keep_id).where(cls.model.parent_id == dup.id).execute()
                        cls.delete_by_id(dup.id)
            return
        folder = cls.new_a_file_from_kb(tenant_id, KNOWLEDGEBASE_FOLDER_NAME, root_id)

        # Read to the end first: the resolution below runs its own transaction on this connection.
        for kb in list(Knowledgebase.select(Knowledgebase.id).where(Knowledgebase.tenant_id == tenant_id)):
            # RC-126 G-3: by the name under the dataset's row lock; a dataset deleted since the read gets no folder.
            kb_folder = cls.dataset_folder(kb.id, folder["id"])
            if kb_folder is None:
                continue
            for doc in DocumentService.query(kb_id=kb.id):
                FileService.add_file_from_kb(doc.to_dict(), kb_folder["id"], tenant_id)

    @classmethod
    @DB.connection_context()
    def get_parent_folder(cls, file_id):
        # Get parent folder of a file
        # Args:
        #     file_id: File ID
        # Returns:
        #     Parent folder object
        file = cls.model.select().where(cls.model.id == file_id)
        if file.count():
            e, file = cls.get_by_id(file[0].parent_id)
            if not e:
                raise RuntimeError("Database error (File retrieval)!")
        else:
            raise RuntimeError("Database error (File doesn't exist)!")
        return file

    @classmethod
    @DB.connection_context()
    def get_all_parent_folders(cls, start_id):
        # Get all parent folders in path
        # Args:
        #     start_id: Starting file ID
        # Returns:
        #     List of parent folder objects
        parent_folders = []
        current_id = start_id
        while current_id:
            e, file = cls.get_by_id(current_id)
            if e and file.parent_id != file.id:
                parent_folders.append(file)
                current_id = file.parent_id
            else:
                parent_folders.append(file)
                break
        return parent_folders

    @classmethod
    @DB.connection_context()
    def insert(cls, file):
        # Insert a new file record
        # Args:
        #     file: File data dictionary
        # Returns:
        #     Created file object
        if not cls.save(**file):
            raise RuntimeError("Database error (File)!")
        return File(**file)

    @classmethod
    @DB.connection_context()
    def delete(cls, file):
        return cls.delete_by_id(file.id)

    @classmethod
    @DB.connection_context()
    def delete_by_pf_id(cls, folder_id):
        return cls.model.delete().where(cls.model.parent_id == folder_id).execute()

    @classmethod
    @DB.connection_context()
    def delete_folder_by_pf_id(cls, user_id, folder_id):
        try:
            files = cls.model.select().where((cls.model.tenant_id == user_id) & (cls.model.parent_id == folder_id))
            for file in files:
                cls.delete_folder_by_pf_id(user_id, file.id)
            return (cls.model.delete().where((cls.model.tenant_id == user_id) & (cls.model.id == folder_id)).execute(),)
        except Exception:
            logger.exception("delete_folder_by_pf_id")
            raise RuntimeError("Database error (File retrieval)!")

    @classmethod
    @DB.connection_context()
    def get_file_count(cls, tenant_id):
        files = cls.model.select(cls.model.id).where(cls.model.tenant_id == tenant_id)
        return len(files)

    @classmethod
    @DB.connection_context()
    def get_folder_size(cls, folder_id):
        size = 0

        def dfs(parent_id):
            nonlocal size
            for f in cls.model.select(*[cls.model.id, cls.model.size, cls.model.type]).where(cls.model.parent_id == parent_id, cls.model.id != parent_id):
                size += f.size
                if f.type == FileType.FOLDER.value:
                    dfs(f.id)

        dfs(folder_id)
        return size

    @classmethod
    @DB.connection_context()
    def add_file_from_kb(cls, doc, kb_folder_id, tenant_id):
        for _ in File2DocumentService.get_by_document_id(doc["id"]):
            return
        file = {
            "id": get_uuid(),
            "parent_id": kb_folder_id,
            "tenant_id": tenant_id,
            "created_by": tenant_id,
            "name": doc["name"],
            "type": doc["type"],
            "size": doc["size"],
            "location": doc["location"],
            "source_type": FileSource.KNOWLEDGEBASE,
        }
        cls.save(**file)
        File2DocumentService.save(id=get_uuid(), file_id=file["id"], document_id=doc["id"])

    @classmethod
    @DB.connection_context()
    def move_file(cls, file_ids, folder_id):
        try:
            cls.filter_update((cls.model.id << file_ids,), {"parent_id": folder_id})
        except Exception:
            logger.exception("move_file")
            raise RuntimeError("Database error (File move)!")

    @staticmethod
    def _remove_verified(bucket, key) -> bool:
        """Remove an object and report whether it is gone. MinIO and S3 ``rm`` swallow errors and return ``None``."""
        storage = settings.STORAGE_IMPL
        try:
            storage.rm(bucket, key)
        except Exception:
            logger.exception("RC-146: rm (%s, %s) raised", bucket, key)
        try:
            return not storage.obj_exist(bucket, key)
        except Exception:
            logger.exception("RC-146: could not confirm removal of (%s, %s)", bucket, key)
            return False

    @classmethod
    def _copy_object_verified(cls, src_bucket, src_key, dst_bucket, dst_key) -> str:
        """Copy an object server-side, falling back to get + put; success is checked on the destination, never inferred
        from a return value. Returns ``copied``, ``copy-failed`` or ``copy-failed-object-kept``."""
        storage = settings.STORAGE_IMPL
        if not storage.obj_exist(src_bucket, src_key):
            return "copy-failed"
        copy_fn = getattr(storage, "copy", None)
        if copy_fn is not None:
            try:
                if copy_fn(src_bucket, src_key, dst_bucket, dst_key) and storage.obj_exist(dst_bucket, dst_key):
                    return "copied"
            except Exception:
                logger.exception("RC-146: copy (%s, %s) -> (%s, %s) raised; falling back to get + put", src_bucket, src_key, dst_bucket, dst_key)
        try:
            blob = storage.get(src_bucket, src_key)
            if blob:
                storage.put(dst_bucket, dst_key, blob)
                back = storage.get(dst_bucket, dst_key)
                if back is not None and len(back) == len(blob):
                    return "copied"
        except Exception:
            logger.exception("RC-146: get + put (%s, %s) -> (%s, %s) raised", src_bucket, src_key, dst_bucket, dst_key)
        if storage.obj_exist(dst_bucket, dst_key) and not cls._remove_verified(dst_bucket, dst_key):
            return "copy-failed-object-kept"
        return "copy-failed"

    @classmethod
    def link_dataset_file(cls, file, kb, user_id) -> str:
        """RC-146 (U1): link a ``knowledgebase`` File into dataset ``kb`` as a dataset copy written the way an upload
        writes: the owner document's object is copied to a key free in ``kb``, and the copy gets its own Document, its
        own File row under ``kb``'s folder, and its own mapping (invariant I1: a ``knowledgebase`` File has exactly one
        mapping; the blob is at ``(document.kb_id, document.location)``). The copy carries the owner's ``ocr_override``
        (a fact about the file); every other parser key comes from ``kb`` (operator decision 2026-11-15).

        Returns the outcome state, also logged: ``linked``, ``skipped-owner-dataset``, ``source-not-single-owner``,
        ``copy-failed``, ``copy-failed-object-kept``, ``rows-failed``, ``rows-failed-object-kept``.
        Design: docs/develop/rfc_rc146_147_linked_files_port.md §3."""

        def outcome(state, **extra):
            log = logger.info if state in ("linked", "skipped-owner-dataset") else logger.error
            log("RC-146 link %s: file=%s target=%s %s", state, file.id, kb.id, extra)
            return state

        links = File2DocumentService.get_by_file_id(file.id)
        if len(links) != 1:
            return outcome("source-not-single-owner", mappings=len(links))
        ok, owner = DocumentService.get_by_id(links[0].document_id)
        if not ok or owner.create_time > file.create_time:
            return outcome("source-not-single-owner", owner=links[0].document_id)
        try:
            if DocumentService.key_named_by_other_document(owner.kb_id, owner.location, (owner.id,)):
                return outcome("source-not-single-owner", owner=owner.id, reason="key named by another document")
        except Exception:
            logger.exception("RC-146: owner key check failed for file %s", file.id)
            return outcome("source-not-single-owner", owner=owner.id, reason="key check failed")
        if owner.kb_id == kb.id:
            return outcome("skipped-owner-dataset", owner=owner.id)

        # Target folder: the upload's own sequence (upload_document), so the copy's File row sits where an upload's would.
        root_folder = cls.get_root_folder(user_id)
        cls.init_knowledgebase_docs(root_folder["id"], user_id)
        kb_root_folder = cls.get_kb_folder(user_id)
        # RC-126 G-3: resolved under the dataset's row lock by the name read there, not by this copy's name.
        kb_folder = cls.dataset_folder(kb.id, kb_root_folder["id"])
        if kb_folder is None:
            return outcome("rows-failed", owner=owner.id, reason="dataset not found")

        name = duplicate_name(DocumentService.query, name=file.name, kb_id=kb.id)
        key = ""
        if owner.location:
            key = name
            while settings.STORAGE_IMPL.obj_exist(kb.id, key) or DocumentService.key_named_by_other_document(kb.id, key):
                key += "_"

        parser_config = copy.deepcopy(kb.parser_config or {})
        # Carry the owner's override only when it is one the OCR resolver honours (an object whose normalised mode is
        # not "inherit", rag/utils/ocr_config.py resolve_ocr_config); carried as stored, replacing the target's whole.
        # An absent, null, non-object or inherit override carries nothing, so it never wipes the target's own.
        override = (owner.parser_config or {}).get("ocr_override")
        if isinstance(override, dict) and normalize_ocr_config(override)["mode"] != "inherit":
            parser_config["ocr_override"] = copy.deepcopy(override)
        doc_id, file_id = get_uuid(), get_uuid()
        doc = {
            "id": doc_id,
            "kb_id": kb.id,
            "parser_id": cls.get_parser(file.type, name, kb.parser_id),
            "pipeline_id": kb.pipeline_id,
            "parser_config": parser_config,
            "created_by": user_id,
            "type": file.type,
            "name": name,
            "suffix": Path(name).suffix.lstrip("."),
            "location": key,
            "size": owner.size,
            "content_hash": owner.content_hash or "",
        }
        file_row = {
            "id": file_id,
            "parent_id": kb_folder["id"],
            "tenant_id": kb.tenant_id,
            "created_by": kb.tenant_id,
            "name": name,
            "type": file.type,
            "size": owner.size,
            "location": key,
            "source_type": FileSource.KNOWLEDGEBASE,
        }
        # The copy comes last before the rows, so nothing can raise between a written copy and its compensation.
        if key:
            copied = cls._copy_object_verified(owner.kb_id, owner.location, kb.id, key)
            if copied != "copied":
                return outcome(copied, owner=owner.id, key=key)
        try:
            # Model-level writes only: a service method's connection_context closes the connection on exit, which
            # peewee refuses inside a transaction. Same statements as DocumentService.insert and add_file_from_kb.
            with DB.connection_context():
                with DB.atomic():
                    Document(**doc).save(force_insert=True)
                    updated = (
                        Knowledgebase.update(doc_num=Knowledgebase.doc_num + 1, update_time=current_timestamp(), update_date=datetime_format(datetime.now()))
                        .where(Knowledgebase.id == kb.id)
                        .execute()
                    )
                    if updated != 1:
                        raise RuntimeError(f"dataset {kb.id} not found while linking")
                    File(**file_row).save(force_insert=True)
                    File2Document(id=get_uuid(), file_id=file_id, document_id=doc_id).save(force_insert=True)
        except Exception:
            logger.exception("RC-146: rows for the copy of file %s into %s failed; rolled back", file.id, kb.id)
            if key and not cls._remove_verified(kb.id, key):
                return outcome("rows-failed-object-kept", owner=owner.id, key=key)
            return outcome("rows-failed", owner=owner.id)
        return outcome("linked", owner=owner.id, doc=doc_id, key=key)

    @classmethod
    def release_files_of_deleted_user_documents(cls, doc_ids):
        """RC-147 (U2) for user delete, joined tenants: release the Files of documents a deleted user created.

        Mappings are deleted by document id only; deleting by file id as well stripped the mapping of a surviving
        document that shares the File. A File still mapped by a surviving document -- ``knowledgebase`` or LOCAL -- is
        kept with its object (removing it would leave the survivor mapped to a missing File, which makes every reader
        raise). Every other File is removed as before (object at ``(parent_id, location)``, then the row).
        Returns ``(files_removed, file_rows_deleted, mappings_deleted)``."""
        files = list(cls.get_by_ids([m["file_id"] for m in File2DocumentService.get_by_document_ids(doc_ids)]))
        mappings_deleted = File2DocumentService.delete_by_document_ids_or_file_ids(doc_ids, [])
        files = [f for f in files if not File2DocumentService.get_by_file_id(f.id)]
        for f in files:
            settings.STORAGE_IMPL.rm(f.parent_id, f.location)
        rows_deleted = cls.delete_by_ids([f.id for f in files]) if files else 0
        return len(files), rows_deleted, mappings_deleted

    @classmethod
    def release_files_of_deleted_tenant(cls, tenant_id, doc_ids):
        """RC-152 for user delete, owned tenant: release the File rows of a deleted user's tenant.

        The deleted documents' mappings go by document id only. A File that a surviving document still maps (a mapping
        whose Document row exists: another tenant's document linked to this user's LOCAL file) is kept with that
        mapping; deleting it left the survivor resolving ``(doc.kb_id, doc.location)``, which does not exist. Every
        other File row of the tenant is released through the RC-171 row step (``delete_file_row_unless_linked``): under
        the File's row lock only the mappings read here that name no Document are deleted, and the row goes unless a
        mapping this read did not see exists -- a LOCAL link that committed after the read. Such a File is kept with
        the new mapping (an unlocked "delete by file id" removed both). No object is removed here, as before. The
        file ids are read as ``File.id`` (the database compares ids by its collation).
        Returns ``(file_rows_deleted, mappings_deleted, files_kept)``."""
        mappings_deleted = File2DocumentService.delete_by_document_ids_or_file_ids(doc_ids, []) if doc_ids else 0
        with DB.connection_context():
            mappings = (
                File.select(File.id.alias("file_id"), File2Document.id.alias("mapping_id"), Document.id.alias("document_id"))
                .join(File2Document, on=(File2Document.file_id == File.id))
                .join(Document, JOIN.LEFT_OUTER, on=(Document.id == File2Document.document_id))
                .where(File.tenant_id == tenant_id)
                .dicts()
            )
            kept, dangling = set(), {}
            for row in mappings:
                if row["document_id"] is not None:
                    kept.add(row["file_id"])
                else:
                    dangling.setdefault(row["file_id"], []).append(row["mapping_id"])
        rows_deleted = 0
        for f in cls.get_all_file_ids_by_tenant_id(tenant_id):
            if f["id"] in kept:
                continue
            read = dangling.get(f["id"], [])
            mappings_deleted += len(read)
            if cls.delete_file_row_unless_linked(f["id"], read):
                rows_deleted += 1
            else:
                kept.add(f["id"])
        if kept:
            logger.info("RC-152: %s File row(s) of deleted tenant %s kept: a surviving document still maps them", len(kept), tenant_id)
        return rows_deleted, mappings_deleted, len(kept)

    # ------------------------------------------------------------------------------------------------------------
    # Row transactions (RC-171, RC-172, RC-126). Model-level statements only: a service method's connection_context
    # closes the connection on exit, which peewee refuses inside a transaction. Every locking read and every write is
    # by primary key; the reads after the lock are plain, and the first plain read comes after the lock (REPEATABLE
    # READ fixes the snapshot there, so it contains everything committed before the lock was granted).
    # Lock order: File (a LOCAL file) -> Document -> Knowledgebase -> File (dataset folders, new rows) -> File2Document.
    # ------------------------------------------------------------------------------------------------------------

    @staticmethod
    def _count_document_on_dataset(kb_id):
        """Inside a transaction: one more document on the dataset. A dataset that is gone fails the transaction, so a
        document is never committed into a deleted dataset (RC-172)."""
        updated = (
            Knowledgebase.update(doc_num=Knowledgebase.doc_num + 1, update_time=current_timestamp(), update_date=datetime_format(datetime.now()))
            .where(Knowledgebase.id == kb_id)
            .execute()
        )
        if updated != 1:
            raise RuntimeError("Database error (Knowledgebase)!")

    @classmethod
    def insert_document_with_file(cls, doc, kb_folder_id, tenant_id):
        """RC-172: an upload's rows in one transaction -- the Document, the dataset's counter, the document's
        ``knowledgebase`` File under ``kb_folder_id`` and their mapping (the rows ``DocumentService.insert`` and
        ``add_file_from_kb`` wrote one by one). A dataset delete that holds the knowledgebase row either sees the
        committed document and refuses, or this transaction finds the dataset gone and writes nothing."""
        file_row = {
            "id": get_uuid(),
            "parent_id": kb_folder_id,
            "tenant_id": tenant_id,
            "created_by": tenant_id,
            "name": doc["name"],
            "type": doc["type"],
            "size": doc["size"],
            "location": doc["location"],
            "source_type": FileSource.KNOWLEDGEBASE,
        }
        with DB.connection_context():
            with DB.atomic():
                Document(**doc).save(force_insert=True)
                cls._count_document_on_dataset(doc["kb_id"])
                # As add_file_from_kb: a document id that already has a mapping gets no second File.
                if not File2Document.select(File2Document.id).where(File2Document.document_id == doc["id"]).exists():
                    File(**file_row).save(force_insert=True)
                    File2Document(id=get_uuid(), file_id=file_row["id"], document_id=doc["id"]).save(force_insert=True)
        return Document(**doc)

    @classmethod
    def link_local_file(cls, file_id, doc):
        """RC-171: link a LOCAL File to a new document under the File's row lock. Returns the Document, or ``None``
        when the File is gone (a file delete committed first; nothing is written). The file delete takes the same
        lock, so it either sees this mapping and keeps the File, or this link finds no File."""
        with DB.connection_context():
            with DB.atomic():
                if File.select(File.id).where(File.id == file_id).for_update().first() is None:
                    return None
                Document(**doc).save(force_insert=True)
                cls._count_document_on_dataset(doc["kb_id"])
                File2Document(id=get_uuid(), file_id=file_id, document_id=doc["id"]).save(force_insert=True)
        return Document(**doc)

    @classmethod
    def delete_file_row_unless_linked(cls, file_id, mapping_ids) -> bool:
        """RC-171: the row step of a file delete. Under the File's row lock, delete only the mappings the caller read
        (``mapping_ids``; their documents are removed), then delete the File row unless another mapping exists -- a
        link that committed while the caller removed the documents. Returns whether the File row was deleted; on
        ``False`` the File, the late mapping and (the caller's duty) the object stay."""
        with DB.connection_context():
            with DB.atomic():
                File.select(File.id).where(File.id == file_id).for_update().first()
                if mapping_ids:
                    File2Document.delete().where(File2Document.id.in_(list(mapping_ids))).execute()
                if File2Document.select(File2Document.id).where(File2Document.file_id == file_id).exists():
                    return False
                File.delete().where(File.id == file_id).execute()
        return True

    @staticmethod
    def _dataset_folders(tenant_id, name):
        """The file-manager folders of dataset ``(tenant_id, name)``: one per uploading user, written by
        ``dataset_folder(<dataset id>, <that user's .knowledgebase id>)``. A user's ``.knowledgebase``
        container has the same source type; it is the row of that name directly under a root (or left without a
        parent), and is never a dataset folder. Plain read; call inside a connection."""
        parent = File.alias()
        container = (File.name == KNOWLEDGEBASE_FOLDER_NAME) & (parent.id.is_null() | (parent.parent_id == parent.id))
        return File.select(File.id, File.parent_id).join(parent, JOIN.LEFT_OUTER, on=(parent.id == File.parent_id)).where(
            (File.tenant_id == tenant_id)
            & (File.name == name)
            & (File.source_type == FileSource.KNOWLEDGEBASE)
            & (File.type == FileType.FOLDER.value)
            & ~container
        )

    @classmethod
    def _dataset_folder_rename_plan(cls, tenant_id, current_name, new_name):
        """RC-126: ``(ids of the dataset's folders, whether the new name is taken)``. Taken: a dataset folder of the
        tenant named ``new_name`` that is not one of this dataset's (a leftover of an earlier rename or delete, under
        any user's container), or any other row of that name beside one of the dataset's folders -- the upload's
        folder lookup (``new_a_file_from_kb``: tenant, parent, name) would match it as a second folder. Plain reads;
        call inside a connection."""
        own = list(cls._dataset_folders(tenant_id, current_name))
        own_ids = [f.id for f in own]
        taken = any(f.id not in own_ids for f in cls._dataset_folders(tenant_id, new_name))
        if not taken and own:
            # RC-126 G-3: a row that already has the dataset's current name by the database's comparison (a user's own
            # entry beside the folder; ``dataset_folder`` does not take it) is no new collision of a case-only rename.
            beside = (
                (File.tenant_id == tenant_id)
                & (File.parent_id.in_([f.parent_id for f in own]))
                & (File.name == new_name)
                & (File.name != current_name)
                & (File.id.not_in(own_ids))
            )
            taken = File.select(File.id).where(beside).exists()
        return own_ids, taken

    @classmethod
    def dataset_folder_name_taken(cls, tenant_id, current_name, new_name) -> bool:
        """RC-126: the unlocked form of the rename's name check, for a refusal before any store step."""
        with DB.connection_context():
            return cls._dataset_folder_rename_plan(tenant_id, current_name, new_name)[1]

    @classmethod
    @retry_deadlock_operation()
    def update_dataset_and_rename_folders(cls, kb_id, data, prepare=None):
        """RC-126: the dataset row write of an update that carries ``name``, with the dataset's folders renamed in
        the same transaction. The rename is decided on the locked row's name. Returns ``(rows_updated, refusal)``;
        ``refusal`` is a message when another folder already has the new name (nothing is written). The whole
        transaction is retried only when the database aborted it as a deadlock victim (it is rolled back then). Any
        other database error is raised: after a lost reply the transaction may be committed, and repeating it could
        undo a later rename.

        RC-172 G-1: the tenant's row lock comes first (lock order Tenant -> Knowledgebase -> File), and another
        dataset of the tenant with the new name refuses the update. The tenant id is read before the transaction
        (autocommit): a plain read inside it would fix the snapshot before the locks.

        RC-267: ``prepare(row, data) -> (data, refusal, bump_from)`` runs under the dataset row lock (after the tenant
        lock: the same order) and decides the parser_config and the vision generation bump on the locked row, exactly
        as ``KnowledgebaseService.update_dataset_locked`` does for a save without a name."""
        from api.db.services.knowledgebase_service import GenerationMoved

        try:
            with DB.connection_context():
                tenant_id = Knowledgebase.select(Knowledgebase.tenant_id).where(Knowledgebase.id == kb_id).scalar()
                if tenant_id is None:
                    return 0, None
                with DB.atomic():
                    if not KnowledgebaseService.lock_tenant_for_dataset_names(tenant_id):
                        return 0, "Tenant not found"
                    kb = KnowledgebaseService.lock_dataset_for_update(kb_id)
                    if kb is None:
                        return 0, None
                    if kb.tenant_id != tenant_id:
                        raise RuntimeError(f"Dataset {kb_id} changed its tenant during the update")
                    new_name = data.get("name")
                    folder_ids = []
                    if new_name is not None and new_name != kb.name:
                        if KnowledgebaseService.dataset_name_taken_query(kb.tenant_id, new_name, exclude_id=kb_id).exists():
                            return 0, f"Dataset name '{new_name}' already exists"
                        folder_ids, taken = cls._dataset_folder_rename_plan(kb.tenant_id, kb.name, new_name)
                        if taken:
                            return 0, f"Dataset folder name '{new_name}' already exists"
                    # RC-267 (sol r1 F-F): the vision decision runs only after every name/folder refusal, right before
                    # the write. RC-357 (invariant 292): it reads the store only; the quantization is converged after
                    # the commit.
                    bump_from = None
                    if prepare is not None:
                        data, refusal, bump_from = prepare(kb, dict(data))
                        if refusal:
                            return 0, refusal
                    updated = KnowledgebaseService.write_locked_dataset(kb_id, data, bump_from=bump_from)
                    if bump_from is not None and updated != 1:
                        raise GenerationMoved()
                    if folder_ids:
                        File.update(name=new_name, update_time=current_timestamp(), update_date=datetime_format(datetime.now())).where(File.id.in_(folder_ids)).execute()
        except GenerationMoved:
            return 0, GenerationMoved.MESSAGE
        return updated, None

    @classmethod
    def delete_dataset_rows(cls, kb_id) -> str:
        """RC-172: the row step of a dataset delete. Under the knowledgebase row lock: a dataset that still has a
        document (one committed after the caller's document loop) is left untouched (``changed``); otherwise its
        folders (RC-148: of its own tenant only) and its row are deleted (``deleted``). ``missing``: no such row.
        Every document inserter updates the knowledgebase row in its transaction, so none can commit after this."""
        with DB.connection_context():
            with DB.atomic():
                kb = Knowledgebase.select(Knowledgebase.id, Knowledgebase.name, Knowledgebase.tenant_id).where(Knowledgebase.id == kb_id).for_update().first()
                if kb is None:
                    return "missing"
                if Document.select(Document.id).where(Document.kb_id == kb_id).exists():
                    return "changed"
                folder_ids = [f.id for f in cls._dataset_folders(kb.tenant_id, kb.name)]
                if folder_ids:
                    File.delete().where(File.id.in_(folder_ids)).execute()
                Knowledgebase.delete().where(Knowledgebase.id == kb_id).execute()
        return "deleted"

    @classmethod
    @retry_deadlock_operation()
    def dataset_folder(cls, kb_id, container_id):
        """RC-126 G-3: the dataset's folder under one user's ``.knowledgebase`` container (``container_id``), found or
        created under the knowledgebase row lock by the name read there -- the lock the rename and the delete take.
        A caller's copy of the dataset can carry a name from before a rename; a folder created from it would be an
        orphan. The folder's id survives a rename, so the caller's later row transaction uses the id.

        Returns the folder as a dict, or ``None`` when the dataset is gone (nothing is created). Only a row of the
        dataset-folder identity (``_dataset_folders``: tenant, name, ``knowledgebase`` folder) is taken; the rows
        written are those of ``new_a_file_from_kb``. Lookup-or-create is repeatable, so a deadlock victim retries."""
        with DB.connection_context():
            with DB.atomic():
                kb = Knowledgebase.select(Knowledgebase.id, Knowledgebase.name, Knowledgebase.tenant_id).where(Knowledgebase.id == kb_id).for_update().first()
                if kb is None:
                    return None
                existing = (
                    File.select()
                    .where(
                        (File.tenant_id == kb.tenant_id)
                        & (File.parent_id == container_id)
                        & (File.name == kb.name)
                        & (File.source_type == FileSource.KNOWLEDGEBASE)
                        & (File.type == FileType.FOLDER.value)
                    )
                    .order_by(File.create_time.asc())
                    .first()
                )
                if existing is not None:
                    return existing.to_dict()
                folder = {
                    "id": get_uuid(),
                    "parent_id": container_id,
                    "tenant_id": kb.tenant_id,
                    "created_by": kb.tenant_id,
                    "name": kb.name,
                    "type": FileType.FOLDER.value,
                    "size": 0,
                    "location": "",
                    "source_type": FileSource.KNOWLEDGEBASE,
                }
                File(**folder).save(force_insert=True)
        return folder

    @classmethod
    def release_document_file(cls, doc_id, kb_id, bucket=None, key=None, *, remove_object=True) -> bool:
        """RC-146/147 (U2 + U3): release a deleted document's File and source object without breaking another
        document that still shares them.

        The document's own mappings are deleted first. A ``knowledgebase`` File row is deleted only when no mapping to
        it remains (a File linked into a second dataset before the RC-146 fix still backs the other document; deleting
        it made every reader of that document raise). The object ``(bucket, key)`` -- the deleted document's address,
        resolved by the caller before removal -- is removed only for a ``knowledgebase`` File and only when no other
        document of ``kb_id`` names ``key``; a LOCAL file's object belongs to the user, never to the dataset. A U0 query
        error keeps the object. Returns whether the object was removed (``rm`` is not verified; a miss is a leak)."""
        links = File2DocumentService.get_by_document_id(doc_id)
        File2DocumentService.delete_by_document_id(doc_id)
        # The object decision follows the resolver, which reads the FIRST mapping (get_storage_address, f2d[0]).
        knowledgebase_file = False
        for index, link in enumerate(links):
            found, file = cls.get_by_id(link.file_id)
            if not found or file.source_type != FileSource.KNOWLEDGEBASE:
                continue
            knowledgebase_file = knowledgebase_file or index == 0
            if File2DocumentService.get_by_file_id(file.id):
                logger.info("RC-147: File %s of deleted document %s is still mapped by another document; kept", file.id, doc_id)
                continue
            cls.filter_delete([cls.model.source_type == FileSource.KNOWLEDGEBASE, cls.model.id == file.id])
        if not (remove_object and knowledgebase_file):
            return False
        try:
            if DocumentService.key_named_by_other_document(kb_id, key, (doc_id,)):
                logger.info("RC-147: object (%s, %s) of deleted document %s is named by another document; kept", bucket, key, doc_id)
                return False
        except Exception:
            logger.exception("RC-147: could not check other documents naming (%s, %s); object of %s kept", bucket, key, doc_id)
            return False
        settings.STORAGE_IMPL.rm(bucket, key)
        return True

    @classmethod
    def _discard_orphaned_document(cls, doc) -> bool:
        """Drop a document stranded by a deleted knowledge base, and its debris.

        Connector syncs derive document ids from the external document, so a row
        stranded this way keeps answering ``get_by_id`` and blocks that document
        from ever being ingested again -- while being invisible to the user,
        because the knowledge base it names is gone. Returns whether it was
        removed.

        Mirrors the teardown ``delete_docs`` performs, minus the chunk work:
        the chunks went with the index dropped at dataset deletion, and the
        document's tenant is no longer resolvable through its knowledge base,
        so there is no index left to address. Storage and row cleanup are
        best-effort -- the point is to unblock ingestion, so debris that cannot
        be reached must not resurrect the collision.
        """
        if KnowledgebaseService.get_or_none(id=doc.kb_id) is not None:
            return False

        logger.warning("Discarding orphaned document %s: its kb_id=%s no longer exists.", doc.id, doc.kb_id)
        try:
            bucket, location = File2DocumentService.get_storage_address(doc_id=doc.id)
            TaskService.filter_delete([Task.doc_id == doc.id])
            cls.release_document_file(doc.id, doc.kb_id, bucket, location)
        except Exception:
            logger.exception("Failed to fully clean up orphaned document %s; removing the row anyway", doc.id)

        DocumentService.delete_by_id(doc.id)
        return True

    @classmethod
    @DB.connection_context()
    def upload_document(self, kb, file_objs, user_id, src="local", parent_path: str | None = None, parser_config_override: dict | None = None, reparse: bool = True):
        root_folder = self.get_root_folder(user_id)
        pf_id = root_folder["id"]
        self.init_knowledgebase_docs(pf_id, user_id)
        kb_root_folder = self.get_kb_folder(user_id)
        # RC-126 G-3: resolved under the dataset's row lock by the name read there, not by this copy's name.
        kb_folder = self.dataset_folder(kb.id, kb_root_folder["id"])
        if kb_folder is None:
            # The dataset is gone: the message the row transaction gives for it, before any storage write.
            return [f"{file.filename}: Database error (Knowledgebase)!" for file in file_objs], []

        safe_parent_path = sanitize_path(parent_path)

        # Merge parser_config_override with KB parser_config if provided
        base_parser_config = kb.parser_config or {}
        if parser_config_override and isinstance(parser_config_override, dict):
            merged_parser_config = {**base_parser_config, **parser_config_override}
        else:
            merged_parser_config = base_parser_config

        err, files = [], []
        for file in file_objs:
            doc_id = file.id if hasattr(file, "id") else get_uuid()
            e, doc = DocumentService.get_by_id(doc_id)
            if e and str(doc.kb_id) != str(kb.id):
                if not self._discard_orphaned_document(doc):
                    logger.warning(
                        "Existing document id collision detected for %s: belongs to kb_id=%s, incoming kb_id=%s. Skipping update to avoid cross-KB overwrite.",
                        doc_id,
                        doc.kb_id,
                        kb.id,
                    )
                    user_msg = f"Existing document id collision with knowledge base '{doc.kb_id}'; skipping update."
                    err.append(file.filename + ": " + user_msg)
                    continue
                # The stranded row is gone; ingest as a fresh document.
                e, doc = False, None
            if e:
                try:
                    blob = file.read()
                    # Connector-supplied fingerprint (e.g. xxhash128(S3 ETag))
                    # takes precedence: for connector-sourced docs the bypass
                    # path uses the fingerprint as content_hash, so reverting
                    # to xxhash128(blob) here would defeat it.
                    incoming_fp = getattr(file, "fingerprint", None)
                    new_hash = incoming_fp or xxhash.xxh128(blob).hexdigest()
                    old_hash = doc.content_hash or ""
                    # RC-59 (invariant 219): changed content the caller will re-parse (``reparse``) has its task
                    # rows deleted; stop the additive runs before the blob or hash changes, so a refused refresh
                    # is retried by the next sync (the stored hash still differs).
                    if reparse and new_hash != old_hash and not DocumentService.stop_additive_runs_for_reparse(doc):
                        err.append(file.filename + ": could not stop its enrichment run; retry the sync")
                        continue
                    settings.STORAGE_IMPL.put(kb.id, doc.location, blob, kb.tenant_id)
                    doc.size = len(blob)
                    doc.content_hash = new_hash
                    # RC-267 (R5): write only the keys the refresh changes; the whole row read above would write back
                    # a stale `run` (a stale DONE over a running parse, or a stale RUNNING over its settled DONE).
                    refreshed = {"size": doc.size, "content_hash": doc.content_hash}
                    doc = doc.to_dict()
                    DocumentService.update_by_id(doc["id"], refreshed)
                    if new_hash != old_hash:
                        files.append((doc, blob))
                except Exception as exc:
                    logger.exception("Failed to update document %s", doc_id)
                    err.append(file.filename + ": " + str(exc))
                continue
            try:
                DocumentService.check_doc_health(kb.tenant_id, file.filename)
                filename = duplicate_name(DocumentService.query, name=file.filename, kb_id=kb.id)
                filetype = filename_type(filename)
                if filetype == FileType.OTHER.value:
                    raise RuntimeError("This type of file has not been supported yet!")

                location = filename if not safe_parent_path else f"{safe_parent_path}/{filename}"
                while settings.STORAGE_IMPL.obj_exist(kb.id, location):
                    location += "_"

                blob = file.read()
                if filetype == FileType.PDF.value:
                    blob = read_potential_broken_pdf(blob)
                settings.STORAGE_IMPL.put(kb.id, location, blob)

                img = thumbnail_img(filename, blob)
                thumbnail_location = ""
                if img is not None:
                    thumbnail_location = f"thumbnail_{doc_id}.png"
                    settings.STORAGE_IMPL.put(kb.id, thumbnail_location, img)

                incoming_fp = getattr(file, "fingerprint", None)
                doc = {
                    "id": doc_id,
                    "kb_id": kb.id,
                    "parser_id": self.get_parser(filetype, filename, kb.parser_id),
                    "pipeline_id": kb.pipeline_id,
                    # A duplicate literal key lived here: `merged_parser_config`
                    # was computed from `parser_config_override` and then
                    # immediately overwritten by the dataset's own config on the
                    # next line, so the override never reached a single document.
                    # Deep-copied because `merged_parser_config` can BE the
                    # dataset's dict when no override was supplied.
                    "parser_config": copy.deepcopy(merged_parser_config),
                    "created_by": user_id,
                    "type": filetype,
                    "name": filename,
                    "source_type": src,
                    "suffix": Path(filename).suffix.lstrip("."),
                    "location": location,
                    "size": len(blob),
                    "thumbnail": thumbnail_location,
                    "content_hash": incoming_fp or xxhash.xxh128(blob).hexdigest(),
                }
                # RC-172: the Document, its File and their mapping in one transaction.
                FileService.insert_document_with_file(doc, kb_folder["id"], kb.tenant_id)
                files.append((doc, blob))
            except Exception as e:  # noqa: BLE001 - collect per-file errors and keep processing the rest
                err.append(file.filename + ": " + str(e))

        return err, files

    @classmethod
    @DB.connection_context()
    def list_all_files_by_parent_id(cls, parent_id):
        try:
            files = cls.model.select().where((cls.model.parent_id == parent_id) & (cls.model.id != parent_id))
            return list(files)
        except Exception:
            logger.exception("list_by_parent_id failed")
            raise RuntimeError("Database error (list_by_parent_id)!")

    @staticmethod
    def parse_docs(file_objs, user_id):
        with ThreadPoolExecutor(max_workers=12) as exe:
            threads = []
            for file in file_objs:
                threads.append(exe.submit(FileService.parse, file.filename, file.read(), False))

            res = []
            for th in threads:
                res.append(th.result())

        return "\n\n".join(res)

    @staticmethod
    def parse(filename, blob, img_base64=True, tenant_id=None, layout_recognize=None):
        from api.apps import current_user
        from rag.app import audio, email, naive, picture, presentation

        def dummy(prog=None, msg=""):
            pass

        FACTORY = {ParserType.PRESENTATION.value: presentation, ParserType.PICTURE.value: picture, ParserType.AUDIO.value: audio, ParserType.EMAIL.value: email}
        parser_config = {"chunk_token_num": 16096, "delimiter": DEFAULT_DELIMITER, "layout_recognize": layout_recognize or "Plain Text"}
        kwargs = {"lang": "English", "callback": dummy, "parser_config": parser_config, "from_page": 0, "to_page": MAXIMUM_PAGE_NUMBER, "tenant_id": current_user.id if current_user else tenant_id}
        file_type = filename_type(filename)
        if img_base64 and file_type == FileType.VISUAL.value:
            return GptV4.image2base64(blob)
        cks = FACTORY.get(FileService.get_parser(filename_type(filename), filename, ""), naive).chunk(filename, blob, **kwargs)
        return f"\n -----------------\nFile: {filename}\nContent as following: \n" + "\n".join([ck["content_with_weight"] for ck in cks])

    @staticmethod
    def get_parser(doc_type, filename, default):
        if doc_type == FileType.VISUAL:
            return ParserType.PICTURE.value
        if doc_type == FileType.AURAL:
            return ParserType.AUDIO.value
        if re.search(r"\.(ppt|pptx|pages)$", filename):
            return ParserType.PRESENTATION.value
        if re.search(r"\.(msg|eml)$", filename):
            return ParserType.EMAIL.value
        return default

    @staticmethod
    def get_blob(user_id, location):
        bname = f"{user_id}-downloads"
        return settings.STORAGE_IMPL.get(bname, location)

    @staticmethod
    def put_blob(user_id, location, blob):
        bname = f"{user_id}-downloads"
        return settings.STORAGE_IMPL.put(bname, location, blob)

    @classmethod
    @DB.connection_context()
    def delete_docs(cls, doc_ids, tenant_id):
        root_folder = FileService.get_root_folder(tenant_id)
        pf_id = root_folder["id"]
        FileService.init_knowledgebase_docs(pf_id, tenant_id)
        errors = ""
        for doc_id in doc_ids:
            try:
                e, doc = DocumentService.get_by_id(doc_id)
                if not e:
                    raise RuntimeError("document not found")
                tenant_id = DocumentService.get_tenant_id(doc_id)
                if not tenant_id:
                    raise RuntimeError("Tenant not found!")

                b, n = File2DocumentService.get_storage_address(doc_id=doc_id)

                # Task rows are the drain barrier: remove_document cancels the
                # workers they name, waits while any is unsettled, and drops the
                # rows itself after every store purge succeeded (invariant 170).
                if not DocumentService.remove_document(doc, tenant_id):
                    raise RuntimeError(f"Document {doc_id} was not removed: ingestion is still settling or cleanup failed; retry shortly.")

                # RC-280: the table map is maintained by the row delete itself (delete_document_and_update_kb_counts).
                FileService.release_document_file(doc_id, doc.kb_id, b, n)
            except Exception as e:  # noqa: BLE001 - aggregate per-document errors and continue deleting the rest
                errors += str(e)

        return errors

    _ALLOWED_SCHEMES: ClassVar[set[str]] = {"http", "https"}

    @staticmethod
    def _validate_url_for_crawl(url: str) -> tuple[str, str]:
        """Raise ValueError if the URL is not safe to crawl (SSRF guard).

        Delegates to :func:`common.ssrf_guard.assert_url_is_safe`, which
        validates the scheme, hostname, and every DNS-resolved address, and
        returns ``(hostname, resolved_ip)`` for DNS pinning.

        Only the scheme and host (and port when present) are forwarded to the
        guard so that credentials or query parameters in *url* are never
        written to the log.
        """
        from urllib.parse import urlparse

        parsed = urlparse(url)
        port_suffix = f":{parsed.port}" if parsed.port else ""
        redacted = f"{parsed.scheme}://{parsed.hostname}{port_suffix}"
        return assert_url_is_safe(redacted, allowed_schemes=FileService._ALLOWED_SCHEMES)

    @staticmethod
    def upload_info(user_id, file, url: str | None = None):
        def structured(filename, filetype, blob, content_type):
            nonlocal user_id
            if filetype == FileType.PDF.value:
                blob = read_potential_broken_pdf(blob)

            location = get_uuid()
            FileService.put_blob(user_id, location, blob)

            return {
                "id": location,
                "name": filename,
                "size": sys.getsizeof(blob),
                "extension": filename.split(".")[-1].lower(),
                "mime_type": content_type,
                "created_by": user_id,
                "created_at": time.time(),
                "preview_url": None,
            }

        if url:
            from urllib.parse import urljoin as _urljoin

            import requests as _requests

            from api.utils.web_utils import BROWSER_FETCH_TIMEOUT, browser_fetch_slot

            _MAX_CRAWL_REDIRECTS = 10

            with browser_fetch_slot():
                # Pre-resolve the full redirect chain so that AsyncWebCrawler never
                # follows a server-sent redirect to an unvalidated (potentially
                # internal) host. Each hop is SSRF-checked before being followed;
                # the validated (hostname, ip) pairs are pinned via Chromium's
                # --host-resolver-rules so the browser cannot re-resolve any of them
                # through a fresh DNS query.
                current_url = url
                current_hostname, current_ip = FileService._validate_url_for_crawl(current_url)
                # Accumulate MAP rules for every hostname we encounter in the chain.
                host_pins: dict[str, str] = {current_hostname: current_ip}

                for _ in range(_MAX_CRAWL_REDIRECTS):
                    try:
                        _resp = _requests.get(
                            current_url,
                            timeout=10,
                            allow_redirects=False,
                        )
                    except _requests.RequestException as _exc:
                        raise ValueError(f"Failed to fetch {current_url!r}: {_exc}") from _exc

                    if _resp.status_code not in (301, 302, 303, 307, 308):
                        break

                    _location = _resp.headers.get("Location")
                    if not _location:
                        break

                    _next_url = _urljoin(current_url, _location)
                    _next_hostname, _next_ip = FileService._validate_url_for_crawl(_next_url)
                    host_pins[_next_hostname] = _next_ip
                    current_url = _next_url
                else:
                    raise ValueError(f"Exceeded {_MAX_CRAWL_REDIRECTS} redirects fetching {url!r}")

                # Build a single MAP rule string covering every validated hostname
                # in the redirect chain. Chromium uses the pinned IP for each,
                # skipping DNS entirely and eliminating the rebinding window.
                _map_rules = ",".join(f"MAP {h} {ip}" for h, ip in host_pins.items())

                from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig, CrawlResult, DefaultMarkdownGenerator, PruningContentFilter

                filename = re.sub(r"\?.*", "", url.split("/")[-1])

                async def adownload():
                    browser_config = BrowserConfig(
                        headless=True,
                        verbose=False,
                        extra_args=[f"--host-resolver-rules={_map_rules}"],
                    )
                    async with AsyncWebCrawler(config=browser_config) as crawler:
                        crawler_config = CrawlerRunConfig(markdown_generator=DefaultMarkdownGenerator(content_filter=PruningContentFilter()), pdf=True, screenshot=False)
                        # Use the final resolved URL so the browser starts at the
                        # redirect destination rather than re-following the chain.
                        result: CrawlResult = await asyncio.wait_for(crawler.arun(url=current_url, config=crawler_config), timeout=BROWSER_FETCH_TIMEOUT)
                        return result

                page = asyncio.run(adownload())
                if page.pdf:
                    if filename.split(".")[-1].lower() != "pdf":
                        filename += ".pdf"
                    return structured(filename, "pdf", page.pdf, page.response_headers["content-type"])

                return structured(filename, "html", str(page.markdown).encode("utf-8"), page.response_headers["content-type"])

        DocumentService.check_doc_health(user_id, file.filename)
        return structured(file.filename, filename_type(file.filename), file.read(), file.content_type)

    @staticmethod
    def get_files(files: None | list[dict], raw: bool = False, layout_recognize: str | None = None) -> list[str] | tuple[list[str], list[dict]]:
        if not files:
            return []

        def image_to_base64(file):
            return "data:{};base64,{}".format(file["mime_type"], base64.b64encode(FileService.get_blob(file["created_by"], file["id"])).decode("utf-8"))

        with ThreadPoolExecutor(max_workers=5) as exe:
            threads = []
            imgs = []
            for file in files:
                if file["mime_type"].find("image") >= 0:
                    if raw:
                        imgs.append(FileService.get_blob(file["created_by"], file["id"]))
                    else:
                        threads.append(exe.submit(image_to_base64, file))
                    continue
                threads.append(exe.submit(FileService.parse, file["name"], FileService.get_blob(file["created_by"], file["id"]), True, file["created_by"], layout_recognize))

            if raw:
                return [th.result() for th in threads], imgs
            else:
                return [th.result() for th in threads]
