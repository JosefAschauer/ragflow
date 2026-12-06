# Review: t1_rerun record (commit 0c27fbe6c) — in progress
## F1 (C4 + RC-389 register note) WRONG CLAIM
Pre-R1 crops: seq1 cc44015f = mostly black crop with only the "Figure 2. Beta chart" caption; seq2 6d26b40a = 4-bar alpha chart.
Confirmed from .runtime/chat-stub/transcripts/t1-o1e-{lab,oracle}.bodies.jsonl (seq1 cc44015f352a, seq2 6d26b40ab995, both sides).
Alpha chart was sent ONCE pre-R1, not "again"/"a second time". Beta request pre-R1 sent a black crop, no chart.
## F2 (Verdict line 9) OVERSTATED: "lab equals the fork oracle on every case" — O4 has no oracle side (r1o4/ has only lab files; 12-02 o4 also lab-only); bite cases differ by design. Register correctly says O1-O3.
## F3 (C1) Low: compare top-level ok=false also from objects.ok=false (oracle 4 objects, lab 0 — lab MinIO not read); C1 says collections only. qdrant-log creation time for doc_meta collection not in committed evidence.
## F4 Low: r1o1/analysis.txt is a traceback (no export), not analysis.
## Verified: C2 positions (o1e run_log.json:425-437), C3 markers (t1-o1e bodies), C5 log == 12-02 o4/lab/task_log.txt:2, C6 analysis, C7 c7.out, oracle_run.py:293 basicConfig INFO, canonical.py:666-669 dup2 devnull, parser raster pdf_parser.py:1894 = c7 to_image(72*zoomin, antialias).
## Codex sol (default profile) completed, exit 0, tree untouched. Agrees on F1-F3; adds:
## F5 register :6506 needs O1/O2 qualifier (O3 prompts carry no section phrase, DESC-DEFAULT) — verified r1o3/analysis.txt.
## F6 RC-477 register :8124 "open trigger is the text-layer check" vs :376-377 still listing "a lab parse shows a residual fire" — Low.
## F7 RC-477 register :8121-8125 drops the README C7 caveat that the lab side is inferred from lab=oracle output — Low.
## F8 review_sol_design_r1.md cites landscape.py:166 (INFO at 167), pdf_parser.py:1888 (raster at 1894) — Low, verbatim review file.
## Pre-existing (not in diff): RC-478 :8131-8133 cite :2015-2016/:1881-1882; actual 2014/2028-2029 and 1894-1895.
