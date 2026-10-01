import copy
import json
import unittest
from pathlib import Path

from prototype import Authority, ContractRejected


FIXTURE = json.loads((Path(__file__).parent / "fixtures/synthetic_source_fields.v1.json").read_text())
ENVELOPES = json.loads((Path(__file__).parent / "fixtures/envelopes.v1.json").read_text())


def authority():
    return Authority("tenant-a", "kb-a", "doc-a", "task-a", 2, 7, "user-a", {"kb-a"}, now=100, snapshot_sha256=FIXTURE["snapshot_sha256"])


def mutation_result():
    return copy.deepcopy(ENVELOPES["ingestion_result"])


def query_pair():
    return copy.deepcopy(ENVELOPES["query_request"]), copy.deepcopy(ENVELOPES["terminal_event"])


class ContractPrototypeTests(unittest.TestCase):
    def test_duplicate_mutation_is_noop_and_conflicting_reuse_rejected(self):
        state = authority()
        result = mutation_result()
        self.assertEqual(state.apply_mutation_result(result), ["applied"])
        self.assertEqual(state.apply_mutation_result(result), ["duplicate_noop"])
        self.assertEqual(len(state.applied), 1)
        result["mutations"][0]["payload"]["img_id"] = "different"
        with self.assertRaisesRegex(ContractRejected, "reused"):
            state.apply_mutation_result(result)
        self.assertEqual(len(state.applied), 1)

    def test_duplicate_inside_batch_and_changed_intent_id(self):
        state, result = authority(), mutation_result()
        result["mutations"].append(copy.deepcopy(result["mutations"][0]))
        self.assertEqual(state.apply_mutation_result(result), ["applied", "duplicate_noop"])
        self.assertEqual(len(state.applied), 1)
        next_result = mutation_result()
        next_result["mutations"][0]["intent_id"] = "another-intent"
        self.assertEqual(state.apply_mutation_result(next_result), ["applied"])
        self.assertEqual(len(state.applied), 2)

    def test_malformed_or_unhandled_mutation_batch_is_atomic(self):
        edits = (
            lambda r: r["mutations"][0].update(operation="arbitrary_write"),
            lambda r: r["mutations"][0].update(intent_id=""),
            lambda r: r["mutations"][0]["target"].update(resource_id=""),
            lambda r: r["mutations"][0]["precondition"].update(expected_state="indexed"),
            lambda r: r["mutations"][0]["payload"].update(kb_id="kb-b"),
            lambda r: r["mutations"][0]["payload"].update(id="wrong-point"),
        )
        for edit in edits:
            with self.subTest(edit=edit):
                state, result = authority(), mutation_result()
                result["mutations"].append(copy.deepcopy(result["mutations"][0]))
                edit(result)
                with self.assertRaises(ContractRejected):
                    state.apply_mutation_result(result)
                self.assertEqual(state.applied, [])

    def test_cancelled_generation_rejects_mutation_and_terminal(self):
        state = authority()
        state.cancelled = True
        with self.assertRaises(ContractRejected):
            state.apply_mutation_result(mutation_result())
        request, event = query_pair()
        with self.assertRaises(ContractRejected):
            state.accept_terminal(request, event)
        self.assertEqual(state.applied, [])
        self.assertEqual(state.saved_turns, [])

    def test_stale_and_foreign_mutations_rejected_before_effects(self):
        for change in (
            lambda r: r["identity"].update(generation=1),
            lambda r: r["identity"].update(task_id="task-b"),
            lambda r: r["mutations"][0]["target"].update(tenant_id="tenant-b"),
            lambda r: r["mutations"][0]["target"].update(dataset_id="kb-b"),
            lambda r: r["mutations"][0]["precondition"].update(generation=1),
        ):
            with self.subTest(change=change):
                state, result = authority(), mutation_result()
                change(result)
                with self.assertRaises(ContractRejected):
                    state.apply_mutation_result(result)
                self.assertEqual(state.applied, [])

    def test_terminal_answer_and_reference_round_trip_unchanged(self):
        state = authority()
        request, event = query_pair()
        original = json.dumps(event["reference"], ensure_ascii=False, separators=(",", ":"))
        accepted = state.accept_terminal(request, event)
        self.assertEqual(accepted["answer"], event["answer"])
        self.assertEqual(json.dumps(accepted["reference"], ensure_ascii=False, separators=(",", ":")), original)
        self.assertEqual(state.saved_turns[0], accepted)
        event["reference"]["chunks"][0]["img_id"] = "mutated-after-save"
        self.assertEqual(state.saved_turns[0]["reference"]["chunks"][0]["img_id"], "kb-a/image-1")

    def test_terminal_retry_is_once_per_query_and_conflict_rejected(self):
        state = authority()
        request, event = query_pair()
        first = state.accept_terminal(request, event)
        self.assertEqual(state.accept_terminal(request, event), first)
        self.assertEqual(len(state.saved_turns), 1)
        changed = copy.deepcopy(event)
        changed["answer"] = "different"
        with self.assertRaisesRegex(ContractRejected, "conflicting terminal"):
            state.accept_terminal(request, changed)
        self.assertEqual(len(state.saved_turns), 1)

    def test_terminal_snapshot_and_side_effects_fail_closed(self):
        for edit in (
            lambda q, e: q["snapshot"].update(sha256="b" * 64),
            lambda q, e: e.update(snapshot_sha256="b" * 64),
            lambda q, e: e["side_effect_intents"].append({"intent_id": "harvest-1", "operation": "visual_graph_harvest", "payload": {}}),
        ):
            with self.subTest(edit=edit):
                state = authority()
                request, event = query_pair()
                edit(request, event)
                with self.assertRaises(ContractRejected):
                    state.accept_terminal(request, event)
                self.assertEqual(state.saved_turns, [])

    def test_query_rejects_stale_revoked_and_cross_scope_results(self):
        edits = (
            lambda q, e: e.update(generation=1),
            lambda q, e: e.update(tenant_id="tenant-b"),
            lambda q, e: e.update(dataset_ids=["kb-b"]),
            lambda q, e: e["reference"]["chunks"][0].update(kb_id="kb-b"),
            lambda q, e: q["delegation"].update(authorization_epoch=6),
            lambda q, e: q["delegation"].update(expires_at=99),
            lambda q, e: q["candidate_access"].update(dataset_ids=["kb-b"]),
        )
        for edit in edits:
            with self.subTest(edit=edit):
                state = authority()
                request, event = query_pair()
                edit(request, event)
                with self.assertRaises(ContractRejected):
                    state.accept_terminal(request, event)
                self.assertEqual(state.saved_turns, [])


if __name__ == "__main__":
    unittest.main()
