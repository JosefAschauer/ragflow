# RC-124 review round 2 (final) of 9c37b000e
Reviewer: codex gpt-6.1-sol (profile: default), findings verified by the reviewing agent against the code.
Raw Codex log: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex_r2.out

## Impact checked
- `codegraph callers load_model` (CLI, index present): TextRecognizer.__init__ ocr.py:145, TextDetector.__init__ ocr.py:423,
  Recognizer.__init__ recognizer.py:47 (layout, TSR and other recognizer tasks), the 2 vendored fork tests (:77, :94).
- Readers of run_options (grep, literal sweep over vision_sidecar *.py): ocr.py:372 (rec run), ocr.py:507 (det run),
  recognizer.py:411 (layout/recognizer run). All pass it straight to ort `run`; none inspects or expects a "cpu" entry.
- Remaining `add_run_config_entry` / arena-shrink: only ocr.py:126 (GPU `gpu:N`, opt-in OCR_GPUMEM_ARENA_SHRINKAGE=1).
  No doc outside the register mentions the shrink entry. symbol_classifier.py:79 builds its own session (not RC-124).

## Findings
None new.

UNIT F0 (CPU shrink entry) | VERDICT CLOSED | REASON cpu entry removed, CPU branch returns an empty RunOptions | EVIDENCE ocr.py:129-134 | SCOPE all load_model consumers above
UNIT F1 (fork fake session) | VERDICT CLOSED | REASON FakeSession is keyword-only `sess_options`, matching ocr.py:123,132; body never read the old name | EVIDENCE vendor/test/.../test_ocr_provider_selection.py:57-64 | SCOPE both fork tests
UNIT F2 (register text) | VERDICT CLOSED | REASON three-part fix accurate; prod line refs confirmed read-only: ragflow_p1 ocr.py:123/130 options=, :131 cpu shrink entry, test :57 `options` | EVIDENCE production_bug_register.md:2612-2630 | SCOPE RC-124 block
UNIT pin shape (det/layout subTest) | VERDICT SOUND | REASON Codex executed the shape construction in the lab runtime: det [1,3,32,32]->[1,1,32,32], layout fixed [1,3,1024,1024]->[1,300,6] (ort 1.23.2) | EVIDENCE test_prodbug_ocr_session.py:49-59 | SCOPE these lab models
UNIT manifest/test_vendor | VERDICT CLEAN | REASON new lab_change fork_sha256 f0fa799e... equals the prior manifest sha (diff), test_vendor dict entry added, vendor_tool verify true | SCOPE manifest.json, test_vendor.py

## Remaining risk
- CUDA inference and the GPU `gpu:N` shrink entry with sess_options applied: not executed (no CUDA EP in lab). Pre-existing coverage gap, not a regression; already stated in the register.
- rec and TSR models are not run by the pin; same run_options object path as det/layout, so low risk. Pre-existing gap.
- Production fix and parse-time measurement pending (pre-existing defect, open in register).

## Note (outside scope)
During the review, uncommitted edits appeared in the p5bounds worktree (mtime 13:57:51): internal/ingestion/forkrun/enrich.go,
internal/visioncanonical/enrich.go (+tests), vision_sidecar/canonical_enrich.py (+test) (MAX_OBJECTS bound removal). Codex ran
-s read-only and its log shows no write; these look like a concurrent session's work. Not reviewed.

## Verdict
SHIP
