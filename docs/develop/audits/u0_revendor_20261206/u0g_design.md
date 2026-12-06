# U0-G design (r1): Go mirror of RC-369 D-A in `NextThinkDelta`

Input: DESIGN §4, `u0g_producers.md` r2 (no Go producer yields cumulative text or a cumulative error tail; E2 is
test-only in production). Fork target: vendored `dialog_service.py` `_think_delta_events` at `de13f98db`
(`vision_sidecar/vendor/api/db/services/dialog_service.py:5024-5030`): "every chunk is a delta", no
`last_model_full`, and an empty chunk is skipped.

## Change (one file of code, `internal/service/think_tag.go`)

1. `NextThinkDelta`: drop the `strings.HasPrefix(chunk, state.lastModelFull)` branch. New head:
   `if chunk == "" { return nil }`, `state.fullText += chunk`, `pending := state.carry + chunk`. The rest of the
   function is unchanged.
2. `ThinkStreamState`: delete the `lastModelFull` field.
3. `EnterReasoning` / `ExitReasoning`: delete the two `s.lastModelFull += …` lines and the comment clause that
   justifies them (producer list, "Parser recap": they exist only for the prefix check). The `fullText` appends and
   the "parser is inside the think block" clause stay.
4. `StreamThinkTagDelta` doc: drop "and cumulative chunks counted once".

No other writer or reader of `lastModelFull` exists (grep over `internal/`). Callers are unchanged (E1-E4).

## Pins (each mutation-checked: the mutant restores the prefix check in `NextThinkDelta`)

| Cell | Path | Input | Want (fork, invariant 294) |
|---|---|---|---|
| C1 unit | `NextThinkDelta`+`FlushRemaining`, `think_tag_test.go` | `The`, `There` | text `TheThere`, `fullText` `TheThere` |
| C2 unit | same | `1`, `1` | text `11` |
| C1/C2 chat | `TestPlainStreamThinkSequence` (AsyncChat and AsyncChatSolo, E4) | answer pieces as above | `["a:TheThere"]`, `["a:11"]` |
| C1/C2 Ask | `TestAskServiceFinalIsForkVisibleForm` (E1) | chunks as above | final `TheThere`, `11` |

- The Ask table's `cumulative chunks` cell (`fork_visible_answer_test.go:519`) pins the removed behaviour; it is
  replaced by the C1/C2 Ask cells (AGENTS.md: drop tests that only protect obsolete behaviour).
- P8 (`reason: The`, `answer: There` → `a:There` after `E`) stays; it now passes without the reasoning-tag
  appends.
- E2 (agent `Emit`) gets no own cell: it calls the same `NextThinkDelta`, and production never reaches it.

## Verification

`bash build.sh --test ./internal/service/...` green; the mutant run shows the C1/C2 cells red on all three
paths. Not part of U0-G: the vendored Python side (U0-B already carries `dialog_service.py`/`cv_model.py`),
the Google reasoning duplicate (register item).

## Review and result (2026-12-06)

- sol r1 (`review_sol_u0g_design_r1.md`): APPROVE WITH CHANGES.
  - F1 applied: the Ask test header no longer describes cumulative chunks. Rebase invariant L100 is amended, and
    L106 records the delta rule (`go_lab_rebase_prompt.md`).
  - F2 applied: C1/C2 also pin the AsyncChat and AsyncChatSolo stream finals (`fork_visible_answer_test.go`), which
    are built from `fullText`.
  - F3 (pre-existing: comments credit Go's deferred close and partial-tag carry to the fork) goes to the register
    queue, not this unit.
- `bash docker/go-lab-test.sh ./internal/service/` (build-u2adm, under the unit lock): `ok ragflow/internal/service`.
- Mutant M1 = `think_tag.go` at `915b30d2b` (the prefix check and the reasoning-tag appends restored), overlaid
  read-only. 12 new cells, each run on M1 and on the change:
  - unit C1, C2;
  - chat sequence C1, C2 on AsyncChat and on AsyncChatSolo;
  - finals C1, C2 for Ask, AsyncChat and AsyncChatSolo.

  All 12 PASS on the change and FAIL on M1. The existing P8 cell (AsyncChat and AsyncChatSolo) PASSes on both, as
  predicted.
- sol code r1 (`review_sol_u0g_code_r1.md`): APPROVE WITH CHANGES; F1 (cell count 14 → 12) applied. N1: RC-369's
  lab status moves in the register edit (lab is the only writer), not on this branch.
