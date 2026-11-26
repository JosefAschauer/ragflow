"""RC-247 U-G: mutants of the fake gateway (vision_sidecar/harness/q1_fake_gateway.py). Each mutant is applied to a
scratch copy of the worktree's vision_sidecar and internal testdata; the host tier (FakeGatewaySplitTests) and the
lab-runtime StagesThreeTests run against it (run_sidecar_g.sh). The worktree itself is never changed.
Usage: python3 -B py_mutants.py <repo> <scratch dir> [mutant ...]"""
import shutil
import subprocess
import sys
from pathlib import Path

REPO, SCRATCH = Path(sys.argv[1]), Path(sys.argv[2])
HERE = Path(__file__).resolve().parent
FAKE = "vision_sidecar/harness/q1_fake_gateway.py"
MUTANTS = {
    "fake_ands_sibling_prefetches": ("return not branches or any(body_ok(point, p) for p in branches)",
                                     "return not branches or all(body_ok(point, p) for p in branches)"),
    "fake_ignores_has_vector": ('return c["has_vector"] in point["vector"]', "return True"),
    "fake_schema_without_global": ('info["config"]["params"]["vectors"]["vision_global"] = {"size": 128, "distance": "Cosine"}',
                                   "pass"),
    "fake_points_without_global": ('point["vector"]["vision_global"] = vec(point["payload"]["id"] + "g", 128)', "pass"),
}
COPIES = ["vision_sidecar", "internal/forkquery/testdata", "internal/forkquery/labdata",
          "internal/ingestion/forkindex/testdata", "internal/pyvalue/testdata", "internal/forkeval/abstain/testdata"]

for name in sys.argv[3:] or MUTANTS:
    old, new = MUTANTS[name]
    tree = SCRATCH / name
    if tree.exists():
        shutil.rmtree(tree)
    for part in COPIES:
        shutil.copytree(REPO / part, tree / part, ignore=shutil.ignore_patterns("__pycache__"))
    fake = tree / FAKE
    source = fake.read_text(encoding="utf-8")
    if source.count(old) != 1:
        raise SystemExit("%s: %d matches" % (name, source.count(old)))
    fake.write_text(source.replace(old, new), encoding="utf-8")
    host = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", "test_canonical_query.FakeGatewaySplitTests"],
                          cwd=tree / "vision_sidecar", capture_output=True, text=True, timeout=600)
    (HERE / (name + ".host.txt")).write_text(host.stderr, encoding="utf-8")
    lab = subprocess.run(["bash", str(HERE.parent / "run_sidecar_g.sh"), str(tree), str(HERE / (name + ".lab")),
                          "test_canonical_query.StagesThreeTests"], capture_output=True, text=True, timeout=1800)
    failed = [line for line in (host.stderr + "\n" + (HERE / (name + ".lab") / "test_canonical_query.StagesThreeTests.txt")
                                .read_text(encoding="utf-8")).splitlines() if line.startswith(("FAIL:", "ERROR:"))]
    print("%s host_rc=%d lab: %s failed: %s" % (name, host.returncode, lab.stdout.strip(), " | ".join(failed)), flush=True)
