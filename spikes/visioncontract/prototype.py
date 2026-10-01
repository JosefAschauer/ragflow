"""Offline proposal for the Go mutation applier and query terminal acceptor.

No fork or Go runtime code is imported. This proves contract invariants only.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any


class ContractRejected(ValueError):
    pass


MUTATION_OPERATIONS = frozenset({
    "create_vision_collection", "upsert_vision_point", "upsert_text_point",
    "patch_text_payload", "patch_vision_payload", "delete_text_points",
    "delete_vision_points", "delete_payload_fields", "put_object",
    "delete_object", "stamp_enrichment_version", "upsert_document_metadata",
})
POINT_UPSERTS = frozenset({"upsert_vision_point", "upsert_text_point"})


def _object(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ContractRejected(f"{label} must be an object")
    return value


def _nonempty(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ContractRejected(f"{label} must be a nonempty string")
    return value


def _generation(value: Any, label: str) -> int:
    if type(value) is not int or value < 1:
        raise ContractRejected(f"{label} must be a positive integer")
    return value


def _dataset_ids(value: Any, label: str) -> set[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise ContractRejected(f"{label} must be an array of nonempty strings")
    return set(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


@dataclass
class Authority:
    tenant_id: str
    dataset_id: str
    document_id: str
    task_id: str
    generation: int
    authorization_epoch: int
    user_id: str
    allowed_dataset_ids: set[str]
    now: int
    snapshot_sha256: str
    document_state: str = "text_staged"
    cancelled: bool = False
    seen_intents: dict[tuple[str, str, str, int, str], str] = field(default_factory=dict)
    applied: list[dict[str, Any]] = field(default_factory=list)
    saved_turns: list[dict[str, Any]] = field(default_factory=list)
    terminal_by_query: dict[tuple[str, int], tuple[str, dict[str, Any]]] = field(default_factory=dict)

    def _identity(self, identity: Any) -> None:
        identity = _object(identity, "identity")
        for key in ("tenant_id", "dataset_id", "document_id", "task_id"):
            _nonempty(identity.get(key), f"identity.{key}")
        _generation(identity.get("generation"), "identity.generation")
        if identity["task_id"] != self.task_id:
            raise ContractRejected("foreign task identity")
        expected = (self.tenant_id, self.dataset_id, self.document_id, self.generation)
        got = tuple(identity.get(k) for k in ("tenant_id", "dataset_id", "document_id", "generation"))
        if got != expected:
            raise ContractRejected("stale generation or foreign document scope")
        if self.cancelled:
            raise ContractRejected("cancelled generation")

    def apply_mutation_result(self, result: dict[str, Any]) -> list[str]:
        if result.get("contract") != "ingestion-mutation/v1" or result.get("kind") != "result":
            raise ContractRejected("unsupported mutation contract")
        self._identity(result.get("identity"))
        if result.get("snapshot_sha256") != self.snapshot_sha256:
            raise ContractRejected("settings/model snapshot changed")
        if _object(result.get("commit_group"), "commit_group").get("visibility") != "after_all_intents_applied":
            raise ContractRejected("unsupported visibility")
        # Validate the whole batch before any effect. Production needs a durable ledger,
        # generation CAS and compensation; this in-memory list is deliberately offline.
        staged: list[tuple[tuple[str, str, str, int, str], str, dict[str, Any]]] = []
        outcomes: list[str] = []
        batch_seen: dict[tuple[str, str, str, int, str], str] = {}
        mutations = result.get("mutations")
        if not isinstance(mutations, list):
            raise ContractRejected("mutations must be an array")
        for item in mutations:
            intent = _object(item, "mutation")
            intent_id = _nonempty(intent.get("intent_id"), "intent_id")
            operation = _nonempty(intent.get("operation"), "operation")
            if operation not in MUTATION_OPERATIONS:
                raise ContractRejected("unsupported mutation operation")
            target = _object(intent.get("target"), "target")
            for field_name in ("tenant_id", "dataset_id", "document_id", "resource_id"):
                _nonempty(target.get(field_name), f"target.{field_name}")
            if tuple(target.get(k) for k in ("tenant_id", "dataset_id", "document_id")) != (
                self.tenant_id, self.dataset_id, self.document_id
            ):
                raise ContractRejected("cross-tenant or cross-dataset mutation")
            precondition = _object(intent.get("precondition"), "precondition")
            _generation(precondition.get("generation"), "precondition.generation")
            if precondition["generation"] != self.generation:
                raise ContractRejected("stale mutation precondition")
            if precondition.get("expected_state") != self.document_state:
                raise ContractRejected("stale document state")
            payload = _object(intent.get("payload"), "payload")
            payload_scope = {
                "tenant_id": self.tenant_id, "dataset_id": self.dataset_id,
                "kb_id": self.dataset_id, "document_id": self.document_id,
                "doc_id": self.document_id,
            }
            for field_name, expected in payload_scope.items():
                if field_name in payload and payload[field_name] != expected:
                    raise ContractRejected("payload contradicts target scope")
            if operation in POINT_UPSERTS and payload.get("id") != target["resource_id"]:
                raise ContractRejected("point ID contradicts target resource")
            key = (self.tenant_id, self.dataset_id, self.document_id, self.generation, intent_id)
            digest = _digest(intent)
            previous = batch_seen.get(key, self.seen_intents.get(key))
            if previous is not None and previous != digest:
                raise ContractRejected("intent ID reused with different payload")
            batch_seen[key] = digest
            if previous is None:
                staged.append((key, digest, copy.deepcopy(intent)))
                outcomes.append("applied")
            else:
                outcomes.append("duplicate_noop")
        for key, digest, intent in staged:
            self.seen_intents[key] = digest
            self.applied.append(intent)
        return outcomes

    def accept_terminal(self, request: dict[str, Any], event: dict[str, Any]) -> dict[str, Any]:
        if request.get("contract") != "query-stream/v1" or event.get("contract") != "query-stream/v1":
            raise ContractRejected("unsupported query contract")
        if request.get("kind") != "query" or event.get("kind") != "terminal":
            raise ContractRejected("terminal event required")
        delegation = _object(request.get("delegation"), "delegation")
        query_id = _nonempty(request.get("query_id"), "query_id")
        _nonempty(delegation.get("capability"), "delegation.capability")
        if type(delegation.get("authorization_epoch")) is not int or type(event.get("authorization_epoch")) is not int:
            raise ContractRejected("authorization epoch must be an integer")
        if type(delegation.get("expires_at")) is not int:
            raise ContractRejected("delegation expiry must be an integer")
        snapshot = _object(request.get("snapshot"), "snapshot")
        if snapshot.get("sha256") != self.snapshot_sha256 or event.get("snapshot_sha256") != self.snapshot_sha256:
            raise ContractRejected("settings/model snapshot changed")
        if delegation.get("user_id") != self.user_id or delegation.get("tenant_id") != self.tenant_id:
            raise ContractRejected("foreign or revoked identity")
        if delegation.get("authorization_epoch") != self.authorization_epoch or delegation.get("expires_at", 0) <= self.now:
            raise ContractRejected("expired or revoked delegation")
        candidate_access = _object(request.get("candidate_access"), "candidate_access")
        allowed = _dataset_ids(delegation.get("allowed_dataset_ids"), "delegated dataset IDs")
        requested = _dataset_ids(candidate_access.get("dataset_ids"), "requested dataset IDs")
        returned = _dataset_ids(event.get("dataset_ids"), "returned dataset IDs")
        if not requested or not requested <= allowed or not requested <= self.allowed_dataset_ids or not returned <= requested:
            raise ContractRejected("cross-dataset result")
        _generation(request.get("generation"), "request.generation")
        _generation(event.get("generation"), "event.generation")
        if request["generation"] != self.generation or event["generation"] != self.generation:
            raise ContractRejected("stale query generation")
        if event["authorization_epoch"] != self.authorization_epoch or event["tenant_id"] != self.tenant_id:
            raise ContractRejected("foreign or revoked terminal result")
        if event.get("query_id") != query_id or self.cancelled:
            raise ContractRejected("wrong or cancelled query")
        # This prototype has no side-effect applier. Reject rather than lose them.
        if event.get("side_effect_intents") != []:
            raise ContractRejected("side-effect intents require an applier")
        # Structural scope check is a guard, not a rewrite of the reference.
        reference = _object(event.get("reference"), "reference")
        chunks = reference.get("chunks", [])
        if not isinstance(chunks, list):
            raise ContractRejected("reference chunks must be an array")
        for item in chunks:
            chunk = _object(item, "reference chunk")
            if chunk.get("kb_id") not in requested or not chunk.get("doc_id"):
                raise ContractRejected("foreign or unidentified cited chunk")
            if not (isinstance(chunk.get("chunk_id"), str) and chunk["chunk_id"] or isinstance(chunk.get("id"), str) and chunk["id"]):
                raise ContractRejected("cited chunk lacks canonical ID")
        if not isinstance(event.get("answer"), str):
            raise ContractRejected("terminal answer/reference missing or mistyped")
        terminal_key = (query_id, self.generation)
        event_digest = _digest({"request": request, "event": event})
        previous = self.terminal_by_query.get(terminal_key)
        if previous is not None:
            if previous[0] != event_digest:
                raise ContractRejected("conflicting terminal replay")
            return copy.deepcopy(previous[1])
        turn = {"answer": copy.deepcopy(event["answer"]), "reference": copy.deepcopy(event["reference"])}
        self.saved_turns.append(turn)
        self.terminal_by_query[terminal_key] = (event_digest, copy.deepcopy(turn))
        return copy.deepcopy(turn)
