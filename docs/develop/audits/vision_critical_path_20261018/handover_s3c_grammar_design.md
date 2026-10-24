# Handover S3c: S3b audit done and reviewed; next, the gateway grammar design for the answer path (written 2026-10-24)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and the MEMORY index (especially "Go-lab W2d deployed", "Fable
is expensive", "rc2 build.sh wipes native cache", "First-shot workflow"). Then this file. Then `s3b_audit.md`
(all of it; §3, §4 and §6 are the design's inputs), `review_s3b_audit_r1.md`, and `internal/forkquery/shapes.go`
(`leafSpec`s, `parseFilter`, `stringList`, `readEnvelope`) plus `gateway.go` (`serveQdrant`, `checkScroll`,
`restartChain`/`useOffset`, `serveObject`). `w2c_audit.md` and the W2c design are the precedent for adding shapes.

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1` at `2a1c17095`)

- **Lab runtime unchanged since W2d:** the api runs the W2d binary with one answer worker; every fork chat turn
  that reaches the section step still fails with `gateway_refusal` (S33 FAIL). Nothing deployed or merged in S3b.
- **S3b audit complete and committed:** `s3b_audit.md` r1, codex TIER complex review r1 ACCEPT WITH CHANGES,
  findings 1-5 verified and applied. `s3b/out/` (harness output, about 19 MB) is gitignored and stays local only;
  its store logs are committed byte-identical as `s3b/classify/{tcm,music}_store.jsonl`.
- **No code changed;** `git status vision_sidecar` is clean. The recording harness is a scratch copy bound over
  the image's harness file (`s3b/compose.record.yml`), never the live mount.

## What the audit established (details and evidence in `s3b_audit.md`)

- **A1** (section page-window scroll, `doc_id` `match.value` + `page_num_int` `match.any` [int] + three
  `is_empty` + `kb_id` + `must_not available_int<1`): every recorded turn, TCM and music. Refused `filter`.
- **A1c** (A1 continuation, `offset`): 20 chains in 11 TCM turns; the first `PageChunks` query drains the chain and
  the `limit=total` re-query repeats it from page one. Starts only once A1 is admitted.
- **A2** (continuation pull-in, `doc_id` and `page_num_int` both `match.value`): every TCM turn. Refused `filter`.
- **A5** (object reads): 12 keys missing from lab MinIO and `fork_object_inventory` → `RefusalObject` → 3 of 13
  TCM turns fail even with A1/A2 admitted. 8 keys exist in production (lab copy gap), 4 are missing in production
  too (dangling references; register candidate).
- **A4, A6** data-gated refusals no current data reaches; **A4b** unreachable on Qdrant by code.
- **F5:** music turns answer `empty_response` (selected regions have empty content; throwaway dialog
  `llm_setting` is `{}`), so S33's pass criteria need a properly configured music chat.
- Refusals always end the turn: `GatewayRefused` is a `BaseException`; no answer-path handler swallows it.

## Next steps, in order

1. **Design (one page plus shape table, no code),** answering audit §6 items 1-6:
   - Leaves for A1, A1c, A2: answer-mode only (delegation flag) or shared with query mode. Both modes share
     one grammar (`route.go:615`, `chat_fork.go:180`), so list every reader each new leaf reaches.
   - The scalar `doc_id`/`page_num_int` value clause under `Documents: nil`, and how a document-scoped delegation
     would check it later.
   - The A1c chain: confirm `restartChain` covers the drain-then-repeat sequence (no pending offset cancelled).
   - A5: tell a storage miss (relay the 404 so the fork degrades) apart from a key outside the delegation
     (refusal). Separately: copy the 8 production-present objects into lab MinIO plus inventory (lab data step,
     back up first), and add a register entry for the 4 dangling ones with the production steps.
   - A4/A6: admit (operator rule: fork features are served) or record as an open refusal with a recorded body.
   - Pin table, one pin per cell, bodies from `s3b/classify/{tcm,music}_store.jsonl` copied into
     `internal/forkquery/testdata` with provenance. Cells review r1 required: a response-check cell for each
     by-id family (S25, S26, A4, A6); A1c continuation after the first page and after the restart; a
     one-value `page_num_int` A1 cell; a refused negative for each new leaf (non-int page, extra key, a
     `kb_id` outside the delegation).
   - Impact section: CodeGraph impact for every changed symbol, with Serena for method values.
2. **Review the design** (`codex-code-reviewer`, TIER complex). Verify each finding.
3. **Implement** in a separate worktree `/home/jo/rf/ragflow_go-s3c` (not `isolation: worktree`; run
   `codegraph init` on it), using the `implementer` agent or by hand. Mutation-test every pin. Re-run
   `s3b/classify.sh` against the new package: every A1/A1c/A2 row must admit, and the S33 control must
   classify S21, S21 plus the new shape. Review (cap 2), then merge.
4. **Deploy** with the W2d procedure (`w2d/s33_evidence.md` §Deploy: none RUNNING, backups, `build.sh --go` on
   `GO_LAB_BUILD=build-rc2`, binary by rename, recreate api then admin, smoke, egress probes). Re-run S33 and
   one `stream: true` turn. Fix F5 first or record it, so S33 has meaningful pass criteria. A paid TCM turn needs
   the operator's OK.
5. **Small items with step 3:** the turn log's `retire` on gateway refusal (`chat_fork_stream.go:100` returns
   before :117); log failed or refused turns at Warn.
6. End S3 with `handover_s4_citations.md`.

## Rules that bit in this phase

- Bind-mounting a new file into the read-only `/src` fails. Overlay a copied package directory through
  `BUILDER_EXTRA` instead (`s3b/classify.sh`).
- MySQL `-e` JSON output needs `--batch --raw`. `golab_answer` cannot create temporary tables.
- Single-bucket MinIO: objects are at `/data/ragflow/<kb>/<key>` (production) and `/data/ragflow-go/<kb>/<key>`
  (lab).
- The recording stand-in forwards every read, so readers behind a refusal are recorded. The classifier replays
  requests only; response checks (`checkPoints`) need their own pins.
- Every earlier rule still applies: `rtk proxy` for `docker logs`, bounded waits, `timeout` on production probes,
  `python3 -B`, no ingestion RUNNING before an api, sidecar or binary change, Fable only as an advisor.
