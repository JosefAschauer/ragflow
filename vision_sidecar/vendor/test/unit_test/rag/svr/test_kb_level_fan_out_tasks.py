"""Pin: every KB-scoped task type hydrates its tenant.

KB-level tasks carry GRAPH_RAPTOR_FAKE_DOC_ID as their doc id, so the executor
must re-read them through the Document -> Knowledgebase -> Tenant join to learn
`tenant_id`. A type missing from that set never gets the join and dies at
startup with "Task must contain 'tenant_id'" — which is exactly what happened
to `visual_graph`, whose auto-queued builds could never run.
"""

from api.db import KB_LEVEL_FAN_OUT_TASK_TYPES, PIPELINE_SPECIAL_PROGRESS_FREEZE_TASK_TYPES


def test_visual_graph_is_a_kb_level_fan_out_task():
    assert "visual_graph" in KB_LEVEL_FAN_OUT_TASK_TYPES


def test_every_kb_scoped_queue_type_can_hydrate_its_tenant():
    """The queue helper must use the shared fan-out set as its sole authority."""
    import inspect

    from api.db.services.document_service import queue_raptor_o_graphrag_tasks

    source = inspect.getsource(queue_raptor_o_graphrag_tasks)
    assert "ty in KB_LEVEL_FAN_OUT_TASK_TYPES" in source


def test_wiki_and_structure_rebuilds_are_queueable_fan_out_tasks():
    expected = {
        "wiki",
        "artifact",
        "structure_graph",
        "structure_mindmap",
        "timeline",
        "session_graph",
        "session_essence",
        "structure",
    }
    assert expected <= KB_LEVEL_FAN_OUT_TASK_TYPES


def test_fan_out_membership_is_not_tied_to_progress_freezing():
    """Reading the fan-out decision off the progress-freeze set is what hid the
    bug; they may overlap but must stay separately editable."""
    assert PIPELINE_SPECIAL_PROGRESS_FREEZE_TASK_TYPES <= KB_LEVEL_FAN_OUT_TASK_TYPES
    assert KB_LEVEL_FAN_OUT_TASK_TYPES is not PIPELINE_SPECIAL_PROGRESS_FREEZE_TASK_TYPES
