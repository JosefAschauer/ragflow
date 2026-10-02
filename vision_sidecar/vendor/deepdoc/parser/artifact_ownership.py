"""Source-backed introduced artifact spans, without merging artifact identities.

The returned items are display context, not a reconstructed table. In particular,
two tables following the same introduction may be alternatives, not continuations.
No geometric proximity or vocabulary is used to decide their relationship.
"""


_LISTS = {"list", "ordered_list", "unordered_list"}
_TEXT = {"text", "paragraph", "list_item"}


def _ref(value):
    return getattr(value, "cref", None)


def _label(item):
    return str(getattr(item, "label", "") or "")


def introduced_artifact_spans(doc):
    """Map artifact refs to source items with explicit display-context roles.

    Only an explicit colon introduction followed immediately by table/key-value
    artifacts establishes a span. Headings and list members preceding that
    introduction can supply subsection context, but no hierarchy is inferred
    from numbering or unreliable heading levels. Every source box must be on
    the same page. Column changes are allowed because order comes from Docling.
    Unknown containers, pictures, intervening prose and new headings end a span.
    """
    iterator = getattr(doc, "iterate_items", None)
    if not callable(iterator):
        return {}
    try:
        flow = [entry[0] if isinstance(entry, tuple) else entry for entry in iterator()]
    except (TypeError, ValueError):
        return {}
    groups = {getattr(group, "self_ref", None): group for group in getattr(doc, "groups", [])}

    def parent(item):
        ref = _ref(getattr(item, "parent", None))
        seen = set()
        while ref in groups and _label(groups[ref]) in _LISTS:
            if ref in seen:
                return None
            seen.add(ref)
            ref = _ref(getattr(groups[ref], "parent", None))
        return ref

    # Treat explicit key/value areas atomically, not as intervening prose.
    # Their leaves remain the original source items used for display rendering.
    members = {}
    for index, item in enumerate(flow):
        ref = _ref(getattr(item, "parent", None))
        if ref in groups and _label(groups[ref]) == "key_value_area":
            members.setdefault(ref, []).append((index, item))
    valid_groups = {
        ref: entries for ref, entries in members.items()
        if [index for index, _ in entries] == list(range(entries[0][0], entries[-1][0] + 1))
        and {getattr(item, "self_ref", None) for _, item in entries}
        == {_ref(child) for child in getattr(groups[ref], "children", [])}
    }
    tokens = []
    for index, item in enumerate(flow):
        ref = _ref(getattr(item, "parent", None))
        if ref in valid_groups:
            if index == valid_groups[ref][0][0]:
                tokens.append((groups[ref], [leaf for _, leaf in valid_groups[ref]]))
        elif getattr(item, "self_ref", None) not in valid_groups:
            tokens.append((item, [item]))

    result = {}
    context = []
    sequence = []
    introduction = None

    def finish():
        if introduction is None or not sequence:
            return
        items = context + [leaf for _, leaves in sequence for leaf in leaves]
        pages = set()
        for item in items:
            prov = getattr(item, "prov", []) or []
            if len(prov) != 1 or getattr(prov[0], "bbox", None) is None:
                return
            page = getattr(prov[0], "page_no", None)
            if page is None:
                return
            pages.add(page)
        if len(pages) != 1:
            return
        for artifact, selected in sequence:
            ref = getattr(artifact, "self_ref", None)
            if ref:
                result[ref] = {
                    "items": list(items),
                    "context": list(context),
                    "selected": list(selected),
                    "siblings": [
                        {"ref": getattr(other, "self_ref", None), "items": list(leaves)}
                        for other, leaves in sequence if other is not artifact
                    ],
                    "relation": "shared_introduced_context",
                }

    for item, leaves in tokens:
        label = _label(item)
        text = (getattr(item, "text", "") or "").strip()
        if label in {"table", "key_value_area"}:
            if introduction is not None and parent(item) == parent(introduction) and parent(item) is not None:
                sequence.append((item, leaves))
                continue
            finish()
            context, sequence, introduction = [], [], None
            continue
        finish()
        if sequence:
            context = []
        sequence, introduction = [], None
        if label == "section_header":
            if not context or _label(context[-1]) != "section_header" or parent(context[-1]) != parent(item):
                context = []
            context.append(item)
        elif label in _TEXT and text:
            same_parent = context and parent(context[-1]) == parent(item) and parent(item) is not None
            has_heading = any(_label(block) == "section_header" for block in context)
            direct_parent = _ref(getattr(item, "parent", None))
            same_list = (context and direct_parent in groups and _label(groups[direct_parent]) in _LISTS
                         and _ref(getattr(context[-1], "parent", None)) == direct_parent)
            prior_intro = any((getattr(block, "text", "") or "").strip().endswith((":", "：")) for block in context)
            if not same_parent or not (has_heading or same_list) or prior_intro:
                context = []
            context.append(item)
            if text.endswith((":", "：")):
                introduction = item
        else:
            context = []
    finish()
    return result
