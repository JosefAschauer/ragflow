"""U0-B (DESIGN §2.2-§2.4): the eight lab-change decisions at fork `de13f98db` and the one `update --all` run.

Three-way merge per moved lab change: base = the fork blob of the entry's `fork_sha256` (its `commit`), ours = the
vendored lab bytes at the U0-T commit `LAB` (read from git, so the recipe reproduces after the run), theirs = the fork
blob at `TARGET`. Every conflict resolves to the fork side (`git merge-file --theirs`); the marked output is kept for
review. The merge result decides: equal to the fork blob → `--retire-lab-change`; otherwise `--re-port`.

  python3 -B u0_recipe.py merge   # read-only: u0b/merged/, u0b/marked/, u0b/residual/, u0b/merge_report.json
  python3 -B u0_recipe.py plan    # read-only: plan_update with the full decision set -> u0b/plan_report.json
  python3 -B u0_recipe.py apply   # the one CLI `update --all` run -> u0b/update_result.json (after review)

`u0b/re_port_records.json` is written by hand from the residual diffs (merged vs the fork blob at TARGET) and
reviewed with them; no earlier record is carried (§2.1 item 1)."""
import ast
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
EXPECTED_REPO = Path("/home/jo/rf/ragflow_go-u0")
sys.path.insert(0, str(REPO / "vision_sidecar"))
import vendor_tool as vt  # noqa: E402

FORK = "/home/jo/rf/ragflow_p1"
TARGET = "de13f98db067d12eaf29cdf8e9f6323d1c228a39"
BASE_HEAD = "22bb643314478d4399b6a19b410c611ae38dfbf5"  # manifest source_head before U0-B
LAB = "24b8ab5ad"  # U0-T head: the lab bytes merged as "ours"
OUT = HERE / "u0b"
MANIFEST = REPO / "vision_sidecar" / "manifest.json"
VENDOR = REPO / "vision_sidecar" / "vendor"

# DESIGN §2.2: expected decision and conflict count per moved lab change (None: not asserted, "re-count")
EXPECTED = {
    "rag/utils/vision_rag.py": ("retire", None),
    "api/db/services/dialog_service.py": ("retire", None),
    "test/unit_test/api/db/services/test_dialog_service_final_answer.py": ("retire", None),
    "api/apps/services/dataset_api_service.py": ("re-port", 5),
    "rag/svr/task_executor_refactor/task_handler.py": ("re-port", 0),
    "rag/svr/task_executor.py": ("re-port", 0),
    "rag/llm/cv_model.py": ("re-port", None),
    "test/unit_test/rag/svr/test_task_executor.py": ("re-port", None),
}
UNMOVED_RETIRE = ["test/unit_test/rag/svr/test_rc410_chunk_order.py"]  # DESIGN §2.3
ACCEPT = {  # DESIGN §2.4, keys from U0-T's refusal output (u0t_dryrun_de13.json)
    "attribute test/unit_test/api/db/services/test_rc267_u8_settle_gate.py api/db/services/document_service.py TaskService": 1,
    "call test/unit_test/rag/utils/test_rc267_vision_collection_names.py rag/utils/vision_rag.py vision_index_name "
    "too many positional arguments (3 given)": 1,
}


def git(*args, cwd=FORK):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True).stdout


def fork_blob(commit, path):
    return git("show", "%s:%s" % (commit, path))


def lab_manifest():
    return json.loads(git("show", "%s:vision_sidecar/manifest.json" % LAB, cwd=REPO))


def lab_blob(path):
    return git("show", "%s:vision_sidecar/vendor/%s" % (LAB, path), cwd=REPO)


def merge_file(ours, base, theirs, *flags):
    with tempfile.TemporaryDirectory() as tmp:
        names = []
        for label, data in (("ours", ours), ("base", base), ("theirs", theirs)):
            p = Path(tmp) / label
            p.write_bytes(data)
            names.append(str(p))
        run = subprocess.run(["git", "merge-file", "-p", *flags, "-L", "lab", "-L", "base", "-L", "fork", *names],
                             capture_output=True)
    if run.returncode < 0 or run.returncode >= 128:
        raise SystemExit("git merge-file failed: %r" % run.stderr)
    return run.returncode, run.stdout


def moved_set(manifest):
    out = {}
    for path, entry in sorted(manifest["files"].items()):
        lab = entry.get("lab_change")
        if lab and vt.sha(fork_blob(TARGET, path)) != lab["fork_sha256"]:
            out[path] = entry
    return out


def decisions():
    """The decision set from the merge report: retires, re-port files, records."""
    report = json.loads((OUT / "merge_report.json").read_text())
    retire = sorted(p for p, r in report["files"].items() if r["decision"] == "retire")
    re_port = {p: OUT / "merged" / p for p, r in report["files"].items() if r["decision"] == "re-port"}
    records = json.loads((OUT / "re_port_records.json").read_text())
    for p, r in report["files"].items():
        if r["decision"] == "re-port" and vt.sha(re_port[p].read_bytes()) != r["merged_sha256"]:
            raise SystemExit("merged bytes changed since the merge report: " + p)
    return retire, re_port, records


def cmd_merge():
    manifest = lab_manifest()
    if manifest["source_head"] != BASE_HEAD:
        raise SystemExit("refused: the manifest at %s is not at %s" % (LAB, BASE_HEAD))
    moved = moved_set(manifest)
    if set(moved) != set(EXPECTED):
        raise SystemExit("refused: the moved lab-change set is not DESIGN §2.2's eight: %r" % sorted(set(moved) ^ set(EXPECTED)))
    files, deviations = {}, []
    for path, entry in moved.items():
        base = fork_blob(entry["commit"], path)
        if vt.sha(base) != entry["lab_change"]["fork_sha256"]:
            raise SystemExit("refused: base blob of %s at %s is not fork_sha256" % (path, entry["commit"]))
        ours, theirs = lab_blob(path), fork_blob(TARGET, path)
        if vt.sha(ours) != entry["sha256"]:
            raise SystemExit("refused: lab bytes of %s at %s are not the manifest sha256" % (path, LAB))
        conflicts, marked = merge_file(ours, base, theirs)
        _, merged = merge_file(ours, base, theirs, "--theirs")
        if any(line.startswith((b"<<<<<<< ", b">>>>>>> ")) for line in merged.splitlines()):
            raise SystemExit("refused: conflict markers left in " + path)
        ast.parse(merged, filename=path)
        decision = "retire" if merged == theirs else "re-port"
        want_decision, want_conflicts = EXPECTED[path]
        if decision != want_decision or (want_conflicts is not None and conflicts != want_conflicts):
            deviations.append({"path": path, "expected": [want_decision, want_conflicts], "got": [decision, conflicts]})
        for sub, data in (("merged", merged), ("marked", marked if conflicts else None)):
            target = OUT / sub / path
            if data is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        residual = None
        if decision == "re-port":
            with tempfile.TemporaryDirectory() as tmp:
                a, b = Path(tmp) / "fork", Path(tmp) / "lab"
                a.write_bytes(theirs)
                b.write_bytes(merged)
                diff = subprocess.run(["git", "diff", "--no-index", "--no-color", "-U5", "--src-prefix=fork@de13f98db/",
                                       "--dst-prefix=u0b/", str(a), str(b)], capture_output=True).stdout
            residual = OUT / "residual" / (path + ".diff")
            residual.parent.mkdir(parents=True, exist_ok=True)
            # git prints the absolute temp paths without their leading slash after each prefix
            residual.write_bytes(diff.replace(str(a).lstrip("/").encode(), path.encode())
                                 .replace(str(b).lstrip("/").encode(), path.encode()))
        files[path] = {"base_commit": entry["commit"], "base_sha256": vt.sha(base), "lab_sha256": vt.sha(ours),
                       "fork_sha256_at_target": vt.sha(theirs), "conflicts": conflicts, "decision": decision,
                       "merged_sha256": vt.sha(merged), "old_register": entry["lab_change"]["register"],
                       "residual": str(residual.relative_to(HERE)) if residual else None}
    report = {"target": TARGET, "lab": LAB, "files": files, "deviations": deviations}
    (OUT / "merge_report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(json.dumps({p: [f["decision"], f["conflicts"]] for p, f in files.items()}, indent=1))
    if deviations:
        print("DEVIATIONS from DESIGN §2.2 (record and re-review before apply):", json.dumps(deviations, indent=1))
        sys.exit(1)
    print("merge matches DESIGN §2.2")


def cmd_plan():
    retire, re_port, records = decisions()
    if set(records) != set(re_port):
        raise SystemExit("re_port_records.json must hold exactly the re-ported paths: %r" % sorted(set(records) ^ set(re_port)))
    manifest = vt.load_manifest(MANIFEST)
    try:
        _, _, report = vt.plan_update(FORK, TARGET, [], VENDOR, manifest, all_files=True, retire=retire,
                                      retire_unmoved=UNMOVED_RETIRE,
                                      re_port={p: (f.read_bytes(), records[p]) for p, f in re_port.items()},
                                      accept=ACCEPT)
    except ValueError as error:
        (OUT / "plan_report.json").write_text(json.dumps({"refused": str(error).splitlines()}, indent=1) + "\n")
        print("REFUSED (a stop, never a reason for another accept):\n" + str(error))
        sys.exit(1)
    (OUT / "plan_report.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in report.items() if k != "closure"}, indent=1))
    print("closure introduced:", report["closure"]["introduced"])
    print("closure accepted:", report["closure"]["accepted"])
    print("closure resolved:", report["closure"]["resolved"])


def cmd_apply():
    if REPO != EXPECTED_REPO:
        raise SystemExit("refused: REPO is %s, not the u0 worktree" % REPO)
    branch = git("rev-parse", "--abbrev-ref", "HEAD", cwd=REPO).decode().strip()
    if branch != "u0/revendor":
        raise SystemExit("refused: branch is " + branch)
    if git("status", "--porcelain", "--", "vision_sidecar", cwd=REPO).strip():
        raise SystemExit("refused: vision_sidecar/ has uncommitted changes")
    if vt.load_manifest(MANIFEST)["source_head"] != BASE_HEAD:
        raise SystemExit("refused: source_head already moved")
    retire, re_port, records = decisions()
    argv = [sys.executable, "-B", str(REPO / "vision_sidecar" / "vendor_tool.py"), "update", "--source", FORK,
            "--commit", TARGET, "--all", "--manifest", str(MANIFEST), "--re-port-records", str(OUT / "re_port_records.json")]
    for p in retire:
        argv += ["--retire-lab-change", p]
    for p in UNMOVED_RETIRE:
        argv += ["--retire-unmoved-lab-change", p]
    for p, f in sorted(re_port.items()):
        argv += ["--re-port", "%s=%s" % (p, f)]
    for key, count in sorted(ACCEPT.items()):
        argv += ["--accept-closure", "%s=%d" % (key, count)]
    (OUT / "update_argv.json").write_text(json.dumps(argv[1:], indent=1) + "\n")
    run = subprocess.run(argv, capture_output=True, cwd=REPO)
    if run.returncode:
        (OUT / "update_refused.txt").write_bytes(run.stderr)
        raise SystemExit("update refused (stop, record, decide by DESIGN review):\n" + run.stderr.decode())
    result = json.loads(run.stdout)
    (OUT / "update_result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in result.items() if k != "closure"}, indent=1))


if __name__ == "__main__":
    {"merge": cmd_merge, "plan": cmd_plan, "apply": cmd_apply}[sys.argv[1]]()
