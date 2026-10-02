"""Pins for the visual-graph batch-tail auto-queue hook.

The hook rides update_progress's settle loop — a hot invariant path — so its
contract is: opt-in only, last-finisher only, and it may NEVER raise into
the caller regardless of what breaks inside.
"""

from types import SimpleNamespace

from api.db.services.document_service import DocumentService


class _Expr:
    def __and__(self, other):
        return self

    def __rand__(self, other):
        return self


class _Field:
    def __eq__(self, other):  # noqa: PLW3201 - peewee-style expression building
        return _Expr()

    def __ne__(self, other):
        return _Expr()

    def __hash__(self):
        return 0


class _CountChain:
    """Just enough of a peewee model for the hook's last-finisher query:
    attribute access yields expression-building fields (a bare stub raised
    AttributeError inside the never-raises hook — a vacuous pass)."""

    id = _Field()
    kb_id = _Field()
    run = _Field()

    def __init__(self, count):
        self._count = count

    def select(self, *a, **k):
        return self

    def where(self, *a, **k):
        return self

    def count(self):
        return self._count


def test_hook_never_raises_even_when_everything_inside_breaks(monkeypatch):
    from api.db.services import document_service as ds

    monkeypatch.setattr(
        ds.KnowledgebaseService, "get_by_id", staticmethod(lambda kb_id: (_ for _ in ()).throw(RuntimeError("boom")))
    )
    # Must not propagate — the settle loop depends on it.
    DocumentService._maybe_queue_visual_graph({"id": "d1", "kb_id": "kb1"})


def test_hook_is_opt_in_and_queues_only_at_batch_tail(monkeypatch):
    from api.db.services import document_service as ds

    queued = []
    monkeypatch.setattr(ds, "queue_raptor_o_graphrag_tasks", lambda **kw: queued.append(kw) or "task-1")

    # 1) feature off -> nothing queued
    monkeypatch.setattr(
        ds.KnowledgebaseService,
        "get_by_id",
        staticmethod(lambda kb_id: (True, SimpleNamespace(id="kb1", parser_config={}, visual_graph_task_id=None))),
    )
    monkeypatch.setattr(DocumentService, "model", _CountChain(0))
    DocumentService._maybe_queue_visual_graph({"id": "d1", "kb_id": "kb1"})
    assert queued == []

    # 2) enabled + siblings still running -> not the tail, nothing queued
    monkeypatch.setattr(
        ds.KnowledgebaseService,
        "get_by_id",
        staticmethod(lambda kb_id: (True, SimpleNamespace(id="kb1", parser_config={"visual_graph_enabled": True}, visual_graph_task_id=None))),
    )
    monkeypatch.setattr(DocumentService, "model", _CountChain(2))
    DocumentService._maybe_queue_visual_graph({"id": "d1", "kb_id": "kb1"})
    assert queued == []

    # 3) enabled + last finisher -> queued once with our task type
    saved = {}
    monkeypatch.setattr(ds.KnowledgebaseService, "update_by_id", staticmethod(lambda kb_id, patch: saved.update(patch) or True))
    monkeypatch.setattr(DocumentService, "model", _CountChain(0))
    DocumentService._maybe_queue_visual_graph({"id": "d1", "kb_id": "kb1"})
    assert len(queued) == 1
    assert queued[0]["ty"] == "visual_graph"
    assert saved == {"visual_graph_task_id": "task-1"}
