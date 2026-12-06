"""P-RC267 U4: rebuild the local, uncommitted trial vendor of the step-4 Python (never staged; PLAN §3 "U0 against R1").

Width: the re-vendor delta (`revendor_enum_20261205/split_all.txt`) minus component P (the first 17 lines of
`split_r1min.txt`, a connected component that shares no file with the rest), at the plan's pin `55f918263`. RC-410's
`chunk_service.py` and `sections.py` land whole with it; RC-442's `lock_lease.py` and `cancel_flag_keeper.py` are in
`split_all`. `exclude.txt`: the two closure false positives (`revendor_enum` §3 R2, sol r2 F6) and `task_executor.py`,
which takes the merge below by hand because the tool's retire of it trips the known `chunk_builder.py` refusal.

Lab changes (8 in the set), three-way merged: base = the lab entry's `fork_sha256` blob (its `commit`),
ours = the lab bytes, theirs = the fork blob at the pin. Every conflict resolves to the fork side:
  - `rag/utils/vision_rag.py` (1 conflict: RC-357 adds `vision_quantization` to the lab's RC-269 set),
    `api/db/services/dialog_service.py`, `test_dialog_service_final_answer.py` (1 docstring conflict):
    the merge equals the fork blob, so the lab change retires.
  - `api/apps/services/dataset_api_service.py` (5 conflicts: the lab's RC-247 drop/stage-reset hunks, which prod's
    RC-267 step 4 replaces by the bump; Go owns that route in the lab, PLAN D1),
    `rag/llm/cv_model.py`, `rag/svr/task_executor.py` (keeps `merge_vision_indexes_parser_config`),
    `rag/svr/task_executor_refactor/task_handler.py`, `test/unit_test/rag/svr/test_task_executor.py`:
    re-recorded lab changes over the pin blob (`record_lab_changes`).

Run from the prc267 worktree root: python3 -B docs/develop/audits/prc267_go_plan_20261205/u4_trial_vendor/recipe.py
Starts from the committed manifest plus the earlier golden-only trial; refuses a tree that already moved.
"""
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO / "vision_sidecar"))
import vendor_tool as vt  # noqa: E402

FORK = "/home/jo/rf/ragflow_p1"
PIN = "55f918263bf1c61ad06358e1b6f3a18b47f24479"
ROOT = REPO / "vision_sidecar" / "vendor"
MANIFEST = REPO / "vision_sidecar" / "manifest.json"
PLAN = "docs/develop/audits/prc267_go_plan_20261205/u4_trial_vendor/recipe.py"
RETIRE_TO_FORK = {"rag/utils/vision_rag.py", "api/db/services/dialog_service.py",
                  "test/unit_test/api/db/services/test_dialog_service_final_answer.py"}
CONFLICT = re.compile(r"<<<<<<< [^\n]*\n.*?\n=======\n(.*?)>>>>>>> [^\n]*\n", re.S)


def blob(commit, path):
    return subprocess.run(["git", "-C", FORK, "show", f"{commit}:{path}"], check=True, capture_output=True).stdout


def merge(base, ours, theirs):
    with tempfile.TemporaryDirectory() as tmp:
        names = []
        for label, data in (("ours", ours), ("base", base), ("theirs", theirs)):
            p = Path(tmp) / label
            p.write_bytes(data)
            names.append(str(p))
        out = subprocess.run(["git", "merge-file", "-p", *names], capture_output=True).stdout.decode()
    return CONFLICT.sub(r"\1", out).encode()


def main():
    paths = [p for p in (HERE / "paths.txt").read_text().split() if p]
    exclude = set((HERE / "exclude.txt").read_text().split())
    take = [p for p in paths if p not in exclude]
    manifest = vt.load_manifest(MANIFEST)
    if manifest["files"]["rag/svr/task_executor.py"]["commit"] == PIN:
        sys.exit("refused: the trial is already applied (task_executor.py is at the pin)")
    labs = {p: dict(manifest["files"][p]) for p in paths if manifest["files"].get(p, {}).get("lab_change")}
    merged = {}
    for p, entry in labs.items():
        base = blob(entry["commit"], p)
        assert hashlib.sha256(base).hexdigest() == entry["lab_change"]["fork_sha256"], p
        merged[p] = merge(base, (ROOT / p).read_bytes(), blob(PIN, p))
        same = merged[p] == blob(PIN, p)
        assert same == (p in RETIRE_TO_FORK), (p, same)
    retire = [p for p in take if p in labs]
    result = vt.update(Path(FORK), PIN, take, ROOT, MANIFEST, retire=retire)
    print("update: updated %d new %d retired %d introduced %s" % (len(result["updated"]), len(result["new"]),
          len(result["retired"]), result["closure"]["introduced"]))
    manifest = vt.load_manifest(MANIFEST)
    te = "rag/svr/task_executor.py"
    fork_te = blob(PIN, te)
    manifest["files"][te] = {"commit": PIN, "sha256": hashlib.sha256(fork_te).hexdigest(), "bytes": len(fork_te)}
    changes = {}
    for p in sorted(labs):
        if p in RETIRE_TO_FORK:
            continue
        vt.replace_file(ROOT / p, merged[p])
        old = labs[p]["lab_change"]
        changes[p] = {"reason": old["reason"] + "; P-RC267 U4 trial: re-merged onto fork " + PIN[:9]
                      + " (conflicts to the fork side)", "register": old["register"], "plan": PLAN}
    new = vt.record_lab_changes(ROOT, manifest, changes)
    vt.replace_file(MANIFEST, vt.render_manifest(new).encode())
    print("lab changes re-recorded:", sorted(changes))
    print("verify:", {k: v for k, v in vt.verify(ROOT, new).items() if k in ("checked", "lab_changes")})


if __name__ == "__main__":
    main()
