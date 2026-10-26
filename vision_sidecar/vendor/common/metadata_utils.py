#
#  Copyright 2025 The InfiniFlow Authors. All Rights Reserved.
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
import ast
import logging
from copy import deepcopy
from typing import Any, Callable, Dict

import json_repair

# Invariant 161: keys that ingestion writes into a document's metadata object as STRUCTURE, not as document
# attributes (author, year, domain …). Read by the features that need them (the PDF bookmark `outline`) but
# never rendered as metadata into answer prompts or citation cards: Yang's 1,259-entry outline made ONE
# evidence block 37,614 tokens, on every chunk of that book (2026-09-26).
STRUCTURAL_METADATA_KEYS = frozenset({"outline"})


def outline_entries(outlines) -> list[dict]:
    """Persisted `outline` entries from `extract_pdf_outlines` tuples: {ord, title, depth, page} (1-based
    physical PDF page). The page makes a bookmark locatable (invariant 162 section routing); `ord` (outline
    position) keeps every entry distinct — the metadata store de-duplicates identical list items, which
    collapsed same-titled siblings on one page ("Preparation"/"Applications" under 5.1, 5.2, 5.3) and shifted
    the order — and lets readers restore the order by sorting on it."""
    entries = []
    for ordinal, item in enumerate(outlines or ()):
        title, depth, *rest = item
        entry = {"ord": ordinal, "title": title, "depth": depth}
        if rest and rest[0] is not None:
            entry["page"] = int(rest[0])
        entries.append(entry)
    return entries


def document_attributes(meta) -> dict:
    """The renderable attributes of a document's metadata — the structural keys removed."""
    if not isinstance(meta, dict):
        return {}
    return {k: v for k, v in meta.items() if k not in STRUCTURAL_METADATA_KEYS}


def convert_conditions(metadata_condition):
    if metadata_condition is None:
        metadata_condition = {}
    op_mapping = {"is": "=", "not is": "≠", ">=": "≥", "<=": "≤", "!=": "≠"}
    return [{"op": op_mapping.get(cond["comparison_operator"], cond["comparison_operator"]), "key": cond["name"], "value": cond["value"]} for cond in metadata_condition.get("conditions", [])]


def meta_filter(metas: dict, filters: list[dict], logic: str = "and"):
    doc_ids = None

    def normalize_string_values(value):
        if isinstance(value, str):
            return value.lower()
        if isinstance(value, list):
            return [item.lower() if isinstance(item, str) else item for item in value]
        return value

    def filter_out(v2docs, operator, value):
        ids = []
        original_value = value
        for input, docids in v2docs.items():
            # Reset to the pristine filter value each iteration -- the comparison branch
            # below reassigns `value` in place (date normalization, literal_eval coercion),
            # and reusing that mutated value on the next dict entry compares it against
            # the wrong (already-coerced) type/content instead of the original filter value.
            value = original_value
            if operator in ["=", "≠", ">", "<", "≥", "≤"]:
                # Check if input is in YYYY-MM-DD date format
                input_str = str(input).strip()
                value_str = str(value).strip()

                # Strict date format detection: YYYY-MM-DD (must be 10 chars with correct format)
                is_input_date = len(input_str) == 10 and input_str[4] == "-" and input_str[7] == "-" and input_str[:4].isdigit() and input_str[5:7].isdigit() and input_str[8:10].isdigit()

                is_value_date = len(value_str) == 10 and value_str[4] == "-" and value_str[7] == "-" and value_str[:4].isdigit() and value_str[5:7].isdigit() and value_str[8:10].isdigit()

                if is_value_date:
                    # Query value is in date format
                    if is_input_date:
                        # Data is also in date format: perform date comparison
                        input = input_str
                        value = value_str
                    else:
                        # Data is not in date format: skip this record (no match)
                        continue
                else:
                    # Query value is not in date format: use original logic
                    try:
                        if isinstance(input, list):
                            input = input[0]
                    except Exception:
                        pass
                    # Commit both literal_eval results together, or neither -- assigning
                    # just one side (e.g. "None" parses but "none" doesn't) would compare
                    # mismatched types after lowercasing and silently break the
                    # case-insensitive match below.
                    try:
                        input, value = ast.literal_eval(input), ast.literal_eval(value)
                    except Exception:
                        pass

                    # Convert strings to lowercase
                    if isinstance(input, str):
                        input = input.lower()
                    if isinstance(value, str):
                        value = value.lower()
            else:
                # Non-comparison operators: maintain original logic
                input = normalize_string_values(input)
                value = normalize_string_values(value)

            matched = False
            try:
                if operator == "contains":
                    matched = str(input).find(value) >= 0 if not isinstance(input, list) else any(str(i).find(value) >= 0 for i in input)
                elif operator == "not contains":
                    matched = str(input).find(value) == -1 if not isinstance(input, list) else all(str(i).find(value) == -1 for i in input)
                elif operator == "in":
                    matched = input in value if not isinstance(input, list) else all(i in value for i in input)
                elif operator == "not in":
                    matched = input not in value if not isinstance(input, list) else all(i not in value for i in input)
                elif operator == "start with":
                    matched = str(input).lower().startswith(str(value).lower()) if not isinstance(input, list) else "".join([str(i).lower() for i in input]).startswith(str(value).lower())
                elif operator == "end with":
                    matched = str(input).lower().endswith(str(value).lower()) if not isinstance(input, list) else "".join([str(i).lower() for i in input]).endswith(str(value).lower())
                elif operator == "empty":
                    matched = not input
                elif operator == "not empty":
                    matched = bool(input)
                elif operator == "=":
                    matched = input == value
                elif operator == "≠":
                    matched = input != value
                elif operator == ">":
                    matched = input > value
                elif operator == "<":
                    matched = input < value
                elif operator == "≥":
                    matched = input >= value
                elif operator == "≤":
                    matched = input <= value
            except Exception:
                pass

            if matched:
                ids.extend(docids)
        return ids

    for f in filters:
        k = f["key"]
        if k not in metas:
            # Key not found in metas: treat as no match
            ids = []
        else:
            v2docs = metas[k]
            ids = filter_out(v2docs, f["op"], f["value"])

        if doc_ids is None:
            doc_ids = set(ids)
        else:
            if logic == "and":
                doc_ids = doc_ids & set(ids)
                if not doc_ids:
                    logging.debug(f"meta_filter filters={filters}, logic={logic}, early return []")
                    return []
            else:
                doc_ids = doc_ids | set(ids)
    return list(doc_ids or [])


async def apply_meta_data_filter(
    meta_data_filter: dict | None,
    metas: dict | None = None,
    question: str = "",
    chat_mdl: Any = None,
    base_doc_ids: list[str] | None = None,
    manual_value_resolver: Callable[[dict], dict] | None = None,
    kb_ids: list[str] | None = None,
    metas_loader: Callable[[], dict] | None = None,
) -> list[str] | None:
    """
    Apply metadata filtering rules and return the filtered doc_ids.

    meta_data_filter supports three modes:
    - auto: generate filter conditions via LLM (gen_meta_filter)
    - semi_auto: generate conditions using selected metadata keys only
    - manual: directly filter based on provided conditions

    When ``kb_ids`` is supplied, metadata filters are pushed down to the doc metadata
    index (ES/Infinity) via ``DocMetadataService.filter_doc_ids_by_metadata`` instead
    of being evaluated in Python over ``metas``. The in-memory ``meta_filter`` path
    remains the fallback so callers without a KB scope, or backends without push-down
    support, behave exactly as before.

    ``metas`` may be supplied eagerly or via ``metas_loader``. The loader is
    only invoked when the metadata dict is actually needed — i.e. for the LLM
    context in ``auto`` / ``semi_auto`` modes, or as the in-memory fallback
    when push-down can't service a request. ``manual`` mode that lands on the
    push-down path therefore skips the expensive
    ``get_flatted_meta_by_kbs`` round-trip entirely.

    Returns:
        list of doc_ids, ["-999"] when manual filters yield no result, or None
        when auto/semi_auto filters return empty. Absent/disabled filtering
        preserves the incoming scope: None means unrestricted, while [] is an
        explicitly empty scope and must not be broadened.
    """
    incoming_scope = list(base_doc_ids) if base_doc_ids is not None else None
    if not meta_data_filter or meta_data_filter.get("method") == "disabled":
        return incoming_scope

    method = meta_data_filter.get("method")
    if method not in ("auto", "semi_auto", "manual"):
        # Fork (F-Q-11): an unknown or missing method used to fall through to an
        # empty scope, i.e. an empty answer with no error.
        raise ValueError(f"Unknown meta_data_filter method {method!r}; expected disabled, auto, semi_auto or manual.")

    from rag.prompts.generator import gen_meta_filter  # move from the top of the file to avoid circular import

    doc_ids = list(base_doc_ids) if base_doc_ids else []
    # Fork (F-Q-11): a filter that never ran (semi_auto without usable keys, manual
    # without conditions) keeps the incoming scope instead of narrowing it to [].
    applied = False

    # Memoised metadata loader. ``_get_metas`` materialises the dict at most
    # once per call; downstream branches that never reach an in-memory eval
    # leave the loader untouched.
    cached_metas: dict | None = metas

    def _get_metas() -> dict:
        nonlocal cached_metas
        if cached_metas is None:
            cached_metas = metas_loader() if metas_loader else {}
        return cached_metas

    def _run_metadata_filter(conditions: list[dict], logic: str) -> list[str]:
        """Run conditions through ES/Infinity push-down when possible, in-memory otherwise."""
        return filter_doc_ids_by_metadata(kb_ids or [], conditions, logic, _get_metas)

    if method == "auto":
        filters: dict = await gen_meta_filter(chat_mdl, _get_metas(), question)
        logging.debug(f"Metadata filter(auto) generated: {filters}")
        applied = True
        doc_ids.extend(_run_metadata_filter(filters["conditions"], filters.get("logic", "and")))
        if not doc_ids:
            return None
    elif method == "semi_auto":
        selected_keys = []
        constraints = {}
        for item in meta_data_filter.get("semi_auto", []):
            if isinstance(item, str):
                selected_keys.append(item)
            elif isinstance(item, dict):
                key = item.get("key")
                op = item.get("op")
                selected_keys.append(key)
                if op:
                    constraints[key] = op

        if selected_keys:
            current_metas = _get_metas()
            filtered_metas = {key: current_metas[key] for key in selected_keys if key in current_metas}
            if filtered_metas:
                filters: dict = await gen_meta_filter(chat_mdl, filtered_metas, question, constraints=constraints)
                logging.debug(f"Metadata filter(semi_auto) generated: {filters}")
                applied = True
                doc_ids.extend(_run_metadata_filter(filters["conditions"], filters.get("logic", "and")))
                if not doc_ids:
                    return None
    elif method == "manual":
        filters = meta_data_filter.get("manual", [])
        if manual_value_resolver:
            filters = [manual_value_resolver(flt) for flt in filters]
        logging.debug(f"Metadata filter(manual): {filters}")
        if filters:
            applied = True
            doc_ids.extend(_run_metadata_filter(filters, meta_data_filter.get("logic", "and")))
            if not doc_ids:
                doc_ids = ["-999"]

    if not applied:
        return incoming_scope

    logging.debug(f"apply_meta_data_filter meta_filter={meta_data_filter}, returning doc_ids={doc_ids}")
    return doc_ids


def _try_meta_pushdown(
    kb_ids: list[str],
    conditions: list[dict],
    logic: str,
) -> list[str] | None:
    """Attempt metadata-index push-down; return ``None`` to fall back in memory.

    Lazy-imports ``DocMetadataService`` so this module stays usable in
    environments where the API/db layer hasn't been wired up (e.g. unit tests
    that exercise ``meta_filter`` directly).
    """
    try:
        from api.db.services.doc_metadata_service import DocMetadataService
    except ImportError as e:
        logging.debug(f"Metadata filter push-down disabled because the service import failed: {e}")
        return None
    return DocMetadataService.filter_doc_ids_by_meta_pushdown(kb_ids, conditions, logic)


def filter_doc_ids_by_metadata(
    kb_ids: list[str],
    conditions: list[dict],
    logic: str,
    metas_loader: Callable[[], dict],
) -> list[str]:
    """Filter document IDs through the metadata index with a lazy exact fallback."""
    doc_ids = _try_meta_pushdown(kb_ids, conditions, logic) if conditions and kb_ids else None
    if doc_ids is not None:
        logging.debug(
            "Metadata filter used push-down: kb_count=%d condition_count=%d matched_doc_count=%d",
            len(kb_ids),
            len(conditions),
            len(doc_ids),
        )
        return doc_ids
    logging.debug(
        "Metadata filter uses in-memory fallback: kb_count=%d condition_count=%d",
        len(kb_ids),
        len(conditions),
    )
    return meta_filter(metas_loader(), conditions, logic)


def dedupe_list(values: list) -> list:
    seen = set()
    deduped = []
    for item in values:
        key = str(item)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def update_metadata_to(metadata, meta):
    """Merge ``meta`` into ``metadata``.

    String / list[str] values keep the previous multi-value merge + dedupe
    behavior (used by LLM-extracted metadata). Scalars (bool / int / float /
    None) and structured values (list[dict], dict, ...) are preserved so that
    document system fields such as ``_isCurrent`` / ``_version`` and PDF
    ``outline`` survive merges that later fully replace ``meta_fields``.
    """
    if not meta:
        return metadata
    if isinstance(meta, str):
        try:
            meta = json_repair.loads(meta)
        except Exception:
            logging.error("Meta data format error.")
            return metadata
    if not isinstance(meta, dict):
        return metadata

    for k, v in meta.items():
        if isinstance(v, list):
            if all(isinstance(vv, str) for vv in v):
                if not v:
                    continue
                v = dedupe_list(v)
            else:
                # Structured list (e.g. outline [{title, depth}, ...]).
                if k not in metadata:
                    logging.debug(
                        "update_metadata_to preserve structured list key=%s src=%s",
                        k,
                        type(v).__name__,
                    )
                    metadata[k] = v
                else:
                    logging.debug(
                        "update_metadata_to skip structured list key=%s src=%s dst=%s",
                        k,
                        type(v).__name__,
                        type(metadata[k]).__name__,
                    )
                continue
        elif isinstance(v, (str, bool, int, float)) or v is None:
            pass
        else:
            # dict / other structured values: keep if absent.
            if k not in metadata:
                logging.debug(
                    "update_metadata_to preserve structured value key=%s src=%s",
                    k,
                    type(v).__name__,
                )
                metadata[k] = v
            else:
                logging.debug(
                    "update_metadata_to skip structured value key=%s src=%s dst=%s",
                    k,
                    type(v).__name__,
                    type(metadata[k]).__name__,
                )
            continue

        if k not in metadata:
            if not isinstance(v, (list, str)):
                logging.debug(
                    "update_metadata_to preserve scalar key=%s src=%s",
                    k,
                    type(v).__name__,
                )
            metadata[k] = v
            continue
        if isinstance(metadata[k], list) and isinstance(v, (list, str)):
            if not all(isinstance(x, str) for x in metadata[k]):
                logging.debug(
                    "update_metadata_to skip merge into structured list key=%s src=%s dst=%s",
                    k,
                    type(v).__name__,
                    type(metadata[k]).__name__,
                )
                continue
            if isinstance(v, list):
                metadata[k].extend(v)
            else:
                metadata[k].append(v)
            metadata[k] = dedupe_list(metadata[k])
        else:
            if not isinstance(v, (list, str)):
                logging.debug(
                    "update_metadata_to replace scalar key=%s src=%s dst=%s",
                    k,
                    type(v).__name__,
                    type(metadata[k]).__name__,
                )
            metadata[k] = v

    return metadata


def metadata_schema(metadata: dict | list | None) -> Dict[str, Any]:
    if not metadata:
        return {}
    properties = {}

    for item in metadata:
        key = item.get("key")
        if not key:
            continue

        prop_schema = {"description": item.get("description", "")}
        if "enum" in item and item["enum"]:
            prop_schema["enum"] = item["enum"]
            prop_schema["type"] = "string"

        properties[key] = prop_schema

    json_schema = {
        "type": "object",
        "properties": properties,
    }

    json_schema["additionalProperties"] = False
    return json_schema


def _is_json_schema(obj: dict) -> bool:
    if not isinstance(obj, dict):
        return False
    if "$schema" in obj:
        return True
    return obj.get("type") == "object" and isinstance(obj.get("properties"), dict)


def _is_metadata_list(obj: list) -> bool:
    if not isinstance(obj, list) or not obj:
        return False
    for item in obj:
        if not isinstance(item, dict):
            return False
        key = item.get("key")
        if not isinstance(key, str) or not key:
            return False
        if "enum" in item and item["enum"] is not None and not isinstance(item["enum"], list):
            return False
        if "description" in item and item["description"] is not None and not isinstance(item["description"], str):
            return False
        if "descriptions" in item and item["descriptions"] is not None and not isinstance(item["descriptions"], str):
            return False
    return True


def turn2jsonschema(obj: dict | list) -> Dict[str, Any]:
    if isinstance(obj, dict) and _is_json_schema(obj):
        return obj
    if isinstance(obj, list) and _is_metadata_list(obj):
        normalized = []
        for item in obj:
            description = item.get("description") or item.get("descriptions") or ""
            normalized_item = {
                "key": item.get("key"),
                "description": description,
            }
            if "enum" in item and item["enum"] is not None:
                normalized_item["enum"] = item["enum"]
            normalized.append(normalized_item)
        return metadata_schema(normalized)
    if obj:
        logging.warning(
            "turn2jsonschema: input %r is not a recognized JSON schema or metadata list; "
            "returning empty schema. Check that every metadata entry has a non-empty `key`.",
            obj,
        )
    return {}


def enforce_metadata_schema(meta, schema: Dict[str, Any]) -> tuple[dict, list[str]]:
    """Hold the model's ANSWER to the schema the operator declared.

    ``metadata_schema`` already encodes that intent — the declared keys, their
    ``enum`` of allowed values, and ``additionalProperties: False`` — and the
    schema is handed to the model. Nothing checked what came back, so a config
    declaring exactly one key with ``enum: ["TCM"]`` accepted mojibake and free
    text under that key and invented hundreds of others.

    Accepts the raw shape the extractor produces: ``gen_metadata`` returns the
    model's JSON as a STRING (and the cache may return str/bytes), so parsing
    happens here. An unparseable answer is reported, never silently swallowed —
    quietly returning nothing would have turned this guard into a total
    metadata outage that looks like success, because the symptom it was written
    to fix disappears along with the feature.

    SCOPE, stated so it is not mistaken for full JSON-Schema validation: this
    enforces the declared KEYS, their ``enum``, and ``additionalProperties``.
    It does not check ``type``, ``required``, ``format``, or nested subschemas —
    so an array-typed property with ``items.enum`` accepts a permitted scalar,
    which the storage layer normalises anyway.

    Returns the permitted subset plus a report of what was refused, so the
    caller can log what a model invented.
    """
    # Decide "did the model answer at all" on the RAW value: bytes that are not
    # valid UTF-8 decode to "" under errors="ignore", which would report a
    # non-empty unreadable answer as "nothing to do".
    answered = bool(meta.strip()) if isinstance(meta, (str, bytes, bytearray)) else meta not in (None, {}, [])
    if isinstance(meta, (bytes, bytearray)):
        meta = meta.decode("utf-8", "ignore")
    if isinstance(meta, str):
        try:
            meta = json_repair.loads(meta)
        except Exception:
            meta = None
    if not isinstance(meta, dict):
        # An empty answer is nothing to do; a non-empty one we cannot read is a
        # failure that must be visible. json_repair returns "" rather than
        # raising on garbage, so the distinction is made here, not by an except.
        return {}, ["<unreadable model answer>"] if answered else []

    properties = (schema or {}).get("properties") or {}
    if not properties:
        return meta, []

    additional = (schema or {}).get("additionalProperties", True)
    # A subschema here is reported once per run by `schema_enforcement_gaps`,
    # not from this per-chunk path.
    allow_undeclared = isinstance(additional, dict) or additional is not False

    kept: dict = {}
    refused: list[str] = []

    for key, value in meta.items():
        prop = properties.get(key)
        if prop is None:
            if allow_undeclared:
                kept[key] = value
            else:
                refused.append(f"{key} (undeclared)")
            continue
        # An array-typed property declares its enum one level down, under
        # `items`. Reading only the top level left that declaration unenforced
        # AND unreported.
        items = prop.get("items")
        allowed = prop.get("enum") or (items.get("enum") if isinstance(items, dict) else None)
        if not allowed:
            kept[key] = value
            continue
        if isinstance(value, list):
            permitted = [item for item in value if item in allowed]
            if permitted:
                kept[key] = permitted
            outside = [item for item in value if item not in allowed]
            if outside:
                # Name the VALUES, not the key: the key usually survives with
                # its permitted subset, and "dropped ['domain']" reads as though
                # the whole field was lost.
                refused.append(f"{key}={outside!r}")
            continue
        if value in allowed:
            kept[key] = value
        else:
            refused.append(f"{key}={value!r}")

    return kept, refused


def metadata_extraction_enabled(parser_config: dict, kb_parser_config: dict) -> bool:
    """Resolve the metadata toggle the OPERATOR set, not a stale copy of it.

    A document's `parser_config` is a snapshot of the dataset's, taken when the
    document was added. Turning the dataset toggle off in the UI does not
    rewrite those snapshots — it only propagates when a re-parse is requested
    with `apply_kb`, and the re-parse dialog offers that checkbox only while the
    dataset toggle is ON. Switching it off therefore removes the sole mechanism
    for clearing a document that still says `true`, and that document keeps
    extracting metadata forever. There is no per-document toggle in the UI, so a
    document-level `true` under a dataset-level `false` is a stale snapshot, not
    an override.

    The resolution mirrors `_effective_vision_parser_config`, which is how this
    repo already resolves dataset-vs-document config: the dataset enables, and an
    explicit document-level `False` is an OPT-OUT that stands. The document PATCH
    API accepts a raw `parser_config`, so a document-level `False` can be a
    deliberate choice and must not be overridden — only a document claiming
    `True` under a dataset saying `False` is treated as the stale snapshot it is.

    A dataset that states nothing leaves the document's own value in charge,
    which is the upstream behaviour for configs predating the setting.
    """
    document_value = (parser_config or {}).get("enable_metadata", False)
    if document_value is False:
        return False
    if isinstance(kb_parser_config, dict) and "enable_metadata" in kb_parser_config:
        return bool(kb_parser_config.get("enable_metadata"))
    return bool(document_value)


def schema_enforcement_gaps(schema: Dict[str, Any]) -> list[str]:
    """Report what this schema declares that enforcement does not cover.

    Called once per run by the executors. Keeping it out of the per-chunk path
    is deliberate: the same note emitted per chunk is the 10k-identical-lines
    problem the refusal summary exists to avoid.
    """
    if isinstance((schema or {}).get("additionalProperties"), dict):
        # JSON Schema allows a subschema here; validating one is not
        # implemented, so say so rather than silently treating it as either
        # "allow anything" or "drop everything".
        return ["additionalProperties subschema is not enforced; undeclared keys are allowed"]
    return []


def enforce_declared_keys(stored: dict, fresh: dict, schema: Dict[str, Any]) -> dict:
    """Merge a freshly-enforced extraction into stored document metadata.

    Under DECLARED keys, a stored value survives only if it still satisfies the
    schema, and the fresh extraction is then merged in (lists union, scalars
    take the fresh value). Both halves matter:

    * dropping stored values that violate the CURRENT schema is what lets a
      re-parse correct a value written before the schema existed, or under an
      older ``enum``;
    * unioning rather than replacing is what keeps sibling tasks of one parse
      from erasing each other — a document is split into many tasks (a page
      range each) and every one of them writes document metadata, so replacing
      outright is last-writer-wins and loses the other page ranges' values.

    Keys the schema does not declare are carried over; the PDF outline and
    operator-set fields live there, and validating the whole merged object
    against an *extraction* schema would delete them. A fresh answer may still
    reach an undeclared key when the schema leaves the object open, in which
    case it merges like any other.
    """
    declared = set((schema or {}).get("properties") or {})
    stored = deepcopy(stored or {})  # never mutate the caller's dict
    kept_declared, _refused = enforce_metadata_schema({k: v for k, v in stored.items() if k in declared}, schema)
    merged = {k: v for k, v in stored.items() if k not in declared}
    merged.update(kept_declared)
    return update_metadata_to(merged, fresh or {})
