"""U0-B (DESIGN §2.2-§2.4): the eight lab-change decisions at fork `de13f98db` and the one `update --all` run.

Three-way merge per moved lab change: base = the fork blob of the entry's `fork_sha256` (its `commit`), ours = the
vendored lab bytes at the U0-T commit `LAB` (read from git, so the recipe reproduces after the run), theirs = the fork
blob at `TARGET`. Every conflict resolves to the fork side (`git merge-file --theirs`); the marked output is kept for
review. The merge result decides: equal to the fork blob → `--retire-lab-change`; otherwise `--re-port`.

  python3 -B u0_recipe.py merge   # read-only: u0b/merged/, u0b/marked/, u0b/residual/, u0b/merge_report.json
  python3 -B u0_recipe.py plan    # read-only: plan_update with the full decision set -> u0b/plan_report.json
  python3 -B u0_recipe.py stage DIR  # the same run on a scratch copy -> u0b/stage_result.json (forktest input)
  python3 -B u0_recipe.py apply   # the one CLI `update --all` run -> u0b/update_result.json (after review; REVIEWED pins the bytes)

`u0b/re_port_records.json` is written by hand from the residual diffs (merged vs the fork blob at TARGET) and
reviewed with them; no earlier record is carried (§2.1 item 1)."""
import ast
import json
import shutil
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
# Scripted adaptations of merged bytes to the fork at TARGET (sol u0b r1 #1): each (old, new) replaces exactly one
# occurrence. RC-267 (fork 6a21c9db9): run_vision_sidecar names its collection from the task's vision_generation
# stamp (task_vision_generation refuses a task without one); the lab-added P2b helper task predates it. The fork's
# own tests in the file stamp 0.
ADAPT = {
    "test/unit_test/rag/svr/test_task_executor.py": [(
        b'return {"id": "task", "doc_id": "doc", "kb_id": "kb", "name": "book.epub", "type": "doc",\n'
        b'            "parser_config": {"vision_adaptive_scope": True}}',
        b'return {"id": "task", "doc_id": "doc", "kb_id": "kb", "name": "book.epub", "type": "doc",\n'
        b'            "parser_config": {"vision_adaptive_scope": True}, "vision_generation": 0}'),
    ],
}
# The reviewed bytes (sol u0b r1 #2): stage and apply land nothing else. sha256 of each re-ported merged file and of
# re_port_records.json, as sent to sol u0b r2 (the round that reads them).
REVIEWED = {
    "api/apps/services/dataset_api_service.py": "841808c0203e54efeb8417c36c1cd981c6281f719aed3cd609a31efbfd51d59e",
    "rag/llm/cv_model.py": "09fab162725ad63a85f917346f788ddbdc921e79cc49c2aaf2154f282aa09c5d",
    "rag/svr/task_executor.py": "6cf6af0b9074d781b281b856ee6a0586c55bd2613bd127e3c55088ba2bde2f88",
    "rag/svr/task_executor_refactor/task_handler.py": "b55e533de05f80c9ba081cc5e613188fd6cc77104d918a6e4cd455d55c1b3196",
    "test/unit_test/rag/svr/test_task_executor.py": "4970a1314963c2fc1dbc42828461063a9179c077dc20f510c99e4cbfe2b2af5b",
    "re_port_records.json": "fb370062b20aa80216ff7fd93f3ee08d6cb8a46a428b84f371f649aebc5693cb",
}
ACCEPT = {  # DESIGN §2.4, keys from U0-T's refusal output (u0t_dryrun_de13.json)
    "attribute test/unit_test/api/db/services/test_rc267_u8_settle_gate.py api/db/services/document_service.py TaskService": 1,
    "call test/unit_test/rag/utils/test_rc267_vision_collection_names.py rag/utils/vision_rag.py vision_index_name "
    "too many positional arguments (3 given)": 1,
}


def git(*args, cwd: "str | Path" = FORK):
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


def check_out(rel):
    """The target under OUT; refused when any component below OUT, or the target, is a symlink (sol u0b r1 #2)."""
    target, here = OUT / rel, OUT
    for part in rel.parts:
        if here.is_symlink():
            raise SystemExit("refused: %s is a symlink" % here)
        here = here / part
    if target.is_symlink():
        raise SystemExit("refused: %s is a symlink" % target)
    return target


def write_out(rel, data):
    """Write under OUT only (check_out)."""
    target = check_out(rel)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return target


def decisions():
    """The decision set from the merge report: retires, re-port bytes, records; the bytes and records must be the
    reviewed ones (REVIEWED), read once here and passed on as bytes."""
    report = json.loads((OUT / "merge_report.json").read_text())
    retire = sorted(p for p, r in report["files"].items() if r["decision"] == "retire")
    re_port = {p: (OUT / "merged" / p).read_bytes() for p, r in report["files"].items() if r["decision"] == "re-port"}
    raw_records = (OUT / "re_port_records.json").read_bytes()
    got = {**{p: vt.sha(b) for p, b in re_port.items()}, "re_port_records.json": vt.sha(raw_records)}
    if got != REVIEWED:
        raise SystemExit("refused: the bytes are not the reviewed ones (REVIEWED):\n" + json.dumps(got, indent=1))
    records = json.loads(raw_records)
    if set(records) != set(re_port):
        raise SystemExit("re_port_records.json must hold exactly the re-ported paths: %r" % sorted(set(records) ^ set(re_port)))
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
        for old, new in ADAPT.get(path, ()):
            if merged.count(old) != 1:
                raise SystemExit("refused: adaptation of %s does not match exactly once" % path)
            merged = merged.replace(old, new)
        ast.parse(merged, filename=path)
        decision = "retire" if merged == theirs else "re-port"
        want_decision, want_conflicts = EXPECTED[path]
        if decision != want_decision or (want_conflicts is not None and conflicts != want_conflicts):
            deviations.append({"path": path, "expected": [want_decision, want_conflicts], "got": [decision, conflicts]})
        for sub, data in (("merged", merged), ("marked", marked if conflicts else None)):
            if data is not None:
                write_out(Path(sub) / path, data)
        residual = None
        if decision == "re-port":
            with tempfile.TemporaryDirectory() as tmp:
                a, b = Path(tmp) / "fork", Path(tmp) / "lab"
                a.write_bytes(theirs)
                b.write_bytes(merged)
                diff = subprocess.run(["git", "diff", "--no-index", "--no-color", "-U5", "--src-prefix=fork@de13f98db/",
                                       "--dst-prefix=u0b/", str(a), str(b)], capture_output=True).stdout
            # git prints the absolute temp paths without their leading slash after each prefix
            residual = write_out(Path("residual") / (path + ".diff"),
                                 diff.replace(str(a).lstrip("/").encode(), path.encode())
                                 .replace(str(b).lstrip("/").encode(), path.encode()))
        files[path] = {"adapted": path in ADAPT,"base_commit": entry["commit"], "base_sha256": vt.sha(base), "lab_sha256": vt.sha(ours),
                       "fork_sha256_at_target": vt.sha(theirs), "conflicts": conflicts, "decision": decision,
                       "merged_sha256": vt.sha(merged), "old_register": entry["lab_change"]["register"],
                       "residual": str(residual.relative_to(HERE)) if residual else None}
    report = {"target": TARGET, "lab": LAB, "files": files, "deviations": deviations}
    write_out(Path("merge_report.json"), (json.dumps(report, indent=1, sort_keys=True) + "\n").encode())
    print(json.dumps({p: [f["decision"], f["conflicts"]] for p, f in files.items()}, indent=1))
    if deviations:
        print("DEVIATIONS from DESIGN §2.2 (record and re-review before apply):", json.dumps(deviations, indent=1))
        sys.exit(1)
    print("merge matches DESIGN §2.2")


def cmd_plan():
    retire, re_port, records = decisions()
    manifest = vt.load_manifest(MANIFEST)
    try:
        _, _, report = vt.plan_update(FORK, TARGET, [], VENDOR, manifest, all_files=True, retire=retire,
                                      retire_unmoved=UNMOVED_RETIRE,
                                      re_port={p: (data, records[p]) for p, data in re_port.items()}, accept=ACCEPT)
    except ValueError as error:
        write_out(Path("plan_report.json"), (json.dumps({"refused": str(error).splitlines()}, indent=1) + "\n").encode())
        print("REFUSED (a stop, never a reason for another accept):\n" + str(error))
        sys.exit(1)
    write_out(Path("plan_report.json"), (json.dumps(report, indent=1, sort_keys=True) + "\n").encode())
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in report.items() if k != "closure"}, indent=1))
    print("closure introduced:", report["closure"]["introduced"])
    print("closure accepted:", report["closure"]["accepted"])
    print("closure resolved:", report["closure"]["resolved"])


def run_update(sidecar, name):
    """The one CLI `update --all` with the full decision set, by `sidecar`'s own vendor_tool.py (it writes its own
    BASE/vendor and the manifest given). The checked bytes are copied to a private temp dir first, so the tool reads
    exactly what decisions() checked. Writes u0b/<name>_argv.json and u0b/<name>_result.json or _refused.txt."""
    retire, re_port, records = decisions()
    with tempfile.TemporaryDirectory() as tmp:
        files = {}
        for i, (p, data) in enumerate(sorted(re_port.items())):
            files[p] = Path(tmp) / ("%d.py" % i)
            files[p].write_bytes(data)
        records_file = Path(tmp) / "records.json"
        records_file.write_text(json.dumps(records))
        argv = [sys.executable, "-B", str(sidecar / "vendor_tool.py"), "update", "--source", FORK, "--commit", TARGET,
                "--all", "--manifest", str(sidecar / "manifest.json"), "--re-port-records", str(records_file)]
        for p in retire:
            argv += ["--retire-lab-change", p]
        for p in UNMOVED_RETIRE:
            argv += ["--retire-unmoved-lab-change", p]
        for p, f in sorted(files.items()):
            argv += ["--re-port", "%s=%s" % (p, f)]
        for key, count in sorted(ACCEPT.items()):
            argv += ["--accept-closure", "%s=%d" % (key, count)]
        for suffix in ("_result.json", "_refused.txt"):  # checked before the tool writes (sol u0b r2 #2)
            check_out(Path(name + suffix))
        write_out(Path(name + "_argv.json"), (json.dumps(argv[1:], indent=1) + "\n").encode())
        run = subprocess.run(argv, capture_output=True, cwd=sidecar)
    if run.returncode:
        write_out(Path(name + "_refused.txt"), run.stderr)
        raise SystemExit("update refused (stop, record, decide by DESIGN review):\n" + run.stderr.decode())
    result = json.loads(run.stdout)
    write_out(Path(name + "_result.json"), (json.dumps(result, indent=1, sort_keys=True) + "\n").encode())
    print(json.dumps({k: (len(v) if isinstance(v, list) else v) for k, v in result.items() if k != "closure"}, indent=1))


def cmd_stage():
    """The same run on a scratch copy of vision_sidecar/ (argv[2], new, under /tmp): for the tests_required run
    (harness/forktest.sh <copy> ...) before apply. Writes nothing in the worktree but u0b/stage_*."""
    stage = Path(sys.argv[2]).resolve()
    checkouts = (EXPECTED_REPO, Path("/home/jo/rf/ragflow_go"), Path(FORK))  # sol u0b r2 #1: never under a checkout
    if stage.exists() or Path("/tmp") not in stage.parents or any(c in stage.parents for c in checkouts):
        raise SystemExit("refused: the stage directory must be new and outside the checkouts: %s" % stage)
    shutil.copytree(REPO / "vision_sidecar", stage, symlinks=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache"))
    run_update(stage, "stage")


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
    run_update(REPO / "vision_sidecar", "update")


if __name__ == "__main__":
    {"merge": cmd_merge, "plan": cmd_plan, "stage": cmd_stage, "apply": cmd_apply}[sys.argv[1]]()
