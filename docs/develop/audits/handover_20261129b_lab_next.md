# Lab handover 2026-11-29 (b) → next lab session

Supersedes `handover_20261129a_lab_next.md`. Runtime: api, ingestor and admin run Go `32d0999d` (source `84008af15`,
deployed 21:08Z, rollback `backups/ragflow_server.pre-rc282-344-343-20261129T210815Z` = `0d929eb4`); web
`dist-da41bb363`. This session is the only writer of the production bug register.

## Since (2026-11-29 a)

- RC-282 deployed: the legacy stream's closing frame is the final event (`final:true`, the final's answer, `prompt`,
  `created_at`, `chat_id`). Rebase prompt L95.
- RC-283 merged (test-only): the link-race rename pin checks the mapping, the parent folder and the only copied object.
- RC-344 deployed: the geometric word-space guard is the class table's `unspaced` (ID/SA/CJ) plus `pdf.IsCJK`, on both
  glyphs, so Thai, Lao, Khmer and Myanmar no longer gain gap spaces. This deliberately also covers ID pictographs and
  fullwidth forms. L96.
- RC-343 deployed: `SameLineSpaces` (renamed from `RestoredSpaces`) is seeded by `LineToTextBox`, so an in-box
  same-line `pre- and` keeps its hyphen. L97, L92 updated. Design `audits/rc343_inbox_hyphen_20261129/design.md` v3.
  Residuals, unchanged from before: OCR in-box text, and whitespace at a box edge at a TextMerge join.
- Deploy record `audits/rc282_344_343_deploy_20261129/` (smoke 17/17, clean logs).
- New candidates:
  - RC-350: Go `ExtractVisibleAnswer` strips the fork's kept reasoning block. Five callers, so it needs an
    enumeration first.
  - RC-351: Hangul geometric word gaps are dropped (fork + lab).
- Prod asked (RC-267 V1) whether lab clients post `/documents/ingest` with a `run` other than 1 or 2. Answered no;
  rf-chat-go was not checked (no lab copy).

## Next (lab)

1. RC-350: caller enumeration (Ask/OpenAI/solo/pipeline final/legacy fallback), then a design deciding which callers
   keep the fork's `<think>T</think>\n\n` form.
2. Lab harness: RC-214..216, RC-270/271, RC-296/302/327 test hygiene where vendored. Two older audit runners
   (`rc247_lab_port_20261126/run_sidecar_g.sh`, `rc144_lab_port_20261118/run_sidecar_wt.sh`) lack the
   `internal/deepdoc/parser/pdf/layout` mount.
3. RC-347 in the lab (guard `typeof MediaSource`), small; coordinate with prod's slice.
4. RC-351 once a real Korean PDF is at hand (check Korean tracking first).
5. A later whole-tree vendor update: fork files ahead of the manifest, RC-259's remaining sites, RC-346's fork change,
   and prod's RC-344 fork fix when it lands (the vendored `_CJK_PATTERN` is still unchanged).
6. RC-277's residual only if the lab ever runs more than one api process.

Waiting on others:
- RC-346 restart in prod.
- RC-267 step 4: vendor the name golden, then pin the Go name code.
- RC-344's fork fix: prod should make the same choice, the whole unspaced class on either glyph.
- RC-129 measured gap.
- RC-112, RC-124, RC-148, RC-159, RC-160, RC-181, RC-186, RC-187.
- Prod candidates RC-286..RC-328, RC-331..RC-342, RC-348/349.

## Notes

- The Go document list reports `ingestion_status` (`COMPLETED`), not `run`. Poll that in smokes
  (`rc282_344_343_deploy_20261129/smoke.py`).
- A legacy-stream wire check needs a chat without datasets: the fork chats take the fork relay. The smoke creates a
  throwaway chat on `lab-chat-stub@chat-stub@OpenAI-API-Compatible`.
- `ocrMergeChars` runs at unit tier with `MockDocAnalyzer` (`parser_ocr_test.go`).
- Carried notes of `handover_20261129a_lab_next.md` "Notes" still apply.
