#
#  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
#
#  Licensed under the Apache License, Version 2.0 (the "License");
#  you may not use this file except in compliance with the License.
#

"""Replace a scope of doc-store rows without deleting before the new rows are stored (invariant 228).

A doc store answers a refused write with an error list rather than raising (Qdrant refuses the whole batch), so a
writer that deletes first and then inserts loses the old rows on a refusal. `replace_rows` lists the scope, inserts,
checks the answer, and only then deletes the listed ids the insert did not rewrite. Infinity's `insert` deletes the
incoming ids itself before inserting, so on Infinity a failed insert still loses the rows it would have replaced
(an adapter limitation, recorded under invariant 213).
"""

from collections.abc import Callable

from common import settings
from common.doc_store.doc_store_base import OrderByExpr
from common.misc_utils import thread_pool_exec

REPLACE_LIST_PAGE = 500


class RowReplaceError(RuntimeError):
    """The store refused the new rows, or the stale rows could not be listed or removed."""


async def list_row_ids(scope: dict, sort_fields: tuple[str, ...], index: str, kb_id: str) -> set[str]:
    """Every row id the scope condition matches. ES pages past 10k with search_after on the sort and cannot sort on
    ``id``, so the caller names a sort that orders the scope."""
    ids: set[str] = set()
    offset = 0
    while True:
        order_by = OrderByExpr()
        for field_name in sort_fields:
            order_by.asc(field_name)
        res = await thread_pool_exec(
            settings.docStoreConn.search, ["id"], [], scope, [], order_by, offset, REPLACE_LIST_PAGE, index, [kb_id]
        )
        # The adapters' row-id API: ES `get_fields` drops a hit whose `_source` lacks a requested field.
        page = settings.docStoreConn.get_doc_ids(res)
        if not page:
            return ids
        ids.update(str(i) for i in page)
        if len(page) < REPLACE_LIST_PAGE:
            return ids
        offset += REPLACE_LIST_PAGE


async def replace_rows(
    scope: dict,
    rows: list[dict],
    sort_fields: tuple[str, ...],
    index: str,
    kb_id: str,
    what: str,
    check: Callable[[], None] | None = None,
) -> None:
    """Store ``rows`` as the whole content of ``scope``. Raises RowReplaceError when the store refuses them (the
    old rows stay) or when stale rows cannot be removed.

    ``check`` (invariant 230) runs after the listing, before the insert, and again before the stale delete; it raises
    to stop the replacement before the write it guards (a writer that lost its lease writes nothing further)."""
    listed = await list_row_ids(scope, sort_fields, index, kb_id)
    new_ids = {str(r["id"]) for r in rows}
    if rows:
        if check is not None:
            check()
        errors = await thread_pool_exec(settings.docStoreConn.insert, rows, index, kb_id)
        if errors:
            raise RowReplaceError(f"{what}: store refused {len(errors)} of {len(rows)} rows: {list(errors)[:3]}")
    stale = sorted(listed - new_ids)
    if not stale:
        # Never delete with an empty id list: ES and Infinity drop it and match the whole KB (RC-53).
        return
    if check is not None:
        check()
    await thread_pool_exec(settings.docStoreConn.delete, {**scope, "id": stale}, index, kb_id)
    left = await list_row_ids({**scope, "id": stale}, sort_fields, index, kb_id)
    if left:
        raise RowReplaceError(f"{what}: {len(left)} stale rows could not be removed")
