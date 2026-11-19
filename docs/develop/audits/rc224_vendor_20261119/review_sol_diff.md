# RC-224 vendor port: diff review (2026-11-19)

Reviewer: codex gpt-6.1-sol (profile: default). Findings checked by the invoking reviewer agent against the files.
Scope: `git show HEAD` (3d35fee3d) in `/home/jo/rf/ragflow_go-rc224`. One round.

## Impact checked

The worktree has no CodeGraph index, and the vendor tree is Python, so callers were found by grepping the vendor
tree for the names (including references passed as values). Codex also ran an AST pass.

| Changed symbol (fork 488e7379c..3aad236e8) | Callers in `vision_sidecar/vendor` |
|---|---|
| `_strip_fallback_answer_text` (body) | `api/db/services/dialog_service.py:3862` (`decorate_answer`); new pin file |
| `_dedupe_repetitive_answer` (body) | `dialog_service.py:3896`, `dialog_service.py:4036`; new pin file |
| `_dedupe_repetitive_sentences` (body) | `dialog_service.py:3897`, `dialog_service.py:4037`; `test/unit_test/api/db/services/test_dedupe_repetitive_sentences.py` (10 calls); new pin file |
| `_is_fence_line` (new) | both dedupes, inside `vision_pipeline.py` |
| `_is_heading_block` (new) | `_dedupe_repetitive_answer` |
| `_marker_placeholder`, `_marker_gap_re`, `_marker_gap` (new) | `_strip_fallback_answer_text` (`_marker_gap` through its replacement lambda) |

- No signature or import changed.
- Outside the vendor tree, only string mentions exist: `vision_sidecar/test_w2a_step0.py:120`. No Go caller.
- `dialog_service.py` is not in the fork range's diff, so its 488e7379c blob equals its 3aad236e8 blob. Its call
  sites were not adjusted in the fork, and there is no companion file.

## Answers to the narrow questions

1. **Bytes and digests.** Both files match `git -C ragflow_p1 show 3aad236e8:<path>` byte for byte:
   - `vision_pipeline.py`: sha256 `11025f84…090dd`, 263229 bytes;
   - the pin file: sha256 `35559fc4…294ca`, 7078 bytes.

   The manifest's bytes, sha256 and commit fields, plus `RC224_COMMIT` and both `PER_FILE_COMMITS` entries in
   `test_vendor.py`, agree. Verdict: PASS.
2. **Companion files.** The fork range `488e7379c..3aad236e8` changes these code files:
   - `vision_pipeline.py` and its pin;
   - `rag/llm/chat_model.py` and its test (RC-210/212);
   - `web/src/utils/chat.ts` and its tests (RC-201);
   - `scripts/verify_vision_rebase.sh` (fork gate steps).

   None of them touches the RC-224 call sites. The existing vendored tests that pin these functions
   (`test_dedupe_repetitive_sentences.py`, `test_dialog_service_final_answer.py`,
   `test_normalize_markdown_structure.py`) were in the before and after runs. The after run fails only the same 2
   tests as before. Verdict: PASS.
3. **Record claims.** Three wording defects, listed below.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | README.md:16 | The README says `tests_required` holds 40 files. `tests_required.txt` lists 55 distinct files, and `forktest_after.txt` collected 53 (55 minus the 2 excluded). | Change "40" to 55, and the evidence-table wording to match. | VERIFIED |
| 2 | Low | README.md:32 (pyright row) | The README calls all 6 pyright errors missing third-party imports. `pyright.txt:7` is `reportAttributeAccessIssue` (`HTTPResponse._body`, `tools/golabinfra/probe.py:127`), not an import error. It is in an untouched file. | Reword: 5 missing imports, plus 1 attribute error in an untouched file. | VERIFIED |
| 3 | Low | README.md:12-13 | The README says the range's only other code change is `rag/llm/chat_model.py`. The range also changes `web/src/utils/chat.ts` and its tests (RC-201, invariant 244). They do not depend on this port. | Name RC-201 web as a separate port. | VERIFIED |

UNIT / VERDICT / REASON / EVIDENCE / SCOPE for each finding:

- **F1:**
  - UNIT: record, evidence;
  - VERDICT: FIX;
  - REASON: the count does not match the file;
  - EVIDENCE: `README.md:16` against `tests_required.txt` (55 lines), and `forktest_after.txt` (54 `collected` lines,
    one of them the total);
  - SCOPE: `README.md` only.
- **F2:**
  - UNIT: record, pyright;
  - VERDICT: FIX;
  - REASON: one error is misclassified;
  - EVIDENCE: `pyright.txt:7`;
  - SCOPE: `README.md` only.
- **F3:**
  - UNIT: record, fork-range inventory;
  - VERDICT: FIX;
  - REASON: the inventory leaves out RC-201;
  - EVIDENCE: `git -C /home/jo/rf/ragflow_p1 diff --stat 488e7379c 3aad236e8`;
  - SCOPE: `README.md` only.

## Verified clean

- Vendored bytes equal the fork blobs, and the manifest and `test_vendor.py` are consistent.
- The new helpers are self-contained in `vision_pipeline.py`. `_HEADING_RE` and `_is_dedupable_sentence` already
  exist in the same file.
- The before/after forktest delta is +34 passed, which equals the 34 pins collected. The same 2 pre-existing
  failures appear in `test_text_sparse_inv172.py`.
- `provenance.txt` shows 2 files at 3aad236e8 and 1362 checked.

## Tests touched

- New: `vision_sidecar/vendor/test/unit_test/api/db/services/test_strip_fallback_answer_rc224.py` (34 cases).
- `vision_sidecar/test_vendor.py` constants.
- Neither reviewer re-ran the tests. Codex was denied Docker, so the results rest on the committed logs.

## Verdict

SHIP WITH FIXES. The three fixes are record wording only. There is no code or vendor defect. Still open per the
record: merge into the main checkout, recreate api/ingestor/admin, verify in the containers, smoke, and rerun pyright
in the main checkout.
