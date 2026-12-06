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
import logging
import os
import pathlib
import unicodedata

from api.common.check_team_permission import check_file_team_permission, owns_file_row
from api.db import FileType
from api.db.services import duplicate_name
from api.db.services.document_service import DocumentService
from api.db.services.file2document_service import File2DocumentService
from api.db.services.file_service import FileService
from api.utils.file_utils import filename_type
from common import settings
from common.constants import FileSource
from common.misc_utils import get_uuid, thread_pool_exec

logger = logging.getLogger(__name__)

# RC-156: refusals of the container checks (plan.md §4, §6). "Missing" and "not owned" share the existing strings.
_NOT_A_FOLDER = "Parent is not a folder."
_NAME_EXISTS = "Name already exists in the destination."


def _container_refusal(row, uid, missing_message):
    """RC-156: a row a file-manager write creates or moves entries under must be the caller's own folder."""
    if row is None or not owns_file_row(row, uid):
        return missing_message
    if row.type != FileType.FOLDER.value:
        return _NOT_A_FOLDER
    return None


def _upload_names(pf_folder, file_obj):
    if not file_obj.filename:
        return [pf_folder.name, file_obj.filename]
    return ("/" + file_obj.filename).split("/")


def _check_upload_containers(container_ids, uid):
    for container_id in container_ids:
        e, row = FileService.get_by_id(container_id)
        refusal = _container_refusal(row if e else None, uid, "Can't find this folder!")
        if refusal:
            return refusal
    return None


def _name_key(name):
    """Name equality of the database collation for overlay lookups: case- and accent-insensitive, like MySQL's
    ``utf8mb4_0900_ai_ci`` on ``file.name``. Narrower equivalences of the collation are the stated exception (plan §4):
    the loop's own check still refuses such a file, after earlier files of the request are written."""
    decomposed = unicodedata.normalize("NFKD", name or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def _preflight_upload(pf_id, pf_folder, file_objs, uid):
    """RC-156, whole request, read-only: every container each file's path resolves through must be the caller's own
    folder. The request is simulated in order: entries an earlier file creates (path folders as folders, the file as a
    non-folder, under the name ``duplicate_name`` gives it) are resolved before the database, so ``[a, a/b.txt]`` and
    ``[a, a, a(1)/b.txt]`` are refused here and not after ``a`` is written."""
    created = {}  # (parent key, name key) -> (key, is_folder); keys of created entries are tuples, never row ids

    def _taken(parent, name):
        if (parent, _name_key(name)) in created:
            return True
        return not isinstance(parent, tuple) and bool(list(FileService.query(name=name, parent_id=parent)))

    for index, file_obj in enumerate(file_objs):
        names = _upload_names(pf_folder, file_obj)
        file_len = len(names)
        resolved, current = [(pf_id, None)], pf_id
        for name in names[1:]:
            entry = created.get((current, _name_key(name)))
            if entry is not None:
                resolved.append(entry)
                current = entry[0]
                continue
            if isinstance(current, tuple):
                break
            row = FileService.get_by_pf_id_name(current, name)
            if row is None:
                break
            resolved.append((row.id, None))
            current = row.id
        for key, is_folder in resolved[: min(len(resolved), file_len - 1)]:
            if isinstance(key, tuple):
                if not is_folder:
                    return _NOT_A_FOLDER
                continue
            refusal = _check_upload_containers([key], uid)
            if refusal:
                return refusal
        if len(resolved) < file_len:
            parent = resolved[-1][0]
            for depth in range(len(resolved), file_len - 1):
                key = (index, depth)
                created[(parent, _name_key(names[depth]))] = (key, True)
                parent = key
            created[(parent, _name_key(names[file_len - 1]))] = ((index, file_len - 1), False)
        else:
            # The whole path exists: the loop stores the file under the name duplicate_name gives it.
            parent = resolved[-2][0]
            stored = duplicate_name(lambda **kw: _taken(parent, kw["name"]), name=names[file_len - 1])
            created[(parent, _name_key(stored))] = ((index, file_len - 1), False)
    return None


async def upload_file(tenant_id: str, pf_id: str, file_objs: list):
    """
    Upload files to a folder.

    :param tenant_id: tenant ID
    :param pf_id: parent folder ID
    :param file_objs: list of file objects from request
    :return: (success, result_list) or (success, error_message)
    """
    if not pf_id:
        root_folder = FileService.get_root_folder(tenant_id)
        pf_id = root_folder["id"]

    e, pf_folder = FileService.get_by_id(pf_id)
    if not e:
        return False, "Can't find this folder!"
    refusal = _container_refusal(pf_folder, tenant_id, "Can't find this folder!")
    if refusal:
        return False, refusal
    refusal = await thread_pool_exec(_preflight_upload, pf_id, pf_folder, file_objs, tenant_id)
    if refusal:
        return False, refusal

    file_res = []
    for file_obj in file_objs:
        MAX_FILE_NUM_PER_USER = int(os.environ.get("MAX_FILE_NUM_PER_USER", "0"))
        if 0 < MAX_FILE_NUM_PER_USER <= await thread_pool_exec(DocumentService.get_doc_count, tenant_id):
            return False, "Exceed the maximum file number of a free user!"

        if not file_obj.filename:
            file_obj_names = [pf_folder.name, file_obj.filename]
        else:
            full_path = "/" + file_obj.filename
            file_obj_names = full_path.split("/")
        file_len = len(file_obj_names)

        file_id_list = await thread_pool_exec(FileService.get_id_list_by_id, pf_id, file_obj_names, 1, [pf_id])
        len_id_list = len(file_id_list)
        # RC-156: checked again per file; only a concurrent writer can make this differ from the preflight.
        refusal = await thread_pool_exec(_check_upload_containers, file_id_list[: min(len_id_list, file_len - 1)], tenant_id)
        if refusal:
            return False, refusal

        if file_len != len_id_list:
            e, file = await thread_pool_exec(FileService.get_by_id, file_id_list[len_id_list - 1])
            if not e:
                return False, "Folder not found!"
            last_folder = await thread_pool_exec(FileService.create_folder, file, file_id_list[len_id_list - 1], file_obj_names, len_id_list, tenant_id, tenant_id)
        else:
            e, file = await thread_pool_exec(FileService.get_by_id, file_id_list[len_id_list - 2])
            if not e:
                return False, "Folder not found!"
            last_folder = await thread_pool_exec(FileService.create_folder, file, file_id_list[len_id_list - 2], file_obj_names, len_id_list, tenant_id, tenant_id)

        filetype = filename_type(file_obj_names[file_len - 1])
        location = file_obj_names[file_len - 1]
        while await thread_pool_exec(settings.STORAGE_IMPL.obj_exist, last_folder.id, location):
            location += "_"
        blob = await thread_pool_exec(file_obj.read)
        filename = await thread_pool_exec(duplicate_name, FileService.query, name=file_obj_names[file_len - 1], parent_id=last_folder.id)
        await thread_pool_exec(settings.STORAGE_IMPL.put, last_folder.id, location, blob)
        file_data = {
            "id": get_uuid(),
            "parent_id": last_folder.id,
            "tenant_id": tenant_id,
            "created_by": tenant_id,
            "type": filetype,
            "name": filename,
            "location": location,
            "size": len(blob),
        }
        inserted = await thread_pool_exec(FileService.insert, file_data)
        file_res.append(inserted.to_json())

    return True, file_res


async def create_folder(tenant_id: str, name: str, pf_id: str | None = None, file_type: str | None = None):
    """
    Create a new folder or virtual file.

    :param tenant_id: tenant ID
    :param name: folder name
    :param pf_id: parent folder ID
    :param file_type: file type (folder or virtual)
    :return: (success, result) or (success, error_message)
    """
    # "/" is the root folder name and the path separator used by recursive
    # folder creation, so names containing it collide with the root folder
    # and break path-based lookups.
    if "/" in name:
        return False, 'Folder name cannot contain "/"'

    if not pf_id:
        root_folder = FileService.get_root_folder(tenant_id)
        pf_id = root_folder["id"]

    e, parent = FileService.get_by_id(pf_id)
    refusal = _container_refusal(parent if e else None, tenant_id, "Parent Folder Doesn't Exist!")
    if refusal:
        return False, refusal
    if FileService.query(name=name, parent_id=pf_id):
        return False, "Duplicated folder name in the same folder."

    if (file_type or "").lower() == FileType.FOLDER.value:
        ft = FileType.FOLDER.value
    else:
        ft = FileType.VIRTUAL.value

    file = FileService.insert(
        {
            "id": get_uuid(),
            "parent_id": pf_id,
            "tenant_id": tenant_id,
            "created_by": tenant_id,
            "name": name,
            "location": "",
            "size": 0,
            "type": ft,
        }
    )
    return True, file.to_json()


def list_files(tenant_id: str, args: dict):
    """
    List files under a folder.

    :param tenant_id: tenant ID
    :param args: query arguments (parent_id, keywords, page, page_size, orderby, desc)
    :return: (success, result) or (success, error_message)
    """
    pf_id = args.get("parent_id")
    keywords = args.get("keywords", "")
    page_number = int(args.get("page", 1))
    items_per_page = int(args.get("page_size", 15))
    orderby = args.get("orderby", "create_time")
    desc = args.get("desc", True)

    if not pf_id:
        root_folder = FileService.get_root_folder(tenant_id)
        pf_id = root_folder["id"]
        FileService.init_knowledgebase_docs(pf_id, tenant_id)
        FileService.init_skills_folder(pf_id, tenant_id)

    e, folder = FileService.get_by_id(pf_id)
    if not e:
        return False, "Folder not found!"

    exclude_skills = folder.id == folder.parent_id
    files, total = FileService.get_by_pf_id(tenant_id, pf_id, page_number, items_per_page, orderby, desc, keywords, exclude_skills)

    parent_folder = FileService.get_parent_folder(pf_id)
    if not parent_folder:
        return False, "File not found!"

    return True, {"total": total, "files": files, "parent_folder": parent_folder.to_json()}


def get_parent_folder(file_id: str, user_id: str | None = None):
    """
    Get parent folder of a file with permission check.

    :param file_id: file ID
    :param user_id: user ID for permission validation
    :return: (success, result) or (success, error_message)
    """
    from api.common.check_team_permission import check_file_team_permission

    e, file = FileService.get_by_id(file_id)
    if not e:
        return False, "Folder not found!"

    # Permission check
    if user_id and not check_file_team_permission(file, user_id):
        return False, "no authorization"

    parent_folder = FileService.get_parent_folder(file_id)
    return True, {"parent_folder": parent_folder.to_json()}


def get_all_parent_folders(file_id: str, user_id: str | None = None):
    """
    Get all ancestor folders of a file with permission check.

    :param file_id: file ID
    :param user_id: user ID for permission validation
    :return: (success, result) or (success, error_message)
    """
    from api.common.check_team_permission import check_file_team_permission

    e, file = FileService.get_by_id(file_id)
    if not e:
        return False, "Folder not found!"

    # Permission check
    if user_id and not check_file_team_permission(file, user_id):
        return False, "no authorization"

    parent_folders = FileService.get_all_parent_folders(file_id)
    return True, {"parent_folders": [pf.to_json() for pf in parent_folders]}


async def delete_files(uid: str, file_ids: list, auth_header: str = ""):
    """
    Delete files/folders with team permission check and recursive deletion.

    :param uid: user ID
    :param file_ids: list of file IDs to delete
    :param auth_header: Authorization header for Go backend API calls
    :return: (success, result) or (success, error_message)
    """
    errors: list[str] = []
    success_count = 0
    # Files/folders kept because a document could not be removed (F-L-4). A list, not a set: a
    # file listed directly AND inside a listed folder must still count for that folder.
    kept_while_settling: list[str] = []

    def _get_space_uuid_by_name(tenant_id, space_name, authorization):
        """Get space UUID by space name from Go backend"""
        try:
            import requests

            host = getattr(settings, "HOST_IP", "127.0.0.1")
            # Go service runs on port+4 (9384 by default)
            port = getattr(settings, "HOST_PORT", 9380) + 4
            service_url = f"http://{host}:{port}"

            # List all spaces and find the one matching the name
            url = f"{service_url}/api/v1/skills/spaces"
            headers = {"Content-Type": "application/json"}
            if authorization:
                headers["Authorization"] = authorization

            response = requests.get(url, headers=headers, timeout=10)

            if response.status_code == 200:
                data = response.json()
                if data.get("code") == 0:
                    spaces = data.get("data", {}).get("spaces", [])
                    for space in spaces:
                        if space.get("name") == space_name:
                            return space.get("id")
        except Exception as e:  # noqa: BLE001 - best-effort lookup; any failure falls back to the raw space name
            logger.warning(f"Error getting space UUID: {e}")
        return None

    def _delete_skill_index(tenant_id, space_name, skill_name, authorization):
        """Delete skill index from Go backend.

        Returns:
            bool: True if deletion succeeded (HTTP 200), False otherwise.
        """
        try:
            from urllib.parse import quote

            import requests

            # Construct service URL from settings
            host = getattr(settings, "HOST_IP", "127.0.0.1")
            # Go service runs on port+4 (9384 by default)
            port = getattr(settings, "HOST_PORT", 9380) + 4
            service_url = f"http://{host}:{port}"

            # Get space UUID from space name
            space_uuid = _get_space_uuid_by_name(tenant_id, space_name, authorization)
            space_id = space_uuid if space_uuid else space_name

            url = f"{service_url}/api/v1/skills/index?skill_id={quote(skill_name)}&space_id={quote(space_id)}"
            headers = {"Content-Type": "application/json"}
            if authorization:
                headers["Authorization"] = authorization

            response = requests.delete(url, headers=headers, timeout=10)
            if response.status_code == 200:
                try:
                    data = response.json()
                    if data.get("code") == 0:
                        logger.info(f"Successfully deleted skill index: space={space_name}, skill={skill_name}, status={response.status_code}, code=0")
                        return True
                    else:
                        app_code = data.get("code", "unknown")
                        app_msg = data.get("message", "no message")
                        logger.error(
                            f"Failed to delete skill index: space={space_name}, skill={skill_name}, status={response.status_code}, app_code={app_code}, app_msg={app_msg}, response={response.text}"
                        )
                        return False
                except ValueError as json_err:
                    # JSON decode error - treat as failure
                    logger.error(f"Failed to parse delete response JSON: space={space_name}, skill={skill_name}, error={json_err}, raw_response={response.text}")
                    return False
            else:
                logger.error(f"Failed to delete skill index: space={space_name}, skill={skill_name}, status={response.status_code}, response={response.text}")
                return False
        except Exception as e:  # noqa: BLE001 - deletion is best-effort; any failure is reported as False
            logger.error(f"Exception deleting skill index: space={space_name}, skill={skill_name}, error={e}")
            return False

    def _delete_single_file(file) -> int:
        # Fork (F-L-4): the linked documents go first. remove_document answers False
        # while a document's workers are still settling (invariant 170); the blob, the
        # links and the file row must then stay, or the document is left CANCELed with
        # no file to reparse and no way to finish the delete.
        settling = False
        informs = File2DocumentService.get_by_file_id(file.id)
        for inform in informs:
            doc_id = inform.document_id
            e, doc = DocumentService.get_by_id(doc_id)
            if not e or not doc:
                errors.append(f"Document not found for file {file.id}: {doc_id}")
                continue

            tenant_id = DocumentService.get_tenant_id(doc_id)
            if not tenant_id:
                errors.append(f"Tenant not found for document {doc_id}")
                continue

            if not DocumentService.remove_document(doc, tenant_id):
                settling = True
                errors.append(f"Document {doc_id} of file {file.id} {DocumentService.removal_failure_reason(doc_id)}")
        if settling:
            kept_while_settling.append(file.id)
            return 0

        # RC-171: the rows go first, in one transaction under the File's row lock: only the mappings read above are
        # deleted, and a link that committed meanwhile keeps the File. The object goes only after the row is gone; a
        # kept or failed file is recorded like a settling one, so its folder row and bucket stay too.
        try:
            row_deleted = FileService.delete_file_row_unless_linked(file.id, [inform.id for inform in informs])
        except Exception as e:
            logger.exception(f"Fail to delete file record {file.id}")
            errors.append(f"Failed to delete file record {file.id}: {e}")
            kept_while_settling.append(file.id)
            return 0
        if not row_deleted:
            errors.append(f"File {file.id} was linked to a dataset during the delete; retry the delete")
            kept_while_settling.append(file.id)
            return 0

        try:
            if file.location:
                settings.STORAGE_IMPL.rm(file.parent_id, file.location)
        except Exception as e:
            logger.exception(f"Fail to remove object: {file.parent_id}/{file.location}")
            errors.append(f"Failed to remove object {file.parent_id}/{file.location}: {e}")

        return 1

    def _find_ancestor_skill_space(folder_id, tenant_id):
        """Walk up the folder hierarchy to find an ancestor with source_type == 'skill_space'.

        Returns:
            tuple: (success, folder) where folder has source_type == 'skill_space', or (False, None)
        """
        visited = set()
        current_id = folder_id
        while current_id and current_id not in visited:
            visited.add(current_id)
            success, folder = FileService.get_by_id(current_id)
            if not success or not folder:
                return False, None
            if folder.source_type == "skill_space":
                return True, folder
            # Move to parent
            current_id = folder.parent_id
        return False, None

    def _delete_folder_recursive(folder, tenant_id) -> int:
        deleted = 0
        current_space_name = None
        is_space_folder = folder.source_type == "skill_space"
        is_skill_folder = False

        if not is_space_folder:
            parent_success, parent_folder = FileService.get_by_id(folder.parent_id)
            if parent_success and parent_folder and parent_folder.source_type == "skill_space":
                is_skill_folder = True
                current_space_name = parent_folder.name
                logger.info(f"Identified skill folder '{folder.name}' (parent space: {current_space_name})")
            else:
                ancestor_success, ancestor_folder = _find_ancestor_skill_space(folder.parent_id, tenant_id)
                if ancestor_success and ancestor_folder:
                    is_skill_folder = True
                    current_space_name = ancestor_folder.name
                    logger.info(f"Identified skill folder '{folder.name}' (ancestor space: {current_space_name})")

        if is_space_folder:
            current_space_name = folder.name
            logger.info(f"Processing space folder '{folder.name}' - will delete all skill indexes within")

        sub_files = FileService.list_all_files_by_parent_id(folder.id)
        logger.info(f"Folder '{folder.name}': found {len(sub_files)} children to delete")

        kept_before = len(kept_while_settling)
        for sub_file in sub_files:
            if sub_file.type == FileType.FOLDER.value:
                deleted += _delete_folder_recursive(sub_file, tenant_id)
            else:
                deleted += _delete_single_file(sub_file)
        if len(kept_while_settling) > kept_before:
            # Fork (F-L-4): a file below was kept because its document could not be
            # removed yet; removing the folder row, its skill index or its storage
            # bucket would orphan it.
            kept_while_settling.append(folder.id)
            return deleted

        # Fork (F-L-4): after the children, so a kept child never loses its skill index. If
        # the index delete fails, the folder row stays and a retry repeats it.
        if is_skill_folder and current_space_name and not is_space_folder:
            logger.info(f"Deleting skill index for skill '{folder.name}' in space '{current_space_name}'")
            index_deleted = _delete_skill_index(tenant_id, current_space_name, folder.name, auth_header)
            if not index_deleted:
                logger.error(f"Aborting folder deletion due to index deletion failure: folder={folder.name}, space={current_space_name}")
                errors.append(f"Failed to delete skill index for folder '{folder.name}' in space '{current_space_name}'. Folder deletion aborted to prevent orphaned indexes.")
                return deleted
        try:
            FileService.delete(folder)
        except Exception as e:
            logger.exception(f"Fail to delete folder record {folder.id}")
            errors.append(f"Failed to delete folder record {folder.id}: {e}")
        else:
            deleted += 1

        try:
            if hasattr(settings.STORAGE_IMPL, "remove_bucket"):
                logger.info(f"Removing storage bucket for folder '{folder.name}' (id={folder.id})")
                settings.STORAGE_IMPL.remove_bucket(folder.id)
            else:
                logger.debug(f"Storage implementation does not support remove_bucket, skipping for folder '{folder.name}'")
        except Exception as e:  # noqa: BLE001 - bucket removal is best-effort; storage backends raise SDK-specific errors
            logger.warning(f"Failed to remove storage bucket for folder '{folder.name}' (id={folder.id}): {e}")

        return deleted

    def _rm_sync():
        nonlocal success_count
        for file_id in file_ids:
            e, file = FileService.get_by_id(file_id)
            if not e or not file:
                errors.append(f"File or Folder not found: {file_id}")
                continue
            if not file.tenant_id:
                errors.append(f"Tenant not found for file {file_id}")
                continue
            if not check_file_team_permission(file, uid):
                errors.append(f"No authorization for file {file_id}")
                continue

            if file.source_type == FileSource.KNOWLEDGEBASE:
                continue

            if file.source_type == "skill_space":
                continue

            if file.type == FileType.FOLDER.value:
                success_count += _delete_folder_recursive(file, uid)
                continue

            success_count += _delete_single_file(file)

        if errors:
            return False, {"success_count": success_count, "errors": errors}
        return True, {"success_count": success_count}

    return await thread_pool_exec(_rm_sync)


async def move_files(uid: str, src_file_ids: list, dest_file_id: str | None = None, new_name: str | None = None):
    """
    Move and/or rename files. Follows Linux mv semantics:
    - new_name only: rename in place (no storage operation)
    - dest_file_id only: move to new folder (keep names)
    - both: move and rename simultaneously

    :param uid: user ID
    :param src_file_ids: list of source file IDs
    :param dest_file_id: destination folder ID (optional)
    :param new_name: new name for the file (optional, single file only)
    :return: (success, result) or (success, error_message)
    """
    files = FileService.get_by_ids(src_file_ids)
    if not files:
        return False, "Source files not found!"

    files_dict = {f.id: f for f in files}

    for file_id in src_file_ids:
        file = files_dict.get(file_id)
        if not file:
            return False, "File or folder not found!"
        if not file.tenant_id:
            return False, "Tenant not found!"
        if not check_file_team_permission(file, uid):
            return False, "no authorization"

    dest_folder = None
    if dest_file_id:
        ok, dest_folder = FileService.get_by_id(dest_file_id)
        refusal = _container_refusal(dest_folder if ok else None, uid, "Parent folder not found!")
        if refusal:
            return False, refusal

    if new_name:
        file = files_dict[src_file_ids[0]]
        if "/" in new_name:
            return False, 'Name cannot contain "/"'
        if file.type != FileType.FOLDER.value and pathlib.Path(new_name.lower()).suffix != pathlib.Path(file.name.lower()).suffix:
            return False, "The extension of file can't be changed"
        target_parent_id = dest_folder.id if dest_folder else file.parent_id
        for f in FileService.query(name=new_name, parent_id=target_parent_id):
            if f.name == new_name:
                return False, "Duplicated file name in the same folder."

    if dest_folder:
        for file in files:
            if file.type == FileType.FOLDER.value and file.id == dest_folder.id:
                return False, "Cannot move a folder to itself."
        # Check if any source folder is an ancestor of the destination folder
        # to prevent infinite recursion in _move_entry_recursive
        dest_ancestors = FileService.get_all_parent_folders(dest_folder.id)
        dest_ancestor_ids = {f.id for f in dest_ancestors}
        for file in files:
            if file.type == FileType.FOLDER.value and file.id in dest_ancestor_ids:
                return False, "Cannot move a folder into its own subfolder."
        # RC-156 / OQ4 (folder sources): a folder never merges into an existing entry of the destination, whose owner
        # and kind are unchecked; refused before the first write, with the same lookup (and collation) the move uses.
        for file in files:
            if file.type != FileType.FOLDER.value:
                continue
            effective_name = new_name or file.name
            if any(row.id != file.id for row in FileService.query(name=effective_name, parent_id=dest_folder.id)):
                return False, _NAME_EXISTS
            if any(other.id != file.id and (new_name or other.name) == effective_name for other in files):
                return False, _NAME_EXISTS

    def _move_entry_recursive(source_file_entry, dest_folder_entry, override_name=None):
        if source_file_entry.id == dest_folder_entry.id:
            raise RuntimeError("The folder is already in the target location. There is no need to move it.")
        effective_name = override_name or source_file_entry.name

        if source_file_entry.type == FileType.FOLDER.value:
            existing = list(FileService.query(name=effective_name, parent_id=dest_folder_entry.id))
            # RC-156: never reuse an existing row as the container (its owner and kind are unchecked); this also covers
            # a row created after the preflight and a case-variant name on a case-insensitive collation.
            if any(row.id != source_file_entry.id for row in existing):
                raise RuntimeError(_NAME_EXISTS)
            if existing:
                raise RuntimeError("The folder is already in the target location. There is no need to move it.")
            new_folder = FileService.insert(
                {
                    "id": get_uuid(),
                    "parent_id": dest_folder_entry.id,
                    "tenant_id": source_file_entry.tenant_id,
                    "created_by": source_file_entry.tenant_id,
                    "name": effective_name,
                    "location": "",
                    "size": 0,
                    "type": FileType.FOLDER.value,
                }
            )

            sub_files = FileService.list_all_files_by_parent_id(source_file_entry.id)
            for sub_file in sub_files:
                _move_entry_recursive(sub_file, new_folder)

            FileService.delete_by_id(source_file_entry.id)
            return

        # Non-folder file
        need_storage_move = dest_folder_entry.id != source_file_entry.parent_id
        updates = {}

        if need_storage_move:
            new_location = effective_name
            while settings.STORAGE_IMPL.obj_exist(dest_folder_entry.id, new_location):
                new_location += "_"
            try:
                moved = settings.STORAGE_IMPL.move(
                    source_file_entry.parent_id,
                    source_file_entry.location,
                    dest_folder_entry.id,
                    new_location,
                )
            except Exception as storage_err:  # noqa: BLE001 - re-raised as RuntimeError with context; storage backends raise SDK-specific errors
                raise RuntimeError(f"Move file failed at storage layer: {storage_err!s}")
            if moved is False:
                raise RuntimeError("Move file failed at storage layer")
            updates["parent_id"] = dest_folder_entry.id
            updates["location"] = new_location

        if override_name:
            updates["name"] = override_name

        if updates:
            FileService.update_by_id(source_file_entry.id, updates)

        if override_name:
            _rename_linked_documents(source_file_entry.id, override_name)

    def _rename_linked_documents(file_id, name):
        informs = File2DocumentService.get_by_file_id(file_id)
        for inform in informs:
            if not DocumentService.update_by_id(inform.document_id, {"name": name}):
                raise RuntimeError("Database error (Document rename)!")

    def _move_or_rename_sync():
        if dest_folder:
            for file in files:
                _move_entry_recursive(file, dest_folder, override_name=new_name)
        else:
            # Pure rename: no storage operation needed
            file = files[0]
            if not FileService.update_by_id(file.id, {"name": new_name}):
                return False, "Database error (File rename)!"
            try:
                _rename_linked_documents(file.id, new_name)
            except RuntimeError as e:
                return False, str(e)
        return True, True

    try:
        return await thread_pool_exec(_move_or_rename_sync)
    except RuntimeError as e:
        return False, str(e)


def get_file_content(uid: str, file_id: str):
    """
    Get file content and metadata for download.

    :param uid: user ID
    :param file_id: file ID
    :return: (success, (blob, file_obj)) or (success, error_message)
    """
    e, file = FileService.get_by_id(file_id)
    if not e:
        return False, "document not found"
    if not check_file_team_permission(file, uid):
        return False, "no authorization"
    return True, file
