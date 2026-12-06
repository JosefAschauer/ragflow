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

import datetime
import difflib
import hashlib
import json
import logging
from typing import Optional

from peewee import ModelInsert, OperationalError

from api.db.db_models import DB, FileCommit, FileCommitItem, File, User
from api.db.services.common_service import CommonService
from api.db.services.file_service import FileService
from common import settings
from common.constants import RetCode
from common.misc_utils import get_uuid
from common.time_utils import current_timestamp, datetime_format

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------
# RC-149: commit authorisation (plan: docs/develop/audits/rc149_file_commit_authz/plan.md)
# ---------------------------------------------------------------------
# create_commit writes File rows (location/size on add/modify, name on rename). It authorises the folder and every
# row-writing target on FOR UPDATE-locked rows before any plain read inside the transaction and before any write:
# folder.tenant_id == caller (R1), target.tenant_id == folder.tenant_id (R3, which implies the predicate's owner
# branch), each target's parent chain reaches the folder through folders of the folder's tenant (RC-193), and kind rules
# (R4). Delete is history-only.

_COMMIT_OPERATIONS = ("add", "modify", "delete", "rename")
_ROW_WRITING_OPERATIONS = ("add", "modify", "rename")
_LOCAL_SOURCE_TYPES = ("", "local")
_MAX_MESSAGE = 512
_MAX_FILE_ID = 32
_MAX_NAME = 255

_MSG_DENIED = "File or folder not found."
_MSG_NOT_FOLDER = "A commit needs a folder."
_MSG_FOLDER_TARGET = "A folder cannot be changed by a commit."
_MSG_NOT_LOCAL = "Only uploaded files can be changed by a commit."
_MSG_LIVE_DELETE = "Delete the file in the file manager first."
_MSG_RENAME = "Invalid rename target."
_MSG_REQUEST = "Invalid commit request."
_MSG_CHANGED = "The folder changed during the commit. Retry."
_MSG_BUSY = "The folder is busy. Retry."
_LOCK_CONFLICT_CODES = (1213, 1205)


class CommitRefused(Exception):
    """A commit refused before any write. ``code`` is a RetCode value; ``message`` is fixed text (no ids)."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def _denied():
    return CommitRefused(RetCode.DATA_ERROR, _MSG_DENIED)


def _normalize_commit_request(message, file_changes):
    """U1: validate the request shape, pure. Returns a list of normalised change dicts."""
    if not isinstance(message, str) or len(message) > _MAX_MESSAGE:
        raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_REQUEST)
    if not isinstance(file_changes, list):
        raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_REQUEST)
    changes, seen = [], set()
    for change in file_changes:
        if not isinstance(change, dict):
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_REQUEST)
        op = change.get("operation", "modify")
        if op not in _COMMIT_OPERATIONS:
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_REQUEST)
        file_id = change.get("file_id")
        if not isinstance(file_id, str) or not file_id or len(file_id) > _MAX_FILE_ID:
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_REQUEST)
        if file_id in seen:
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_REQUEST)
        seen.add(file_id)
        normalised = dict(change)
        normalised["operation"] = op
        if op in ("add", "modify"):
            content = change.get("content", "")
            if not isinstance(content, str):
                raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_REQUEST)
            normalised["content"] = content
        elif op == "rename":
            old_name = change.get("old_name", "")
            if not isinstance(old_name, str) or len(old_name) > _MAX_NAME:
                raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_REQUEST)
            new_name = change.get("new_name")
            if not isinstance(new_name, str) or not new_name or len(new_name) > _MAX_NAME:
                raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_RENAME)
            normalised["old_name"] = old_name
        changes.append(normalised)
    return changes


def _walk_to_folder(target_id, folder_id, get):
    """Follow ``parent_id`` from ``target_id`` until ``folder_id``. Returns the ids passed on the way (the folder
    included), or ``None`` when the chain ends elsewhere: a missing row, a self-parented row that is not the folder, or
    a cycle. The visited set ends every walk; ``get`` returns a row or ``None``."""
    if target_id == folder_id:
        return []
    current = get(target_id)
    if current is None:
        return None
    seen, chain = {target_id}, []
    while True:
        parent_id = current.parent_id
        if parent_id == folder_id:
            chain.append(folder_id)
            return chain
        if not parent_id or parent_id in seen:
            return None
        seen.add(parent_id)
        current = get(parent_id)
        if current is None:
            return None
        chain.append(parent_id)


def _read_file_row(file_id):
    return File.select().where(File.id == file_id).first()


def _lock_file_row(file_id):
    return File.select().where(File.id == file_id).for_update().first()


def _phase_a(folder_id, caller, changes):
    """Unlocked discovery (before the transaction): the canonical folder id, the lock set and the live-delete set. A
    caller who does not own the folder is denied here and never takes a lock.

    ``File.id`` compares under the database collation (case-insensitive in production), so a request may name a row by
    a case variant of its id. Every id that resolves to a row is replaced by the row's own id: the lock order is then
    one canonical order for every request (no case-variant deadlock cycle), the duplicate rule sees one id per row, and
    the tree keys and storage bucket use the stored ids. Ids without a row (history-only deletes) are kept as sent."""
    folder = _read_file_row(folder_id)
    if folder is None or folder.tenant_id != caller:
        raise _denied()
    folder_id = folder.id
    lock_ids, live_deletes, seen = {folder_id}, set(), set()
    for change in changes:
        row = _read_file_row(change["file_id"])
        if row is not None:
            change["file_id"] = row.id
        file_id = change["file_id"]
        if file_id in seen:
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_REQUEST)
        seen.add(file_id)
        if change["operation"] in _ROW_WRITING_OPERATIONS:
            chain = _walk_to_folder(file_id, folder_id, _read_file_row) if row is not None else None
            if chain is None:
                raise _denied()
            lock_ids.add(file_id)
            lock_ids.update(chain)
        elif row is not None and _walk_to_folder(file_id, folder_id, _read_file_row) is not None:
            live_deletes.add(file_id)
    return folder_id, sorted(lock_ids), live_deletes


def _phase_b(folder_id, caller, changes, lock_ids):
    """First statements of the transaction: lock every row in ascending id order, re-walk on the locked rows only,
    then decide C1-C5. Returns the locked rows by id."""
    locked = {}
    try:
        for file_id in lock_ids:
            locked[file_id] = _lock_file_row(file_id)
    except OperationalError as e:
        if getattr(e, "args", ()) and e.args[0] in _LOCK_CONFLICT_CODES:
            raise CommitRefused(RetCode.OPERATING_ERROR, _MSG_BUSY) from e
        raise
    folder = locked.get(folder_id)
    if folder is None:
        raise CommitRefused(RetCode.OPERATING_ERROR, _MSG_CHANGED)
    targets = sorted(c["file_id"] for c in changes if c["operation"] in _ROW_WRITING_OPERATIONS)
    chains = {}
    for file_id in targets:
        chains[file_id] = None if locked.get(file_id) is None else _walk_to_folder(file_id, folder_id, locked.get)
        if chains[file_id] is None:
            raise CommitRefused(RetCode.OPERATING_ERROR, _MSG_CHANGED)
    # C1, C2: one denial for every authorisation failure, before any kind answer.
    if folder.tenant_id != caller:
        raise _denied()
    for file_id in targets:
        if locked[file_id].tenant_id != folder.tenant_id:
            raise _denied()
        # RC-193: every row strictly between the target and the folder is a folder of the folder's tenant, read from
        # the rows locked above (no query). Its source_type is not judged; the folder's own ancestors are not walked.
        for ancestor_id in chains[file_id]:
            if ancestor_id == folder_id:
                continue
            ancestor = locked[ancestor_id]
            if ancestor.tenant_id != folder.tenant_id or ancestor.type != "folder":
                raise _denied()
    # C3-C5: kind, only about rows of the caller's own tenant.
    if folder.type != "folder":
        raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_NOT_FOLDER)
    for file_id in targets:
        if locked[file_id].type == "folder":
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_FOLDER_TARGET)
    for file_id in targets:
        if (locked[file_id].source_type or "") not in _LOCAL_SOURCE_TYPES:
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_NOT_LOCAL)
    return locked


def _parse_tree_state(raw):
    """Previous tree: invalid JSON and valid JSON that is not a mapping both reset to an empty tree."""
    if not raw:
        return {}
    try:
        tree = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return tree if isinstance(tree, dict) else {}


def _check_deletes_and_renames(changes, tree_state, live_deletes, locked):
    """After the locks: delete rules (history-only) and rename rules."""
    for change in changes:
        if change["operation"] != "delete":
            continue
        file_id = change["file_id"]
        if not isinstance(tree_state.get(file_id), dict):
            raise _denied()
        if file_id in live_deletes:
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_LIVE_DELETE)
    targets = set()
    for change in changes:
        if change["operation"] != "rename":
            continue
        row = locked[change["file_id"]]
        key = (row.parent_id, change["new_name"])
        if key in targets:
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_RENAME)
        targets.add(key)
        siblings = File.select().where((File.parent_id == row.parent_id) & (File.id != row.id) & (File.name == change["new_name"]))
        if any(s.name == change["new_name"] for s in siblings):
            raise CommitRefused(RetCode.ARGUMENT_ERROR, _MSG_RENAME)


# ---------------------------------------------------------------------
# Artifact-commit extension
# ---------------------------------------------------------------------
# Artifact-page saves used to land in the retired ``ArtifactCommit`` table.
# They now flow through :class:`FileCommitService.record_page_edit`, which
# writes one FileCommit + one FileCommitItem per save with the artifact
# columns populated (title/comments on FileCommit; diff/content_after_*/
# slug_kwd/page_type_kwd on FileCommitItem).
#
# ``file_id`` for these commits is a stable content-hash of ``(kb_id, slug)``
# so per-page history queries can filter on it without a real File row —
# no pseudo-File / virtual-folder machinery is created, so the workspace
# UI stays free of ghost entries.
#
# ``folder_id`` is set to ``kb_id`` directly. The datasets URL prefix
# (``/datasets/<kb_id>/commits``) resolves the entity id to itself for
# this scope; workspace file-commit browsing still uses ``/folders/*`` or
# ``/workspace/*`` with the real folder id.
#
# Content storage for ``content_after`` is switched by a module-level
# constant so ops can move blobs between MinIO and the doc-store index
# without touching the schema.
WIKI_CONTENT_STORAGE = "minio"  # one of {"minio", "es"}
_WIKI_COMMIT_BUCKET_PREFIX = ".wiki_commits"
_WIKI_ES_KWD = "wiki_commit_content"


def _wiki_file_id(kb_id: str, slug: str) -> str:
    """Deterministic 32-char id for the artifact-page 'file' identity.

    Not a real File row — just an index key that groups all commits for
    the same page. Hashed so slugs longer than 32 chars still fit.
    """
    return hashlib.md5(f"{kb_id}:{slug}".encode("utf-8")).hexdigest()


def _unified_diff(before: str, after: str, slug: str) -> str:
    """Return a unified diff between two markdown strings, or '' if equal."""
    if (before or "") == (after or ""):
        return ""
    return "".join(
        difflib.unified_diff(
            (before or "").splitlines(keepends=True),
            (after or "").splitlines(keepends=True),
            fromfile=f"a/{slug}",
            tofile=f"b/{slug}",
            n=3,
        )
    )


def _store_content_after(kb_id: str, content: str) -> tuple[str, str]:
    """Persist ``content`` per :data:`WIKI_CONTENT_STORAGE`. Returns
    ``(storage_kind, location)`` for the row's persistence columns.

    Content-addressed by SHA-256 so re-saves with identical bodies share
    the same blob.
    """
    content_bytes = (content or "").encode("utf-8")
    content_hash = hashlib.sha256(content_bytes).hexdigest()

    if WIKI_CONTENT_STORAGE == "minio":
        location = f"{_WIKI_COMMIT_BUCKET_PREFIX}/{content_hash}"
        try:
            storage = settings.STORAGE_IMPL
            if storage is not None:
                storage.put(kb_id, location, content_bytes)
        except Exception:
            logging.exception(
                "record_page_edit: MinIO put failed for kb=%s hash=%s",
                kb_id,
                content_hash,
            )
        return "minio", location

    if WIKI_CONTENT_STORAGE == "es":
        # Store as a single doc-store row so the same connector serves
        # reads. The row is not retrievable (available_int=0).
        from rag.nlp import search as _rag_search

        index = _rag_search.index_name(kb_id)  # kb-scoped index namespace
        payload = {
            "id": content_hash,
            "kb_id": kb_id,
            "doc_id": kb_id,
            "compile_kwd": _WIKI_ES_KWD,
            "content_with_weight": content or "",
            "available_int": 0,
        }
        try:
            errors = settings.docStoreConn.insert([payload], index, kb_id)
            if errors:
                # Invariant 228: a refused write is handled like an exception here.
                raise RuntimeError(f"store refused the row: {list(errors)[:3]}")
        except Exception:
            logging.exception(
                "record_page_edit: ES insert failed for kb=%s hash=%s",
                kb_id,
                content_hash,
            )
        return "es", content_hash

    # Unknown storage kind — fall through with empty location; the
    # detail path treats missing location as "content not recoverable".
    logging.warning(
        "record_page_edit: unknown WIKI_CONTENT_STORAGE=%r; content not persisted",
        WIKI_CONTENT_STORAGE,
    )
    return "", ""


def _read_content_after(kb_id: str, storage_kind: str, location: str) -> str:
    """Fetch the previously-stored artifact ``content_after`` blob.

    Returns ``""`` when the location is empty (workspace commits) or the
    blob is missing.
    """
    if not location:
        return ""
    try:
        if storage_kind == "minio":
            storage = settings.STORAGE_IMPL
            if storage is None:
                return ""
            raw = storage.get(kb_id, location)
            if isinstance(raw, (bytes, bytearray)):
                return raw.decode("utf-8", errors="replace")
            return str(raw or "")
        if storage_kind == "es":
            from rag.nlp import search as _rag_search

            index = _rag_search.index_name(kb_id)
            row = settings.docStoreConn.get(location, index, [kb_id])
            if isinstance(row, dict):
                return row.get("content_with_weight") or ""
            return ""
    except Exception:
        logging.exception(
            "get_page_commit: content read failed kb=%s storage=%s loc=%s",
            kb_id,
            storage_kind,
            location,
        )
    return ""


def _get_file_parent_id(file_id):
    """Look up a file's parent_id from the File table."""
    try:
        row = File.get_or_none(File.id == file_id)
        if row:
            return row.parent_id
    except Exception:
        pass
    return None


def _collect_all_files_under(folder_id):
    """Recursively collect all non-folder files under a folder (including sub-folders).

    Returns a dict of {file_id: File_model_instance}.

    A read error propagates: a partial inventory would hide the modifications and
    additions under the unread folder from the uncommitted-changes list (aftermath P1).
    """
    results = {}
    # Direct file children (non-folder) of this folder
    for f in File.select().where(
        File.parent_id == folder_id,
        File.id != folder_id,
        File.type != "folder",
    ):
        results[f.id] = f
    # Sub-folders — recurse
    for sub in File.select().where(
        File.parent_id == folder_id,
        File.id != folder_id,  # RC-157: a self-parented root is not its own sub-folder
        File.type == "folder",
    ):
        results.update(_collect_all_files_under(sub.id))
    return results


class FileCommitService(CommonService):
    model = FileCommit

    @classmethod
    def create_commit(cls, folder_id, author_id, message, file_changes):
        """Create a new commit for a workspace folder.

        Args:
            folder_id: The workspace folder ID
            author_id: The user ID
            message: Commit message
            file_changes: List of dicts:
                [{"file_id": str, "file_name": str, "operation": "add"|"modify"|"delete"|"rename",
                  "content": str (optional, for add/modify), "content_hash": str (optional),
                  "old_name": str, "new_name": str (for rename)}]

        Returns:
            The created FileCommit instance
        """
        # RC-149 U1: request shape, before any database access.
        file_changes = _normalize_commit_request(message, file_changes)
        commit_id = get_uuid()

        with DB.connection_context():
            # RC-149 U2 phase A: unlocked discovery; a non-owner is denied before any lock.
            folder_id, lock_ids, live_deletes = _phase_a(folder_id, author_id, file_changes)

            with DB.atomic():
                # RC-149 U2 phase B + U3: the locking reads are the first statements of the transaction. No plain read
                # may come before the last lock (REPEATABLE READ fixes the snapshot at the first plain read).
                locked = _phase_b(folder_id, author_id, file_changes, lock_ids)

                # 1. Chain head, read strictly: a swallowed error here would start a new root (RC-158).
                latest_commit = cls.model.select().where(cls.model.folder_id == folder_id).order_by(cls.model.create_time.desc()).first()

                # 2. Previous tree (invalid JSON and non-mapping JSON reset to {}), legacy parent_id backfill.
                tree_state = _parse_tree_state(latest_commit.tree_state if latest_commit else None)
                for fid, entry in tree_state.items():
                    if isinstance(entry, dict) and "parent_id" not in entry:
                        pid = _get_file_parent_id(fid)
                        if pid:
                            entry["parent_id"] = pid

                _check_deletes_and_renames(file_changes, tree_state, live_deletes, locked)

                # 3. Timestamp after the locks and the head read, strictly above the head: under the folder lock the
                # chain's create_time is increasing, so the head lookup returns this commit (RC-158). Written through
                # ModelInsert because BaseModel.insert would overwrite create_time with the clock.
                now_ts = current_timestamp()
                if latest_commit is not None and latest_commit.create_time is not None:
                    now_ts = max(now_ts, latest_commit.create_time + 1)
                now_dt = datetime_format(date_time=datetime.datetime.fromtimestamp(now_ts / 1000))
                commit_data = {
                    "id": commit_id,
                    "folder_id": folder_id,
                    "parent_id": latest_commit.id if latest_commit else None,
                    "message": message,
                    "author_id": author_id,
                    "file_count": len(file_changes),
                    "create_time": now_ts,
                    "create_date": now_dt,
                    "update_time": now_ts,
                    "update_date": now_dt,
                }
                ModelInsert(FileCommit, commit_data).execute()

                cls._apply_changes(commit_id, folder_id, file_changes, tree_state, now_ts, now_dt)

        _, commit = cls.get_by_id(commit_id)
        return commit

    @classmethod
    def _apply_changes(cls, commit_id, folder_id, file_changes, tree_state, now_ts, now_dt):
        """The per-change loop of create_commit, run inside its transaction after every RC-149 check passed."""
        storage_impl = settings.STORAGE_IMPL

        for change in file_changes:
            op = change["operation"]
            file_id = change["file_id"]
            commit_item_id = get_uuid()

            item = {
                "id": commit_item_id,
                "commit_id": commit_id,
                "file_id": file_id,
                "operation": op,
                "create_time": now_ts,
                "create_date": now_dt,
                "update_time": now_ts,
                "update_date": now_dt,
            }
            previous = tree_state.get(file_id)
            old_entry = previous if isinstance(previous, dict) else {}

            if op in ("add", "modify"):
                content_bytes = change["content"].encode("utf-8")
                content_hash = hashlib.sha256(content_bytes).hexdigest()
                obj_key = f".objects/{content_hash}"

                if op == "modify" and old_entry.get("hash", ""):
                    item["old_hash"] = old_entry.get("hash", "")
                    item["old_location"] = old_entry.get("location", "")

                # Store blob via content-addressable storage
                if storage_impl:
                    storage_impl.put(folder_id, obj_key, content_bytes)

                item["new_hash"] = content_hash
                item["new_location"] = obj_key

                # Update file record in DB
                File.update(
                    {
                        "location": obj_key,
                        "size": len(content_bytes),
                        "update_time": current_timestamp(),
                    }
                ).where(File.id == file_id).execute()

                # Update tree state
                default_name = "" if op == "add" else old_entry.get("name", "")
                tree_state[file_id] = {
                    "hash": content_hash,
                    "location": obj_key,
                    "name": change.get("file_name", default_name),
                    "size": len(content_bytes),
                    "status": "1",
                    "parent_id": _get_file_parent_id(file_id),
                }

            elif op == "delete":
                # RC-149: history-only. The id is a mapping entry of the previous tree and not a live file of this
                # folder (checked before any write); no File row is written.
                if old_entry.get("hash", ""):
                    item["old_hash"] = old_entry.get("hash", "")
                    item["old_location"] = old_entry.get("location", "")
                tree_state[file_id]["status"] = "0"

            elif op == "rename":
                new_name = change["new_name"]
                item["old_name"] = change["old_name"]
                item["new_name"] = new_name

                # Update the file record name
                File.update(name=new_name, update_time=current_timestamp()).where(File.id == file_id).execute()

                # Update tree state
                if isinstance(previous, dict):
                    previous["name"] = new_name

            # Insert commit item
            FileCommitItem(**item).save(force_insert=True)

        # Save the tree state snapshot
        tree_json = json.dumps(tree_state, ensure_ascii=False)
        cls.model.update(tree_state=tree_json).where(cls.model.id == commit_id).execute()

    @classmethod
    def _get_latest_commit(cls, folder_id):
        """Get the latest (chain head) commit for a folder."""
        try:
            return cls.model.select().where(cls.model.folder_id == folder_id).order_by(cls.model.create_time.desc()).first()
        except Exception:
            return None

    @classmethod
    @DB.connection_context()
    def list_commits(cls, folder_id, page=1, page_size=15, order_by="create_time", desc=True):
        """List commits for a workspace folder with pagination."""
        total = cls.model.select().where(cls.model.folder_id == folder_id).count()

        query = cls.model.select().where(cls.model.folder_id == folder_id)
        if desc:
            query = query.order_by(getattr(cls.model, order_by).desc())
        else:
            query = query.order_by(getattr(cls.model, order_by).asc())

        if page and page_size:
            offset = (page - 1) * page_size
            query = query.offset(offset).limit(page_size)

        return list(query), total

    @classmethod
    @DB.connection_context()
    def get_commit(cls, commit_id):
        """Get a single commit by ID."""
        success, commit = cls.get_by_id(commit_id)
        return commit if success else None

    @classmethod
    @DB.connection_context()
    def list_commit_files(cls, commit_id):
        """List all file change items for a commit."""
        items = FileCommitItem.select().where(FileCommitItem.commit_id == commit_id)
        return list(items)

    @classmethod
    @DB.connection_context()
    def diff_commits(cls, from_id, to_id):
        """Compare two commits and return the diff.

        Compares tree_state snapshots (full file inventories), not commit
        items (which only capture per-commit deltas).  Falls back to
        FileCommitItem records for supplementary metadata (hash/location).

        Returns list of dicts with fields:
            file_id, file_name, operation, old_hash, new_hash, old_location, new_location
        """
        _, from_commit = cls.get_by_id(from_id)
        _, to_commit = cls.get_by_id(to_id)

        from_tree = {}
        to_tree = {}
        if from_commit and from_commit.tree_state:
            try:
                from_tree = json.loads(from_commit.tree_state)
            except Exception:
                pass
        if to_commit and to_commit.tree_state:
            try:
                to_tree = json.loads(to_commit.tree_state)
            except Exception:
                pass

        # Supplement with commit_item metadata for operations not captured
        # by tree_state alone (rename).
        from_items = {}
        try:
            for item in FileCommitItem.select().where(FileCommitItem.commit_id == from_id):
                from_items[item.file_id] = item
        except Exception:
            pass
        to_items = {}
        try:
            for item in FileCommitItem.select().where(FileCommitItem.commit_id == to_id):
                to_items[item.file_id] = item
        except Exception:
            pass

        all_file_ids = set(from_tree.keys()) | set(to_tree.keys())

        diff = []
        for fid in sorted(all_file_ids):
            from_entry = from_tree.get(fid)
            to_entry = to_tree.get(fid)

            from_item = from_items.get(fid)
            to_item = to_items.get(fid)

            from_hash = from_entry.get("hash", "") if isinstance(from_entry, dict) else ""
            to_hash = to_entry.get("hash", "") if isinstance(to_entry, dict) else ""
            from_status = from_entry.get("status", "1") if isinstance(from_entry, dict) else "1"
            to_status = to_entry.get("status", "1") if isinstance(to_entry, dict) else "1"
            from_name = from_entry.get("name", "") if isinstance(from_entry, dict) else ""
            to_name = to_entry.get("name", "") if isinstance(to_entry, dict) else ""

            if from_entry is not None and to_entry is None:
                # Present in from, absent in to → deleted
                diff.append(
                    {
                        "file_id": fid,
                        "file_name": from_name,
                        "operation": "delete",
                        "old_hash": from_hash or (from_item.new_hash if from_item else None),
                        "old_location": from_entry.get("location", "") if isinstance(from_entry, dict) else None,
                        "new_hash": None,
                        "new_location": None,
                    }
                )

            elif from_entry is None and to_entry is not None:
                # Present in to, absent in from → added
                diff.append(
                    {
                        "file_id": fid,
                        "file_name": to_name,
                        "operation": "add",
                        "old_hash": None,
                        "old_location": None,
                        "new_hash": to_hash or (to_item.new_hash if to_item else None),
                        "new_location": to_entry.get("location", "") if isinstance(to_entry, dict) else None,
                    }
                )

            else:
                # Both exist — check for changes
                changed = False
                operation = "modify"

                # Hash change
                if from_hash != to_hash:
                    changed = True

                # Status change (active ↔ deleted or vice versa in same entry)
                if from_status != to_status:
                    changed = True
                    operation = "delete" if to_status == "0" else "add"

                # Name change (rename)
                if from_name != to_name:
                    changed = True
                    operation = "rename"

                if changed:
                    old_loc = from_entry.get("location", "") if isinstance(from_entry, dict) else None
                    new_loc = to_entry.get("location", "") if isinstance(to_entry, dict) else None
                    diff.append(
                        {
                            "file_id": fid,
                            "file_name": to_name or from_name,
                            "operation": operation,
                            "old_hash": from_hash or (from_item.new_hash if from_item else None),
                            "old_location": old_loc or (from_item.new_location if from_item else None),
                            "new_hash": to_hash or (to_item.new_hash if to_item else None),
                            "new_location": new_loc or (to_item.new_location if to_item else None),
                        }
                    )

        return diff

    @classmethod
    @DB.connection_context()
    def get_uncommitted_changes(cls, folder_id):
        """Get uncommitted changes by comparing current File table with latest commit.

        Recursively scans all sub-folders under folder_id.
        Returns list of dicts: [{"file_id", "file_name", "operation": "add"|"modify"|"delete"}]
        """
        # Get latest commit's tree state
        latest = cls._get_latest_commit(folder_id)
        committed_files = {}
        if latest and latest.tree_state:
            try:
                committed_files = json.loads(latest.tree_state)
            except Exception:
                pass

        # Get all current (live) files recursively under this folder
        current_files = _collect_all_files_under(folder_id)

        changes = []
        processed = set()

        # Check for modified and deleted files
        for fid, committed_entry in committed_files.items():
            processed.add(fid)
            if committed_entry.get("status") == "0":
                continue

            if fid in current_files:
                live_file = current_files[fid]
                live_hash = _compute_file_hash(folder_id, fid)
                committed_hash = committed_entry.get("hash", "")
                if live_hash and live_hash != committed_hash:
                    changes.append(
                        {
                            "file_id": fid,
                            "file_name": committed_entry.get("name", ""),
                            "operation": "modify",
                        }
                    )
            else:
                if FileService.get_or_none(id=fid) is None:
                    changes.append(
                        {
                            "file_id": fid,
                            "file_name": committed_entry.get("name", ""),
                            "operation": "delete",
                        }
                    )

        # Check for newly added files
        for fid, live_file in current_files.items():
            if fid not in processed:
                changes.append(
                    {
                        "file_id": fid,
                        "file_name": live_file.name,
                        "operation": "add",
                    }
                )

        return changes

    @classmethod
    @DB.connection_context()
    def get_commit_tree(cls, commit_id):
        """Get the tree state snapshot for a commit as a hierarchical tree."""
        success, commit = cls.get_by_id(commit_id)
        if not success or not commit.tree_state:
            return {}
        try:
            tree_state = json.loads(commit.tree_state)
        except Exception:
            return {}
        return _build_hierarchical_tree(tree_state, commit.folder_id)

    @classmethod
    @DB.connection_context()
    def get_commit_file_content(cls, folder_id, commit_id, file_id):
        """Get file content as it existed in a given commit.

        Resolves the file's stored hash from the commit's tree_state first;
        if absent (file unchanged in this commit), walks the parent commit
        chain via parent_id until a FileCommitItem for the file is found.
        """
        success, commit = cls.get_by_id(commit_id)
        if not success:
            return None

        # 1. Try tree_state — the full snapshot at this commit
        if commit.tree_state:
            try:
                tree = json.loads(commit.tree_state)
                entry = tree.get(file_id)
                if isinstance(entry, dict):
                    h = entry.get("hash")
                    if h:
                        obj_path = f".objects/{h}"
                        storage_impl = settings.STORAGE_IMPL
                        if storage_impl:
                            return storage_impl.get(folder_id, obj_path)
            except Exception:
                pass

        # 2. Walk parent commits via parent_id until we find a
        #    FileCommitItem for this file_id.
        current_id = commit_id
        visited = set()
        while current_id and current_id not in visited:
            visited.add(current_id)
            item = (
                FileCommitItem.select()
                .where(
                    FileCommitItem.commit_id == current_id,
                    FileCommitItem.file_id == file_id,
                )
                .first()
            )
            if item and item.new_hash:
                obj_path = f".objects/{item.new_hash}"
                storage_impl = settings.STORAGE_IMPL
                if storage_impl:
                    return storage_impl.get(folder_id, obj_path)
            # Move to parent
            parent_commit = cls.get_commit(current_id)
            if parent_commit and parent_commit.parent_id:
                current_id = parent_commit.parent_id
            else:
                break

        return None

    # ------------------------------------------------------------------
    # Artifact-page commit surface
    # ------------------------------------------------------------------

    @classmethod
    def record_page_edit(
        cls,
        *,
        tenant_id: str,
        kb_id: str,
        page_type: str,
        slug: str,
        content_before: str,
        content_after: str,
        title: Optional[str] = None,
        comments: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> Optional[str]:
        """Persist one artifact-page edit as a FileCommit + FileCommitItem.

        Returns the new commit id, or ``None`` when the diff is empty
        (no-op save — skipped per the documented v1 contract).

        Bypasses :func:`create_commit` because artifact commits have no
        real ``File`` row backing them and don't participate in the
        workspace ``tree_state`` snapshot chain.
        """
        diff_text = _unified_diff(content_before or "", content_after or "", slug)
        if not diff_text:
            return None

        title_ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        final_title = f"{(title or '').strip() or f'{title_ts} {slug}'} "
        commit_id = get_uuid()
        item_id = get_uuid()
        file_id = _wiki_file_id(kb_id, slug)
        now_ts = current_timestamp()
        now_dt = datetime_format(date_time=datetime.datetime.now())

        # Persist the post-save markdown per the configured storage.
        # A failure here logs but doesn't block the commit row — the diff
        # is still meaningful without content_after.
        storage_kind, location = _store_content_after(kb_id, content_after or "")

        # Chain to the previous commit for this page so the history stays
        # ordered even under concurrent writes (auto-regen + user edit).
        parent = (
            FileCommit.select(FileCommit.id)
            .join(
                FileCommitItem,
                on=(FileCommitItem.commit_id == FileCommit.id),
            )
            .where((FileCommit.folder_id == kb_id) & (FileCommitItem.file_id == file_id))
            .order_by(FileCommit.create_time.desc())
            .first()
        )
        parent_id = parent.id if parent else None

        try:
            with DB.atomic():
                FileCommit(
                    id=commit_id,
                    folder_id=kb_id,
                    parent_id=parent_id,
                    # ``message`` stays populated with the same string as
                    # ``title`` so any generic file-commit consumer still
                    # renders something sensible.
                    message=final_title[:512],
                    author_id=user_id or "",
                    file_count=1,
                    tree_state=None,
                    title=final_title[:255],
                    comments=comments or "",
                    create_time=now_ts,
                    create_date=now_dt,
                    update_time=now_ts,
                    update_date=now_dt,
                ).save(force_insert=True)

                FileCommitItem(
                    id=item_id,
                    commit_id=commit_id,
                    file_id=file_id,
                    operation="modify" if content_before else "add",
                    diff=diff_text,
                    content_after_storage=storage_kind or None,
                    content_after_location=location or None,
                    slug_kwd=slug,
                    page_type_kwd=page_type,
                    create_time=now_ts,
                    create_date=now_dt,
                    update_time=now_ts,
                    update_date=now_dt,
                ).save(force_insert=True)
        except Exception:
            logging.exception(
                "record_page_edit: insert failed for kb=%s slug=%s",
                kb_id,
                slug,
            )
            return None

        return commit_id

    @classmethod
    @DB.connection_context()
    def delete_page_history(cls, kb_id: str, page_type: str, slug: str) -> int:
        """Delete all stored versions for one Wiki page.

        Wiki versions are represented by a ``FileCommit`` plus its single
        ``FileCommitItem``.  They are not workspace commits, so removing the
        page must remove both rows instead of leaving an orphaned history
        that can reappear when the same slug is generated again.
        """
        file_id = _wiki_file_id(kb_id, slug)
        commit_ids = [
            row.commit_id
            for row in FileCommitItem.select(FileCommitItem.commit_id).where((FileCommitItem.file_id == file_id) & (FileCommitItem.slug_kwd == slug) & (FileCommitItem.page_type_kwd == page_type))
        ]
        if not commit_ids:
            return 0

        with DB.atomic():
            FileCommitItem.delete().where(FileCommitItem.commit_id.in_(commit_ids)).execute()
            deleted = FileCommit.delete().where((FileCommit.folder_id == kb_id) & FileCommit.id.in_(commit_ids)).execute()
        return deleted

    @classmethod
    @DB.connection_context()
    def delete_all_page_history(cls, kb_id: str) -> int:
        """Delete all Wiki page versions belonging to a knowledge base."""
        commit_ids = [
            row.commit_id
            for row in (
                FileCommitItem.select(FileCommitItem.commit_id)
                .join(FileCommit, on=(FileCommit.id == FileCommitItem.commit_id))
                .where((FileCommit.folder_id == kb_id) & FileCommitItem.slug_kwd.is_null(False) & FileCommitItem.page_type_kwd.is_null(False))
            )
        ]
        if not commit_ids:
            return 0

        with DB.atomic():
            FileCommitItem.delete().where(FileCommitItem.commit_id.in_(commit_ids)).execute()
            deleted = FileCommit.delete().where((FileCommit.folder_id == kb_id) & FileCommit.id.in_(commit_ids)).execute()
        return deleted

    @classmethod
    @DB.connection_context()
    def list_page_commits(
        cls,
        tenant_id: str,
        kb_id: str,
        slug: str,
        page: int = 1,
        page_size: int = 50,
    ) -> tuple[int, list[dict]]:
        """Return (total, items) for one artifact page's history.

        Filters by ``FileCommitItem.slug_kwd``; joins User for nickname.
        Heavy columns (``diff``, ``content_after``) are excluded — the
        detail path fetches them lazily.
        """
        page = max(int(page or 1), 1)
        page_size = max(min(int(page_size or 50), 200), 1)
        file_id = _wiki_file_id(kb_id, slug)

        base = (
            FileCommit.select(
                FileCommit.id,
                FileCommit.title,
                FileCommit.comments,
                FileCommit.author_id,
                FileCommit.create_time,
                FileCommit.create_date,
            )
            .join(FileCommitItem, on=(FileCommitItem.commit_id == FileCommit.id))
            .where((FileCommit.folder_id == kb_id) & (FileCommitItem.file_id == file_id) & (FileCommitItem.slug_kwd == slug))
        )
        total = base.count()
        rows = list(base.order_by(FileCommit.create_time.desc()).paginate(page, page_size).dicts())
        # Preserve the previous response key so callers only re-key once.
        for r in rows:
            r["user_id"] = r.pop("author_id", None)

        user_ids = {r["user_id"] for r in rows if r.get("user_id")}
        nickname_by_id: dict[str, str] = {}
        if user_ids:
            try:
                for u in User.select(User.id, User.nickname).where(User.id.in_(list(user_ids))).dicts():
                    nickname_by_id[u["id"]] = u.get("nickname") or ""
            except Exception:
                logging.exception(
                    "list_page_commits: nickname lookup failed",
                )
        for r in rows:
            r["user_nickname"] = nickname_by_id.get(r.get("user_id") or "", "")
        return total, rows

    @classmethod
    @DB.connection_context()
    def get_page_commit_detail(
        cls,
        tenant_id: str,
        kb_id: str,
        commit_id: str,
    ) -> Optional[dict]:
        """Return one artifact commit including ``diff`` +
        ``content_after`` (resolved from storage), or ``None`` when not
        found. Scoped by ``folder_id == kb_id`` so a leaked commit id
        can't be read cross-tenant.
        """
        commit = FileCommit.get_or_none(
            (FileCommit.id == commit_id) & (FileCommit.folder_id == kb_id),
        )
        if commit is None:
            return None
        item = FileCommitItem.get_or_none(FileCommitItem.commit_id == commit_id)
        if item is None:
            return None

        content_after = _read_content_after(
            kb_id,
            item.content_after_storage or "",
            item.content_after_location or "",
        )

        nickname = ""
        if commit.author_id:
            try:
                u = User.get_or_none(User.id == commit.author_id)
                if u is not None:
                    nickname = u.nickname or ""
            except Exception:
                pass

        return {
            "id": commit.id,
            "tenant_id": tenant_id,
            "kb_id": kb_id,
            "page_type_kwd": item.page_type_kwd,
            "slug": item.slug_kwd,
            "user_id": commit.author_id or None,
            "user_nickname": nickname,
            "title": commit.title,
            "comments": commit.comments,
            "diff": item.diff,
            "content_after": content_after,
            "create_time": commit.create_time,
            "create_date": commit.create_date,
        }

    @classmethod
    @DB.connection_context()
    def get_file_version_history(cls, file_id):
        """Get version history for a specific file across all commits.

        Returns list of dicts: [{"commit_id", "operation", "hash", "create_time", "message"}]
        """
        items = FileCommitItem.select().where(FileCommitItem.file_id == file_id).order_by(FileCommitItem.create_time.desc())

        versions = []
        for item in items:
            commit = cls.get_commit(item.commit_id)
            if commit:
                versions.append(
                    {
                        "commit_id": item.commit_id,
                        "operation": item.operation,
                        "hash": item.new_hash or item.old_hash or "",
                        "create_time": item.create_time,
                        "message": commit.message,
                    }
                )

        return versions


def _lookup_folder_name(folder_id):
    """Look up a folder's display name from the File table."""
    try:
        row = File.get_or_none(File.id == folder_id)
        if row:
            return row.name
    except Exception:
        pass
    return folder_id


def _build_hierarchical_tree(tree_state, root_folder_id):
    """Build a recursive tree from a flat tree_state map.

    Returns {id, name, type: "folder", children: [{file|folder nodes}]}
    Sub-folder hierarchy is resolved from the File table's parent_id.
    """
    # Collect all unique folder IDs from parent_id fields
    folder_ids = {root_folder_id}
    for fid, entry in tree_state.items():
        if isinstance(entry, dict):
            pid = entry.get("parent_id") or root_folder_id
            folder_ids.add(pid)

    # Build a map of folder_id -> parent_folder_id from the File table
    folder_parent_map = {}
    for fid in folder_ids:
        if fid != root_folder_id:
            try:
                row = File.get_or_none(File.id == fid)
                if row:
                    folder_parent_map[fid] = row.parent_id
            except Exception:
                pass

    # Group file entries by parent_id
    files_by_parent = {}
    for fid, entry in tree_state.items():
        if not isinstance(entry, dict):
            continue
        pid = entry.get("parent_id") or root_folder_id
        files_by_parent.setdefault(pid, []).append((fid, entry))

    # Group sub-folder IDs by their parent folder
    children_by_folder = {}
    for sfid, ppid in folder_parent_map.items():
        children_by_folder.setdefault(ppid, []).append(sfid)

    def _build_node(node_id):
        node = {
            "id": node_id,
            "name": _lookup_folder_name(node_id),
            "type": "folder",
            "children": [],
        }
        # File children
        for fid, entry in files_by_parent.get(node_id, []):
            fn = {"id": fid, "name": entry.get("name", fid), "type": "file", "hash": entry.get("hash", ""), "size": entry.get("size", 0), "status": entry.get("status", "1")}
            if entry.get("location"):
                fn["location"] = entry["location"]
            node["children"].append(fn)
        # Sub-folder children (resolved from File table)
        for sfid in children_by_folder.get(node_id, []):
            child = _build_node(sfid)
            if child:
                node["children"].append(child)
        return node

    return _build_node(root_folder_id)


def _compute_file_hash(folder_id, file_id):
    """Compute SHA256 hash of current file content from storage."""
    try:
        file_record = FileService.get_by_id(file_id)
        if not file_record[0]:
            return None
        file = file_record[1]
        if not file.location:
            return None

        storage = settings.STORAGE_IMPL
        if not storage:
            return None

        data = storage.get(folder_id, file.location)
        if data:
            return hashlib.sha256(data).hexdigest()
        return None
    except Exception:
        return None
