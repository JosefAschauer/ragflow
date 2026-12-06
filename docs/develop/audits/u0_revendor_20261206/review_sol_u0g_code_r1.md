# U0-G code r1 review (sol)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.174.0, `exec -s read-only`; findings verified against the
code and the test logs by the invoking reviewer agent. Scope: `git diff 915b30d2b ddfc12973` on `u0/revendor`
(worktree `/home/jo/rf/ragflow_go-u0`). Codex left the tree unchanged (`git status --short`: `.codegraph/`,
`.serena/`, this file).

## Impact checked (codegraph CLI; Codex ran the same queries plus `StreamThinkTagDelta`)

| Symbol | Tool | Callers |
|---|---|---|
| `NextThinkDelta` | `codegraph callers` / `impact` | `StreamThinkTagDelta` (-> Ask `run`), agent `Emit` (`agent.go`), `plainThinkStream.sender` (`chat_pipeline.go`), unit tests in `think_tag_test.go`, `rc352_think_routing_test.go` |
| `EnterReasoning` | `codegraph callers` | `plainThinkStream.sender` (`chat_pipeline.go:5056`), `TestReasoningChannelWrapsThinkTags` |
| `ExitReasoning` | `codegraph callers` | `plainThinkStream.endReasoning` (`chat_pipeline.go:5085`), `TestReasoningChannelWrapsThinkTags` |
| `lastModelFull` | grep (literal) | none left in `internal/`; rebase prompt only at L100 amendment (4407) and L106 (4520), both describing removal |
| `StreamThinkTagDelta` | `codegraph callers` (Codex) | `AskService.run`, four stream tests |

## Answers

- Code matches design items 1-4 (`think_tag.go`): the prefix branch and `lastModelFull` field are gone, the head is
  `state == nil || chunk == ""` -> nil, then `fullText += chunk`, `pending := carry + chunk`, as the fork's
  `_think_delta_events` (`dialog_service.py:5024-5029`). `EnterReasoning`/`ExitReasoning` keep the `fullText` tag
  appends and the in-think clause; the `StreamThinkTagDelta` doc no longer mentions cumulative chunks.
- No behaviour change beyond the prefix check: nil state returned nil before and after; an empty chunk produced
  `newPart == ""` on both old branches and returned before touching `carry`, `closePending` or `fullText`, so carry
  and deferred close are unaffected; a chunk that does not start with `lastModelFull` was already appended whole.
  The only changed input class is a non-empty chunk that starts with the text so far (incl. reasoning tags), which
  is the intended change.
- Pins: unit C1/C2, `TestPlainStreamThinkSequence` C1/C2 (runs on AsyncChat and AsyncChatSolo), finals C1/C2 for
  Ask, AsyncChat and AsyncChatSolo (F2 applied). The obsolete Ask `cumulative chunks` cell is removed and the test
  header rewritten (F1). Logs confirm all new cells PASS on the change and FAIL on M1; P8 PASSes on both.
- L100 amended (`go_lab_rebase_prompt.md:4407`), L106 added (`:4516-4527`), both accurate.
- Stale text: none. Grep of `lastModelFull|last_model_full|cumulative` over `internal/` and the rebase prompt finds
  only the new delta comments, L100/L106, and unrelated hits (`openai_chat_test.go:342` `dedupePrefix` is a
  self-contained SSE helper test, `chat_channel.go`/`channels/` cumulative display text, deepdoc page-cumulative Y).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | `docs/develop/audits/u0_revendor_20261206/u0g_design.md:53,58` | The record says "14 new cells ... All 14 PASS on the change and FAIL on M1", but the list it gives and the logs hold 12 new cells (unit 2, chat sequence 4, finals 6); 14 only with the two P8 instances, which PASS on M1. | Change "14" to "12" in both places (and in any handover/ledger that repeats it). | VERIFIED (`u0g_m1.log`: 12 `--- FAIL` C1/C2 lines, 2 `--- PASS` P8; `u0g_none.log`: 14 `--- PASS`) |
| N1 | Note | `docs/develop/production_bug_register.md:6311-6353` | Design r1 F1 asked to update RC-369's lab status when U0-G lands; the register is untouched in this commit. Not a code defect; the register is written by the lab session on its own schedule. | Update RC-369's lab line at merge/landing. | VERIFIED |

## Failure records

- UNIT: U0-G record. VERDICT: pass with changes. REASON: mutation-cell count overstated (14 vs 12). EVIDENCE:
  `u0g_design.md:53,58`; scratchpad `u0g_m1.log`. SCOPE: `u0g_design.md` text only (and any handover repeating it).
- UNIT: U0-G code, pins, L100, L106. VERDICT: pass. REASON: matches design; no other behaviour change; no stale text.
  EVIDENCE: `think_tag.go:185-197`, `go_lab_rebase_prompt.md:4407,4516-4527`. SCOPE: none.

## Verdict

APPROVE WITH CHANGES (F1 is a one-word record fix; no code change needed).
