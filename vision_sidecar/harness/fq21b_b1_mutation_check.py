"""Mutation check of pin B1 (fq21_remedy_b_plan.md §4; production bug register PB-3, remedy B, step C1).

Host tool, stdlib only. Each mutant is applied to a copy of vendor/common/string_utils.py in a temporary directory
(the tree is never written; its digest is checked after); test_prodbug_evidence_text runs against the copy through
FQ21B_STRING_UTILS on python3 -B. A mutant is killed when the pin fails; the baseline (unmutated copy) must pass.

M3 removes the `.strip()` of the return test and M3q the `.strip()` of the question filter. strip_markup returns
stripped text, so both mutants are equivalent and are expected to survive; they are reported as such, not counted as
survivors. M3s restores the plain `str(q).strip()` question filter, under which a markup- or entity-only question
overrides real content; the pin must kill it.

Exit 0: baseline green and every non-equivalent mutant killed; 1: a mutant survived; 2: the baseline failed or a
replacement did not apply. Usage: python3 -B fq21b_b1_mutation_check.py"""
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

HARNESS = os.path.dirname(os.path.abspath(__file__))
SIDECAR = os.path.dirname(HARNESS)
TARGET = os.path.join(SIDECAR, "vendor", "common", "string_utils.py")
PIN = "test_prodbug_evidence_text"
RET = '    return text if text.strip() else ""\n\n\ndef has_evidence_text'

# (id, description, old, new, equivalent)
MUTANTS = [
    ("M1", 'nothing left returns "None"', RET, RET.replace('else ""', 'else "None"'), False),
    ("M2", "strip_markup dropped", "    text = strip_markup(text)\n    return text if", "    return text if", False),
    ("M3", "the .strip() of the return test dropped", RET, RET.replace("text.strip()", "text"), True),
    ("M3q", "the .strip() of the blank-question filter dropped", "if strip_markup(str(q)).strip()]",
     "if strip_markup(str(q))]", True),
    ("M3s", "the question filter without strip_markup (the N7 v3 filter)", "if strip_markup(str(q)).strip()]",
     "if str(q).strip()]", False),
    ("M3b", "blank questions not dropped",
     "    questions = [q for q in (questions or []) if strip_markup(str(q)).strip()]\n"
     "    text = \"\\n\".join(questions)",
     "    text = \"\\n\".join(questions or [])", False),
    ("M-he", "has_evidence_text decided from the content alone",
     "    return bool(chunk_embedding_text(questions, content, artifact_label))",
     "    return bool(str(content or \"\").strip())", False),
]


def sha(path):
    with open(path, "rb") as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def run_pin(path):
    env = dict(os.environ, FQ21B_STRING_UTILS=path, PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, "-B", "-m", "unittest", PIN], cwd=SIDECAR, env=env, capture_output=True,
                          text=True, timeout=300)
    tail = (proc.stderr.strip().splitlines() or [""])[-1]
    return proc.returncode == 0, tail


def main():
    before = sha(TARGET)
    with open(TARGET, encoding="utf-8") as stream:
        source = stream.read()
    tmp = tempfile.mkdtemp(prefix="fq21b-b1-")
    status = 0
    try:
        copy = os.path.join(tmp, "string_utils.py")
        with open(copy, "w", encoding="utf-8") as stream:
            stream.write(source)
        ok, tail = run_pin(copy)
        print(f"baseline: {'pass' if ok else 'FAIL'} ({tail})")
        if not ok:
            return 2
        for mid, what, old, new, equivalent in MUTANTS:
            if source.count(old) != 1:
                print(f"{mid}: replacement does not apply exactly once ({what})")
                status = 2
                continue
            with open(copy, "w", encoding="utf-8") as stream:
                stream.write(source.replace(old, new))
            passed, tail = run_pin(copy)
            if not passed:
                verdict = "killed"
            elif equivalent:
                verdict = "survived (equivalent: strip_markup returns stripped text)"
            else:
                verdict = "SURVIVED"
                status = max(status, 1)
            print(f"{mid}: {verdict} - {what} ({tail})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        if sha(TARGET) != before:
            print("the vendored string_utils.py changed during the check")
            status = 2
    return status


if __name__ == "__main__":
    sys.exit(main())
