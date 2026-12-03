"""Fitness checks of a P-PARSERS T2 oracle run (design 10.3 F-FIX, 10.6 F-O3a), run on each side before any comparison.

F-FIX: the fixture spans two task windows; each window holds at least 2 chunks; every chunk's content_with_weight
holds exactly one marker; no marker occurs in two chunks. Each side's chunks per window come from its own data: the
fork recording's ranges[*].chunks; for the lab (whose export copies the fork's windows with empty chunk lists) the
lab's own text points, each assigned to the window holding its first page_num_int (from_page < page <= to_page,
pages counted from 1). The assignment is first run over the fork's own text points and must reproduce the fork
recording's lists; if it does not, the rule is wrong and the check stops there.

F-O3a: an export holds ragflow_doc_meta_<tenant> with exactly the document's one point (payload id), and the
comparison does not pass that collection to --ignore-collections.

    python3 -B harness/oracle_fitness.py fix <export dir> [--self-check <fork export dir>] [--marker REGEX]
    python3 -B harness/oracle_fitness.py o3a <export dir> [--ignore-collections a,b]

Exit 0 when fit; 1 with the offending chunk ids or collections on stderr.
"""
import argparse
import json
import re
import sys
from pathlib import Path

# One marker sentence per page of the fixture (make_t2_pdf.py): "MARKER-P<page>-<range>."
DEFAULT_MARKER = r"MARKER-P\d+-[AB]\b"


def first_page(payload):
    pages = payload.get("page_num_int")
    if isinstance(pages, list) and pages:
        return pages[0]
    return pages if isinstance(pages, int) else None


def assign_by_page(text_points, windows):
    """Each window's chunk ids from the text points: a point goes to the window holding its first page_num_int.
    Returns (lists, unassigned): a point with no page or a page in no window is unassigned, never dropped."""
    out, unassigned = [[] for _ in windows], []
    for point_id, row in sorted(text_points.items()):
        page = first_page(row["payload"])
        chunk_id = row["payload"].get("id", point_id)
        for index, window in enumerate(windows):
            if page is not None and window["from_page"] < page <= window["to_page"]:
                out[index].append(chunk_id)
                break
        else:
            unassigned.append(chunk_id)
    return out, unassigned


def recording_chunks(recording):
    """The fork recording's chunk ids per window (ranges[*].chunks holds the canonical chunk dicts)."""
    return [[c["id"] if isinstance(c, dict) else c for c in (r.get("chunks") or [])] for r in recording["ranges"]]


def check_fix(text_points, windows, chunks_per_window, marker=DEFAULT_MARKER):
    """F-FIX on one side: a list of failures, empty when fit."""
    failures = []
    if len(windows) != 2:
        failures.append("windows: %d, want 2" % len(windows))
    contents = {row["payload"].get("id", pid): row["payload"].get("content_with_weight", "") for pid, row in text_points.items()}
    seen = {}
    for index, ids in enumerate(chunks_per_window):
        if len(ids) < 2:
            failures.append("window %d: %d chunks, want at least 2" % (index, len(ids)))
        for chunk_id in ids:
            markers = re.findall(marker, contents.get(chunk_id, ""))
            if len(markers) != 1:
                failures.append("chunk %s: %d markers, want 1" % (chunk_id, len(markers)))
            for found in markers:
                if found in seen and seen[found] != chunk_id:
                    failures.append("marker %s in chunks %s and %s" % (found, seen[found], chunk_id))
                seen.setdefault(found, chunk_id)
    return failures


def load_export(export_dir):
    d = Path(export_dir)
    recording = json.loads((d / "recording.json").read_text())
    text = json.loads((d / "text_points.json").read_text())
    other = json.loads((d / "vision_points.json").read_text())
    return recording, text, other


def fix(export_dir, self_check=None, marker=DEFAULT_MARKER):
    recording, text, _ = load_export(export_dir)
    windows = recording["ranges"]
    if self_check is not None:
        fork_recording, fork_text, _ = load_export(self_check)
        assigned, _ = assign_by_page(fork_text, fork_recording["ranges"])
        expected = recording_chunks(fork_recording)
        if [sorted(ids) for ids in assigned] != [sorted(ids) for ids in expected]:
            return ["the page assignment does not reproduce the fork recording's chunk lists: %r != %r" % (assigned, expected)]
    lists = recording_chunks(recording)
    if not any(lists):
        # The lab export carries the fork's windows with empty chunk lists: assign the lab's own text points.
        lists, unassigned = assign_by_page(text, windows)
        if unassigned:
            return ["chunks in no window (no page_num_int, or a page outside both): %s" % ", ".join(unassigned)]
    return check_fix(text, windows, lists, marker)


def o3a(export_dir, ignore_collections=()):
    recording, _, other = load_export(export_dir)
    scope = recording["scope"]
    name = "ragflow_doc_meta_" + scope["tenant_id"]
    failures = []
    if name in ignore_collections:
        failures.append("%s is passed to --ignore-collections" % name)
    points = other.get("points", {}).get(name)
    if points is None:
        return failures + ["%s is not in the export" % name]
    ids = [row["payload"].get("id") for row in points.values()]
    if ids != [scope["doc_id"]]:
        failures.append("%s holds %r, want exactly the document %s" % (name, ids, scope["doc_id"]))
    return failures


def main(argv=None):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="check", required=True)
    p = sub.add_parser("fix")
    p.add_argument("export")
    p.add_argument("--self-check")
    p.add_argument("--marker", default=DEFAULT_MARKER)
    q = sub.add_parser("o3a")
    q.add_argument("export")
    q.add_argument("--ignore-collections", default="")
    args = parser.parse_args(argv)
    if args.check == "fix":
        failures = fix(args.export, args.self_check, args.marker)
    else:
        failures = o3a(args.export, [c for c in args.ignore_collections.split(",") if c])
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
