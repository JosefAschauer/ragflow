"""Re-vendor enumeration tables (read-only against the fork; git show/log only).

Usage: python3 -B gen_tables.py <fork> <commit> <out_dir>
Inputs: vision_sidecar/manifest.json, vision_sidecar/vendor/ (lab tree), audit.json (vendor_tool.py audit at <commit>).
Outputs in <out_dir>: files.tsv (one row per moving file), commits.tsv (one row per fork commit touching a moving
file), lab_changes.tsv + lab/<name>.{lab,fork}.diff (three-way merge of each lab change onto the fork blob).
All joins are done here, not by judgment.
"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
ID_RE = re.compile(r"\b(RC-\d+|inv(?:ariant)?[- ]?\d+|R-\d+)\b", re.I)


def git(fork, *args, check=True):
    return subprocess.run(["git", "-C", fork, *args], capture_output=True, check=check).stdout


def ids(text):
    out = []
    for m in ID_RE.findall(text):
        m = re.sub(r"(?i)^inv(?:ariant)?[- ]?", "inv-", m)
        if m not in out:
            out.append(m)
    return out


def main(fork, commit, out):
    out = Path(out)
    (out / "lab").mkdir(parents=True, exist_ok=True)
    manifest = json.loads((REPO / "vision_sidecar/manifest.json").read_text())
    files = manifest["files"]
    audit = json.loads((out / "audit.json").read_text())
    head = audit["commit"]
    moving = [(p, "ahead") for p in audit["ahead"]] + [(p, "new") for p in audit["new"]]
    moving += [(p, "lab:" + s) for p, s in audit["lab_changed"].items()]
    commit_rows = {}
    with open(out / "files.tsv", "w") as fh:
        fh.write("path\tstate\tentry_commit\tfork_commits\tids\tdiffstat\n")
        for path, state in sorted(moving):
            base = files[path]["commit"] if path in files else manifest["source_head"]
            log = git(fork, "log", "--format=%h\t%s", f"{base}..{head}", "--", path).decode().splitlines()
            stat = git(fork, "diff", "--shortstat", base, head, "--", path).decode().strip()
            row_ids = []
            for line in log:
                h, subj = line.split("\t", 1)
                row = commit_rows.setdefault(h, {"subject": subj, "files": []})
                row["files"].append(path)
                for i in ids(subj):
                    if i not in row_ids:
                        row_ids.append(i)
            fh.write("\t".join([path, state, base[:9], " ".join(l.split("\t")[0] for l in log),
                                " ".join(row_ids), stat]) + "\n")
    order = git(fork, "log", "--format=%h", f"{manifest['source_head']}..{head}").decode().split()
    with open(out / "commits.tsv", "w") as fh:
        fh.write("commit\tids\tn_files\tsubject\tfiles\n")
        for h in order:
            if h in commit_rows:
                r = commit_rows[h]
                fh.write("\t".join([h, " ".join(ids(r["subject"])), str(len(r["files"])), r["subject"],
                                    " ".join(sorted(r["files"]))]) + "\n")
    with open(out / "lab_changes.tsv", "w") as fh:
        fh.write("path\taudit\tregister\tentry_commit\tfork_head_eq_lab\tmerge_conflicts\tlab_hunk_lines\tfork_hunk_lines\n")
        for path, state in sorted(audit["lab_changed"].items()):
            entry = files[path]
            lab = (REPO / "vision_sidecar/vendor" / path).read_bytes()
            fork_base = git(fork, "show", f"{entry['commit']}:{path}")
            assert hashlib.sha256(fork_base).hexdigest() == entry["lab_change"]["fork_sha256"], path
            fork_head = git(fork, "show", f"{head}:{path}")
            safe = path.replace("/", "__")
            with tempfile.TemporaryDirectory() as tmp:
                t = Path(tmp)
                (t / "base").write_bytes(fork_base)
                (t / "lab").write_bytes(lab)
                (t / "fork").write_bytes(fork_head)
                lab_diff = subprocess.run(["diff", "-u", str(t / "base"), str(t / "lab")], capture_output=True).stdout
                fork_diff = subprocess.run(["diff", "-u", str(t / "base"), str(t / "fork")], capture_output=True).stdout
                (out / "lab" / (safe + ".lab.diff")).write_bytes(lab_diff)
                (out / "lab" / (safe + ".fork.diff")).write_bytes(fork_diff)
                merged = subprocess.run(["git", "merge-file", "-p", str(t / "lab"), str(t / "base"), str(t / "fork")],
                                        capture_output=True)
                conflicts = merged.returncode
                (out / "lab" / (safe + ".merged")).write_bytes(merged.stdout)
            count = lambda d: sum(1 for l in d.decode(errors="replace").splitlines()
                                  if l[:1] in "+-" and not l.startswith(("+++", "---")))
            fh.write("\t".join([path, state, ",".join(entry["lab_change"]["register"]), entry["commit"][:9],
                                str(fork_head == lab), str(conflicts), str(count(lab_diff)), str(count(fork_diff))]) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:4])
