# Lab handover 2026-11-30 (e) → next lab session

Supersedes `handover_20261130d_lab_next.md`. Runtime: api, ingestor and admin run Go `27e0bc2b` (source merge
`374c19669`, rollback `backups/ragflow_server.pre-rc356-20261130T203156Z` = `518a61da`); web `dist-da41bb363`; chat
stub unchanged. This session is the only writer of the production bug register.

## Since (2026-11-30 d)

- RC-356 confirmed at runtime and fixed (`audits/rc356_deploy_20261130/README.md`): the retrieval stream final now
  replaces the stored turn, so a reloaded turn keeps its `[ID:n]`; solo stays on the deltas. Design r2 (sol design r1
  folded), code r2 FIX-THEN-SHIP folded, review cap reached; rebase prompt L101. Acceptance `probe.py` FAILS 0 in the
  plain, inline-think and reasoning-channel cells.
- Registered RC-372 (RC-356 residuals, Low) and RC-373 (fork, relayed by prod). RC-357 widened by prod's enumeration
  (nine windows W1-W9 after prod withdrew W10); acknowledged to the prod session.

## Next (lab)

1. RC-350 residual: M6b / M8f need an agentic end-to-end turn (stub `reasoning_channel` gives a reason-channel reply).
2. RC-267 step 4: vendor golden v2 `test/unit_test/rag/utils/rc267_vision_collection_name_golden.json` from fork
   `108911185` (sha256 `afdcd4ef27925a74baf035f08620cece716fcc0bf5ab752c77917e030fa6249a`) and bind rows R4/R5 in the
   Go name code. Register: RC-267, RC-357 (lab side: Go rename path and `internal/service/dataset/*` against prod's
   W1-W9), RC-358.
3. RC-370 needs an operator decision before any code.
4. RC-372 first bullet (an error final after partial deltas stores nothing; fork persists in `finally`), if picked up.
5. RC-353 residuals (RC-368, RC-365, RC-362), RC-371, RC-369 with prod if the operator wants it.
6. Items 2-6 of `handover_20261129b_lab_next.md` "Next" carry over unchanged.

Waiting on others: unchanged from `handover_20261130d_lab_next.md` (operator calls on RC-359, RC-370 and the RC-352 r2
fix `bcef4f2b6`).

## Notes

- RC-356 acceptance recipe: `audits/rc356_stored_citations_20261130/probe.py <out> {plain|think|channel}` (throwaway
  upstream dataset + chat, cleaned up).
- Worktrees `/home/jo/rf/ragflow_go-rc353`, `-rc352` and now `-rc356` are merged and can be removed (operator; the
  auto-mode classifier refused removal before).
- Carried notes of handovers 2026-11-30 c/b/d and 2026-11-29 b still apply.
