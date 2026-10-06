"""Gate D6 oracle comparison (plan v3.1): production text points vs lab points.

Reads two Qdrant point exports (production read-only export, lab scroll) from
the session scratchpad and prints, without any document text, the in-scope
counts, the matching, per-field equality and a similarity ratio for unequal
content, keyed by (first page, ordinal by top within that page).

    python3 d6_compare.py <prod.json> <lab.json> <first page> <last page> [--exclude-toc]
"""
import difflib
import hashlib
import json
import sys

FIELDS = ("content_with_weight", "content_ltks", "content_sm_ltks", "title_tks", "title_sm_tks",
          "page_num_int", "position_int", "top_int", "available_int", "source_blocks_json")
# img_id is compared as present iff present: the object key is the lab's own.
PRESENCE_FIELDS = ("img_id",)


def in_scope(payload, first, last, exclude_toc):
    pages = payload.get("page_num_int") or []
    if payload.get("doc_type_kwd") or not pages:
        return False
    if exclude_toc and payload.get("toc_kwd"):
        return False
    return first <= min(pages) <= last


def keyed(points, first, last, exclude_toc):
    rows = [p["payload"] for p in points if in_scope(p["payload"], first, last, exclude_toc)]
    by_page = {}
    for row in rows:
        by_page.setdefault(min(row["page_num_int"]), []).append(row)
    out = {}
    for page, group in by_page.items():
        group.sort(key=lambda r: (min(r.get("top_int") or [0]), r["content_with_weight"]))
        for ordinal, row in enumerate(group):
            out[(page, ordinal)] = row
    return out


def normalized(field, value):
    if field in PRESENCE_FIELDS:
        return bool(value)
    if field == "source_blocks_json" and isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def short(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:10]


def main():
    prod_path, lab_path, first, last = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
    exclude_toc = "--exclude-toc" in sys.argv
    prod = keyed(json.load(open(prod_path)), first, last, exclude_toc)
    lab = keyed(json.load(open(lab_path)), first, last, exclude_toc)
    print(f"in scope: production {len(prod)}, lab {len(lab)}")
    matched = sorted(set(prod) & set(lab))
    print(f"matched keys {len(matched)}; production only {sorted(set(prod) - set(lab))}; lab only {sorted(set(lab) - set(prod))}")
    compared = FIELDS + PRESENCE_FIELDS
    equal = {field: 0 for field in compared}
    for key in matched:
        for field in compared:
            if normalized(field, prod[key].get(field)) == normalized(field, lab[key].get(field)):
                equal[field] += 1
    print("fields equal over matched keys:", json.dumps(equal))
    texts_prod = "\n".join(prod[k]["content_with_weight"] for k in sorted(prod))
    texts_lab = "\n".join(lab[k]["content_with_weight"] for k in sorted(lab))
    print(f"whole-scope text similarity {difflib.SequenceMatcher(None, texts_prod, texts_lab, autojunk=False).ratio():.4f}; "
          f"identical {texts_prod == texts_lab}; sha prod {short(texts_prod)} lab {short(texts_lab)}")
    for key in matched:
        diffs = [f for f in compared if normalized(f, prod[key].get(f)) != normalized(f, lab[key].get(f))]
        if diffs:
            ratio = difflib.SequenceMatcher(None, prod[key]["content_with_weight"], lab[key]["content_with_weight"],
                                            autojunk=False).ratio()
            print(f"  {key}: differs in {diffs}; content ratio {ratio:.3f}; "
                  f"pages prod {prod[key]['page_num_int'][:1]}..{prod[key]['page_num_int'][-1:]} "
                  f"lab {lab[key]['page_num_int'][:1]}..{lab[key]['page_num_int'][-1:]}")


if __name__ == "__main__":
    main()
