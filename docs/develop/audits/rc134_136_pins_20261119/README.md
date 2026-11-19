# RC-134/RC-136 re-check in the lab (2026-11-19)

Handover item 2 of `handover_20261119_lab_next.md`: "RC-134/RC-136 were not taken, because the inv-231
evidence-unit slice was missing; it is now vendored." Branch `lab/rc134-136-pins`, worktree
`/home/jo/rf/ragflow_go-rc134`.

## Finding

- The code fix is already in the lab. RC-144's closure (rebase prompt L71, merge `3de45dbf8`, deployed 2026-11-18)
  moved `api/db/services/vision_pipeline.py` and `api/db/services/citation_attribution.py` to fork `488e7379c`, and
  `20f1a44f6` (the fix) is an ancestor of `488e7379c`. Neither file changes on fork HEAD after `488e7379c`.
- RC-136's pins (`test_one_label_*` in `test_citation_attribution.py`) came with RC-144 at `488e7379c`.
- RC-134's pins did not. `test/unit_test/api/db/services/test_normalize_markdown_structure.py` stayed at the base
  `22bb64331`. The RC-144 closure did not list the base tests whose blob differs at its target commit; this base
  file passes against the new code and simply lacks the 10 new pins. Its blob is the same at `20f1a44f6` and `488e7379c` (`7ff8ba39`).

## Enumeration of the class (`stale_test_enumeration.txt`)

Manifest entries under `test/` at the base, not lab changes, whose fork blob differs at `488e7379c`: 22. For each,
the fork commits between the base and `488e7379c` that touch it, with the vendored commit of every code file
those commits touch:

- 5 have all their code at `488e7379c` already, or byte-identical to it (`symbol_lexicon.py` is recorded at
  `20f1a44f6`, with no change up to `488e7379c`). Judged per hunk. These are vendored now, at `488e7379c`:
  - `test_normalize_markdown_structure.py` (`20f1a44f6`, RC-134);
  - `test_follow_up_policy.py` (`ccd7aeb1a`, `follow_up.py`);
  - `test_section_span_evidence.py` (`348ecb09f`, slice A);
  - `test_dialog_service_chat_tail_round3.py` and `test_dialog_service_nonstream_first_event.py` (`4b969adc8`,
    slice S-C; plus `d68f3aa18`'s RC-166 fixture, which only calls `isolate_turn_database_reads` from
    `test_dialog_service_final_answer.py`, already at `488e7379c`).
- 17 stay at the base:
  - 3 because their code does: `1904b91e6` (inv-224 PATCH retry, 1 test) and `c05eedf06` (RC-146/147 linked files,
    2 tests).
  - 14 touched only by `d68f3aa18` (RC-166 test isolation). Review F1: judged per hunk, most of these hunks are
    self-contained monkeypatch fixtures whose targets are vendored; only `test/unit_test/conftest.py` needs
    `test/unit_test/_db_isolation.py`, which is not vendored. They are left out of this unit as a separate one
    with its own test run (register RC-216), not because their code is missing.
- `scripts/verify_vision_rebase.sh` (also touched by `20f1a44f6`) is not vendored; it is the fork's gate script.

## Change

- `vendor_tool update --path` (5 paths) at `488e7379c`: `update_488e.json`. The closure check introduced nothing
  and resolved nothing; `tests_required` is the 5 files.
- `vision_sidecar/test_vendor.py` `PER_FILE_COMMITS`: 5 entries at `RC144_COMMIT` with their digests.
- Rebase prompt L73; register RC-134..136 lab status; ledger.

## Checks

| Check | Result | File |
| --- | --- | --- |
| Fork tests, the 5 files plus `test_citation_attribution.py`, before | 194 passed, 19 failed (all in the 2 dialog tests) | `forktest_before.txt` |
| The same, after | 224 passed | `forktest_after.txt` |
| `verify` / `provenance` | pass; 1351 files, 40 at `488e7379c`, 2 at `20f1a44f6` | `verify_provenance.txt` |
| Host pytest `test_canonical.py test_vendor.py` | 102 passed, 8 skipped | `host_pytest.txt` |
| pyright, lab config | 0 errors, 0 warnings | `pyright.txt` |
| Lab image `test_vendor`, `test_vendored_inv171` | 56 OK (4 skipped), OK | `sidecar_suite/` |
| Mutation of `PER_FILE_COMMITS` (drop an entry, wrong digest, wrong commit) | 3/3 killed | `mutation.txt` |
| Live, stub only (`e2e_rc134.py`, chat `966f337e`) | RC-134 PASS non-stream and stream | `live/` |

Notes on the runs:

- The worktree has no `.runtime/`: pyright ran with a temporary symlink to the main checkout's `.runtime`, and the
  lab-image modules with the ingestor's mounts given explicitly and the worktree as `/sidecar`. A first lab-image
  run without the nltk mount failed `test_vendored_inv171` on the punkt load; with the full mount set it passes.
- Live: the stub answers `… functions: - **Transformation** …` and `### Clinical Notes - **Spleen Qi deficiency** …
  [ID:0].`. The delivered answer has `functions:\n\n- **Transformation**` and `### Clinical Notes\n\n- **Spleen Qi
  deficiency**`, in both modes. Each turn made 5 stub requests, one of them the grounding call with 7 page images.
- RC-136 is not verified live. It needs a one-label record cited by the answer, which the stub turn does not
  produce. Its pins cover it.
