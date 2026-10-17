"""Mutation check of pin B7 (fq21_remedy_b_plan.md §4; production bug register PB-3, remedy B, step C2-C4).

Host tool, stdlib only. Each mutant is applied to a copy of vendor/rag/utils/qdrant_conn.py in a temporary directory
(the tree is never written; its digest is checked after); test_prodbug_qdrant_fork runs against the copy through
FQ21B_QDRANT_CONN on python3 -B. A mutant is killed when the pin fails; the baseline (unmutated copy) must pass. The
lab-runtime pins of remedy B are mutated by q1e3_prodbug_mutation_check.py lab (M0-M41).

Exit 0: baseline green and every mutant killed; 1: a mutant survived; 2: the baseline failed or a replacement did not
apply. Usage: python3 -B fq21b_host_mutation_check.py"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

HARNESS = os.path.dirname(os.path.abspath(__file__))
SIDECAR = os.path.dirname(HARNESS)
TARGET = os.path.join(SIDECAR, "vendor", "rag", "utils", "qdrant_conn.py")
PIN = "test_prodbug_qdrant_fork"
SEARCH = "            if multivector_expr is not None:\n                query_limit = max("

# (id, description, old, new)
MUTANTS = [
    ("M15", "search() adds the retired clause condition to text similarity legs", SEARCH,
     "            if not self._is_vision_index(index_name) and (dense_expr is not None or sparse_expr is not None):\n"
     "                condition = {**condition, \"exclude_unembedded_text\": True}\n" + SEARCH),
    ("M15b", "the filter builder drops a fork condition (available_int)",
     "            if key == \"available_int\":\n                if value == 0:",
     "            if key == \"available_int_\":\n                if value == 0:"),
]


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def run_pin(path):
    env = dict(os.environ, FQ21B_QDRANT_CONN=path, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, "-B", "-m", "unittest", PIN], cwd=SIDECAR, env=env, capture_output=True,
                          text=True, timeout=300)
    tail = (proc.stderr.strip().splitlines() or [""])[-1]
    return proc.returncode == 0 and "skipped" not in tail, tail


def main():
    before = sha(TARGET)
    with open(TARGET, encoding="utf-8") as stream:
        source = stream.read()
    tmp = tempfile.mkdtemp(prefix="fq21b-host-")
    status = 0
    try:
        copy = os.path.join(tmp, "qdrant_conn.py")
        with open(copy, "w", encoding="utf-8") as stream:
            stream.write(source)
        ok, tail = run_pin(copy)
        print(f"baseline: {'pass' if ok else 'FAIL'} ({tail})")
        if not ok:
            return 2
        for mid, what, old, new in MUTANTS:
            if source.count(old) != 1:
                print(f"{mid}: replacement does not apply exactly once ({what})")
                status = 2
                continue
            with open(copy, "w", encoding="utf-8") as stream:
                stream.write(source.replace(old, new))
            passed, tail = run_pin(copy)
            verdict = "SURVIVED" if passed else "killed"
            if passed:
                status = max(status, 1)
            print(f"{mid}: {verdict} - {what} ({tail})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if sha(TARGET) != before:
            print("the vendored qdrant_conn.py changed during the check")
            status = 2
    return status


if __name__ == "__main__":
    sys.exit(main())
