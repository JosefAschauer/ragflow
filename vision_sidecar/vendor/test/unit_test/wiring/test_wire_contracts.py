"""Frontend ↔ backend wire-contract tests (backend half).

Walks `docs/develop/wiring_contracts.yaml` and, for each declared
contract, asserts the backend handler file reads each declared query
key via the correct accessor — `q.get` / `request.args.get` for scalars
and `q.getlist` / `request.args.getlist` for arrays.

This catches the silent rebase failure mode where the handler renames
a key (e.g. `run_status` -> `run`) or switches from `getlist` to `get`,
breaking array filters without any test going red.

The frontend half lives in `web/src/wiring/wire-contracts.test.ts`,
which loads the same YAML and asserts each contract has a matching
detailed wrapper test file.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Iterator

import pytest
import yaml


REPO_ROOT = Path(__file__).resolve().parents[3]
CONTRACTS_PATH = REPO_ROOT / "docs" / "develop" / "wiring_contracts.yaml"


def _load_contracts() -> list[dict]:
    with CONTRACTS_PATH.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data.get("contracts", []) or []


def _accessor_calls(tree: ast.AST, accessor_pairs: list[str]) -> Iterator[tuple[str, str | None]]:
    """Yield (accessor, literal_key) pairs for every call in the AST that
    matches one of the dotted accessors in `accessor_pairs` (e.g.
    "q.get", "request.args.getlist"). The literal_key is None when the
    first arg is not a literal string (rare, but flagged in the test).
    """
    accessor_set = set(accessor_pairs)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        # Build the dotted name from the right-most attribute back.
        parts: list[str] = [func.attr]
        cur: ast.AST = func.value
        while isinstance(cur, ast.Attribute):
            parts.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name):
            parts.append(cur.id)
        else:
            continue
        dotted = ".".join(reversed(parts))
        if dotted not in accessor_set:
            continue
        if not node.args:
            yield dotted, None
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            yield dotted, first.value
        else:
            yield dotted, None


def _scan_handler(file_path: Path) -> tuple[set[str], set[str]]:
    """Return (scalar_keys, array_keys) read from the handler file."""
    source = file_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    scalar: set[str] = set()
    array: set[str] = set()
    for accessor, key in _accessor_calls(
        tree, ["q.get", "request.args.get", "req.get"]
    ):
        if key is not None:
            scalar.add(key)
    for accessor, key in _accessor_calls(
        tree, ["q.getlist", "request.args.getlist", "req.getlist"]
    ):
        if key is not None:
            array.add(key)
    return scalar, array


CONTRACTS = _load_contracts()


@pytest.fixture(scope="module")
def contracts() -> list[dict]:
    assert CONTRACTS, (
        f"No contracts defined in {CONTRACTS_PATH.relative_to(REPO_ROOT)}. "
        "Either add at least one entry or delete this test."
    )
    return CONTRACTS


def test_contracts_yaml_is_well_formed(contracts):
    seen_ids: set[str] = set()
    for c in contracts:
        cid = c.get("id")
        assert cid, f"contract missing id: {c}"
        assert cid not in seen_ids, f"duplicate contract id: {cid}"
        seen_ids.add(cid)
        assert c.get("method") in {"GET", "POST", "PUT", "DELETE", "PATCH"}, (
            f"contract {cid}: method must be one of GET/POST/PUT/DELETE/PATCH"
        )
        assert c.get("url_template", "").startswith("/"), (
            f"contract {cid}: url_template must be an absolute path"
        )
        backend = c.get("backend") or {}
        assert backend.get("file"), f"contract {cid}: backend.file is required"
        backend_path = REPO_ROOT / backend["file"]
        assert backend_path.exists(), (
            f"contract {cid}: backend.file does not exist: {backend['file']}"
        )


@pytest.mark.parametrize("contract", CONTRACTS, ids=lambda c: c["id"])
def test_backend_handler_reads_declared_keys(contract):
    backend = contract["backend"]
    handler_path = REPO_ROOT / backend["file"]
    scalar_keys, array_keys = _scan_handler(handler_path)

    declared_scalar = set(contract.get("query_keys") or [])
    declared_array = set(contract.get("array_query_keys") or [])

    missing_scalar = declared_scalar - scalar_keys
    assert not missing_scalar, (
        f"contract {contract['id']}: backend handler at {backend['file']} does "
        f"not read declared scalar query key(s) {sorted(missing_scalar)} via "
        f"q.get / request.args.get / req.get. Either the YAML key name is "
        f"wrong or the handler dropped/renamed it."
    )

    missing_array = declared_array - array_keys
    assert not missing_array, (
        f"contract {contract['id']}: backend handler at {backend['file']} does "
        f"not read declared array query key(s) {sorted(missing_array)} via "
        f"q.getlist / request.args.getlist / req.getlist. Array params via "
        f"q.get() drop array shape silently."
    )

    overlap = declared_scalar & declared_array
    assert not overlap, (
        f"contract {contract['id']}: key(s) {sorted(overlap)} appear in both "
        "query_keys and array_query_keys; pick one."
    )


@pytest.mark.parametrize("contract", CONTRACTS, ids=lambda c: c["id"])
def test_frontend_detail_test_exists(contract):
    detail = (contract.get("frontend") or {}).get("detail_test")
    assert detail, (
        f"contract {contract['id']}: frontend.detail_test path is required so "
        "the wrapper-level test for this wire contract is locatable."
    )
    detail_path = REPO_ROOT / detail
    assert detail_path.exists(), (
        f"contract {contract['id']}: frontend detail test {detail} does not "
        "exist. Each contract must have a hand-written wrapper-level Jest "
        "test that locks in URL/method/keys produced by the wrapper."
    )
