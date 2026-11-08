Reviewer: codex gpt-6.1-sol (profile: default) + in-model verification
F1 High: no VRAM/concurrency bound for canonical Docling-on-CUDA on the shared card (RC-39, production_bug_register.md:1469-1487); compose.go-app.yml:118, canonical_bootstrap.py:297-304. VERIFIED absence of bound; magnitude SUSPECTED (unmeasured with 5 concurrent).
F2 Medium: Gate V oracle CPU-only (oracle_common.py:34-39, FORK_ENV) vs exact compare (oracle_compare.py:13-15) -> stale "same numerics as the lab run". VERIFIED.
F3 Low: DEVICE=cuda reaches ocr.py:83-85 -> misc_utils.py:236-242 `python -m pip install torch` subprocess per load_model; venv --without-pip (pyvenv.cfg) -> fails, caught, CPU OCR; recorded in executed inventory. VERIFIED.
Q2 no change needed; Q3 no blocker; Q4 no CPU-only doc statements.
Verdict: SHIP WITH FIXES (F1 before running 5 concurrent GPU parses).
