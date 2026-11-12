"""One-shot migration of a format-1 vendor manifest to format 2 (vendor_per_file_commit_design.md §5).

    python3 -B migrate_format2.py --manifest <format-1 manifest> --source <fork repo> \
        [--convert <path>=<commit>]... [--out <file>] [--sidecar <dir with vendor_tool.py>]

Every entry not in the conversion list gets `commit = source_head`; `dirty` is dropped; `bytes`, `sha256` and
`lab_change` stay. Precondition per entry: a plain entry's `sha256`, or a lab change's `fork_sha256`, equals the
digest of the blob at `source_head`. Every converted entry must carry `lab_change`, its `sha256` must be the blob
at the named commit, its `fork_sha256` the blob at `source_head`, and the commit must descend from `source_head`;
it becomes a plain entry `{commit, bytes, sha256}`. Any precondition failing refuses with nothing written. A
manifest that is not format 1 is refused too (a second run would reset every per-file commit to the base)."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent


def parse_conversions(items):
    conversions = {}
    for item in items:
        path, sep, commit = item.partition("=")
        if not sep or not path or not commit:
            raise ValueError("--convert takes <path>=<commit>: " + item)
        if path in conversions:
            raise ValueError("Duplicated conversion path: " + path)
        conversions[path] = commit
    return conversions


def migrate(vendor, source, manifest, conversions):
    if manifest.get("format") != 1:
        raise ValueError("Only a format-1 manifest is migrated; this one is format %r" % manifest.get("format"))
    base = manifest["source_head"]
    if not vendor.COMMIT_RE.fullmatch(base):
        raise ValueError("source_head is not a 40-hex commit: " + base)
    for path in conversions:
        if path not in manifest["files"]:
            raise ValueError("Conversion path is not in the manifest: " + path)
    resolved = {path: vendor.resolve_commit(source, commit) for path, commit in conversions.items()}
    for path, commit in resolved.items():
        if not vendor.is_ancestor(source, base, commit):
            raise ValueError("Conversion commit %s of %s does not descend from the base %s" % (commit, path, base))
    trees = {head: vendor.commit_tree(source, head) for head in {base, *resolved.values()}}

    def blob_digest(head, path):
        tree, modes = trees[head]
        return vendor.sha(vendor.committed_blob(source, head, path, tree, modes))

    files = {}
    for path, entry in manifest["files"].items():
        base_digest = blob_digest(base, path)
        lab = entry.get("lab_change")
        if path in resolved:
            commit = resolved[path]
            if not lab:
                raise ValueError("Conversion of %s needs a lab_change record" % path)
            at_commit = blob_digest(commit, path)
            if entry["sha256"] != at_commit:
                raise ValueError("%s: sha256 %s is not the blob of %s (%s)" % (path, entry["sha256"], commit, at_commit))
            if lab["fork_sha256"] != base_digest:
                raise ValueError("%s: fork_sha256 %s is not the blob of the base %s (%s)" % (path, lab["fork_sha256"], base, base_digest))
            files[path] = {"commit": commit, "bytes": entry["bytes"], "sha256": entry["sha256"]}
            continue
        expected = lab["fork_sha256"] if lab else entry["sha256"]
        if expected != base_digest:
            raise ValueError("%s: %s %s is not the blob of the base %s (%s)" % (
                path, "fork_sha256" if lab else "sha256", expected, base, base_digest))
        files[path] = {k: v for k, v in entry.items() if k != "dirty"} | {"commit": base}
    new = dict(manifest)
    new.update({"format": vendor.FORMAT, "files": files})
    vendor.check_format(new)
    commits = {}
    for entry in files.values():
        commits[entry["commit"]] = commits.get(entry["commit"], 0) + 1
    record = {"entries": len(files), "converted": sorted(resolved),
              "lab_changes": sorted(n for n, e in files.items() if e.get("lab_change")),
              "commits": dict(sorted(commits.items()))}
    return new, record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--convert", action="append", default=[], metavar="PATH=COMMIT")
    parser.add_argument("--out", type=Path, help="default: rewrite --manifest in place")
    parser.add_argument("--sidecar", type=Path, default=HERE.parents[4] / "vision_sidecar")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(args.sidecar))
    import vendor_tool as vendor
    manifest = json.loads(args.manifest.read_text())
    new, record = migrate(vendor, args.source, manifest, parse_conversions(args.convert))
    vendor.replace_file(args.out or args.manifest, vendor.render_manifest(new).encode())
    print(json.dumps(record))


if __name__ == "__main__":
    main()
