# Lab handover 2026-11-28 (d) → next lab session

Supersedes `handover_20261128c_lab_next.md`. Runtime: api, ingestor and admin run Go `0d929eb4` (source `8f4a5ef6d`),
vendored `pdf_parser.py` with RC-285/RC-329; web `dist-9bb7ae214` (rollback `dist-5fac413c6`). Rollback binary
`ragflow-go-lab/backups/ragflow_server.pre-rc329-20261128T210926` (`7ffbd6af`). Data backups before the music reparse:
`ragflow-go-lab/backups/*_20261128_pre_rc329`. This session is the only writer of the production bug register.

## Since (2026-11-28 c)

- Deployed: RC-329 + RC-285 (handover c item 1), one rule for the text layer's encoded word space in both lab
  parsers; record `audits/rc329_rc285_space_20261128/README.md`, rebase prompt L92 (rewritten). The 7 music DeepDOC
  PDFs reparsed: only whitespace changed, 559 fused runs split.
- Registered for prod: RC-331..RC-336, RC-337..RC-341, RC-342 (prod RC-267 candidates). New lab candidates
  RC-343..RC-345 (Go Dehyphenate in-box `pre- and`, SA geometric spacing in both parsers, U+2010-only hyphen).
  Prod confirmed by source read at `355368306` that RC-329 and RC-344 reach the fork (not reproduced; prod left the
  fork fix to the RC-129 measured-gap work). Full sidecar suite after the merge: 42/43 OK, `test_q1e_window` = baseline.
- Worktree `-rc329` removed (branch `lab/rc329-space` kept).

## Next (lab)

1. RC-183: sol r2 of design v2 (`audits/rc183_field_map_20261127/design.md`), then implement.
2. RC-292 player readiness (lab: first-flush loss on remount, scroll-away remount; fork: agent driver, legacy driver,
   `sourceopen`) — one web design; coordinate with prod, which owns the fork side.
3. RC-282 (legacy closing frame `final:false`), RC-283 (link-race pin assertions), RC-277 residual (only with api
   replicas).
4. RC-344 (SA geometric spacing; the invariant-286 class table as the guard) and RC-343 (Go in-box hyphen rejoin needs
   line-break evidence) — small, own unit each.
5. Lab harness: RC-214..216, RC-270/271, RC-296/302/327 test hygiene where vendored; two older audit runners
   (`rc247_lab_port_20261126/run_sidecar_g.sh`, `rc144_lab_port_20261118/run_sidecar_wt.sh`) lack the
   `internal/deepdoc/parser/pdf/layout` mount the new `test_text_layer_space` module needs.
6. Later whole-tree vendor update: the 40+ other fork files ahead of the manifest (prod batches 1-2), RC-259's
   remaining sites (`agent_api`, `canvas`, `chat_model`, `chunk_post_processor`, pin `test_rc259_store_ops_settle.py`).

Waiting on others: RC-267 (prod; do not build on the provisional `ragflow_{tenant}_{kb}_g{N}_vision` name until prod's
golden arrives), RC-129 measured gap (blocked by data; prod may reuse the lab's boundary-space evidence check),
RC-112, RC-124, RC-148, RC-159, RC-160, RC-181, RC-186, RC-187; prod candidates RC-286..RC-328, RC-331..RC-342.

## Notes

- Go manual-tier exact goldens (`testdata/pdfs`, `testdata/snapshots`, `TestDehyphenateRealPDF`'s PDF) are not on
  the host: a Go deepdoc change cannot be checked against them here; the music reparse is the real-document check.
- The watermark hook flags literal ZWJ / variation selectors: write such test vectors as escapes.
- Carried notes of `handover_20261128c_lab_next.md` "Notes" still apply.
