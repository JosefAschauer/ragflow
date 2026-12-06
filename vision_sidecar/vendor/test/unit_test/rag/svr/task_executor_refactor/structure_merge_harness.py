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
"""Shared fakes for the dataset structure merger pins (invariants 172 and 230).

``FakeStore`` is an in-memory docStoreConn: list filters, ``id`` lists, sorts with missing fields last, and returns
only the requested fields, like the real adapters. ``FakeLease`` replaces ``StructureLease`` with a scripted renew
outcome. Doc rows are built with the real constructor (``_struct_to_doc_storage_doc``), so every pin sees the real
row projection."""

import threading
from unittest.mock import MagicMock, patch

from rag.svr.task_executor_refactor import dataset_structure_merger as dsm

KB = "kb1"
TENANT = "tenant1"


class FakeStore:
    def __init__(self, rows=()):
        self.rows = {r["id"]: dict(r) for r in rows}
        self.fail = {}  # op -> predicate(args) -> raise
        self.refuse_insert = None  # predicate(rows) -> return an error list
        self.refresh_result = True
        self.calls = []

    @staticmethod
    def _match(row, cond):
        for key, want in cond.items():
            if key == "must_not" or isinstance(want, dict):
                continue
            have = row.get(key)
            wants = want if isinstance(want, list) else [want]
            if isinstance(have, list):
                if not set(map(str, have)) & set(map(str, wants)):
                    return False
            elif have not in wants:
                return False
        return True

    def _maybe_fail(self, op, arg):
        rule = self.fail.get(op)
        if rule and rule(arg):
            raise RuntimeError(f"injected {op} failure")

    def index_exist(self, *_a):
        return True

    index_exist_strict = index_exist  # invariant 318: the merger's probes are strict

    def search(self, fields, _hl, cond, _m, order_by, offset, limit, index, kbs):
        self.calls.append(("search", cond, tuple(f for f, _ in (getattr(order_by, "fields", None) or []))))
        self._maybe_fail("search", cond)
        hits = [dict(r) for r in self.rows.values() if self._match(r, cond)]
        for field_name, _direction in reversed(getattr(order_by, "fields", None) or []):
            hits.sort(key=lambda r: (r.get(field_name) is None, str(r.get(field_name) or "")))
        return hits[offset : offset + limit]

    def get_fields(self, res, fields):
        return {r["id"]: {f: r[f] for f in fields if f in r} for r in res}

    def get_doc_ids(self, res):
        return [r["id"] for r in res]

    def insert(self, rows, index, kb_id, refresh=True):
        self.calls.append(("insert", [r["id"] for r in rows]))
        self._maybe_fail("insert", rows)
        if self.refuse_insert and self.refuse_insert(rows):
            return ["bulk insert error"]
        for r in rows:
            self.rows[r["id"]] = dict(r)
        return []

    def delete(self, cond, index, kb_id):
        self.calls.append(("delete", cond))
        self._maybe_fail("delete", cond)
        doomed = [i for i, r in self.rows.items() if self._match(r, cond) and (not isinstance(cond.get("id"), list) or i in cond["id"])]
        for i in doomed:
            del self.rows[i]
        return len(doomed)

    def refresh_idx(self, index):
        self.calls.append(("refresh", index))
        self._maybe_fail("refresh", index)
        return self.refresh_result

    # inspection
    def dataset_rows(self, template_id=None):
        return [
            r
            for r in self.rows.values()
            if r.get("scope_kwd") == "dataset"
            and r.get("knowledge_graph_kwd") in ("entity", "relation")
            and (template_id is None or template_id in (r.get("compilation_template_ids") or []))
        ]

    def doc_rows(self):
        return [r for r in self.rows.values() if r.get("scope_kwd") == "doc"]

    def ops(self, op):
        return [c for c in self.calls if c[0] == op]


class FakeLease:
    """``StructureLease`` stand-in. ``lose(lease, store)`` decides whether a renew fails; every call records its
    thread."""

    acquire_ok = True
    lose = staticmethod(lambda lease, store: False)
    store = None
    instances: list = []

    def __init__(self, kb_id, owner, blocking_timeout=None):
        self.kb_id = kb_id
        self.owner = owner
        self.renews = 0
        self.released = False
        self.threads = []
        FakeLease.instances.append(self)

    def acquire(self):
        self.threads.append(threading.get_ident())
        return FakeLease.acquire_ok

    def renew(self):
        self.threads.append(threading.get_ident())
        self.renews += 1
        if FakeLease.lose(self, FakeLease.store):
            raise dsm.StructureLeaseLost(f"lost the dataset structure lease of kb={self.kb_id}")

    def release(self):
        self.threads.append(threading.get_ident())
        self.released = True


def reset_lease(acquire_ok=True, lose=None, store=None):
    FakeLease.acquire_ok = acquire_ok
    FakeLease.lose = staticmethod(lose or (lambda lease, store: False))
    FakeLease.store = store
    FakeLease.instances = []


class Published:
    """The KB's ``structure_published`` column."""

    def __init__(self, entries=None):
        self.entries = list(entries or [])
        self.writes = []

    def get(self, kb_id):
        return [dict(e) for e in self.entries]

    def set(self, kb_id, entries):
        self.writes.append([dict(e) for e in entries])
        self.entries = [dict(e) for e in entries]

    def pairs(self):
        return sorted((e["template_id"], e["compile_kwd"], e["kind"]) for e in self.entries)


def doc_row(name, *, kind="entity", doc="d1", template="t1", compile_kwd="ck", stamp="knowledge_graph", chunks=("c1",), description="", src="", tgt=""):
    """A document-scope entity/relation row from the real constructor."""
    from rag.advanced_rag.knowlege_compile.structure import _struct_to_doc_storage_doc

    if kind == "entity":
        payload = {"name": name, "type": "org", "description": description or f"{name} description"}
        src_field = tgt_field = None
    else:
        payload = {"type": name, "description": description}
        if src:
            payload["source"] = src
        if tgt:
            payload["target"] = tgt
        src_field, tgt_field = "source", "target"
    row = _struct_to_doc_storage_doc(
        payload,
        compile_kwd,
        doc,
        f"{doc}.pdf",
        list(chunks),
        [0.1, 0.2, 0.3, 0.4],
        kind,
        src_field=src_field,
        target_field=tgt_field,
        compilation_template_id=template,
        compilation_template_kind=stamp,
    )
    row["kb_id"] = KB
    return row


def dataset_row(row_id, *, template="t1", compile_kwd="ck", stamp="knowledge_graph", kind="entity", key=None):
    row = {
        "id": row_id,
        "kb_id": KB,
        "doc_id": KB,
        "scope_kwd": "dataset",
        "knowledge_graph_kwd": kind,
        "compile_kwd": compile_kwd,
        "compilation_template_ids": [template],
        "content_with_weight": "{}",
    }
    if stamp:
        row["compilation_template_kind_kwd"] = stamp
    if key is not None:
        row["structure_key_kwd"] = key
    return row


def make_ctx(task_type="structure", cancel=None):
    ctx = MagicMock()
    ctx.task_type = task_type
    ctx.tenant_id = TENANT
    ctx.kb_id = KB
    ctx.id = "task1"
    ctx.language = "English"
    ctx.has_canceled_func = cancel or MagicMock(return_value=False)
    ctx.progress_cb = MagicMock()
    return ctx


def saved_kinds(kinds: dict):
    """get_saved for ``{template_id: kind}``; a template absent from the map is invalidated (None)."""

    def _get_saved(template_id, tenant_id):
        if template_id not in kinds:
            return None
        return {"kind": kinds[template_id]}

    return _get_saved


async def run_merge(store, *, task_type="structure", get_saved=None, published=None, disabled=(), kb_found=True, cancel=None, lease=None):
    ctx = make_ctx(task_type, cancel)
    published = published if published is not None else Published()
    if lease is None:
        reset_lease(store=store)
    else:
        reset_lease(store=store, **lease)
    kb = MagicMock(embd_id="e", tenant_embd_id=None, tenant_id=TENANT)
    get_saved = get_saved or saved_kinds({"t1": "knowledge_graph"})
    # The docStoreConn patch goes LAST: resolving the other patch targets imports api modules, which can
    # re-initialise common.settings and overwrite an earlier patch.
    with (
        patch("api.db.services.knowledgebase_service.KnowledgebaseService.get_by_id", return_value=(kb_found, kb if kb_found else None)),
        patch("api.db.services.knowledgebase_service.KnowledgebaseService.get_structure_published", side_effect=published.get),
        patch("api.db.services.knowledgebase_service.KnowledgebaseService.set_structure_published", side_effect=published.set),
        patch("api.db.joint_services.tenant_model_service.resolve_model_config", return_value=MagicMock()),
        patch("api.db.joint_services.tenant_model_service.get_model_config_by_id", return_value=MagicMock()),
        patch("api.db.services.llm_service.LLMBundle", return_value=None),
        patch("api.db.services.compilation_template_service.CompilationTemplateService.get_saved", side_effect=get_saved),
        patch.object(dsm, "_disabled_doc_ids", return_value=set(disabled)),
        patch.object(dsm, "StructureLease", FakeLease),
        patch.object(dsm.settings, "docStoreConn", store, create=True),
    ):
        await dsm.run_structure_merge(ctx)
    return ctx.progress_cb, published


def final(progress):
    return progress.call_args_list[-1].args
