# U0-G design r1 review (sol)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.174.0, read-only sandbox; findings verified against the
code by the invoking reviewer agent. Scope: `u0g_design.md` (untracked, r1) at `u0/revendor` HEAD `915b30d2b`.
Codex left the tree unchanged (`git status --short`: only `.codegraph/`, `.serena/`, `u0g_design.md`).

## Impact checked

CodeGraph initialized on the worktree; `codegraph callers/impact/node` per symbol, grep only for literals.

| Symbol | Tool | Callers / readers / writers |
|---|---|---|
| `NextThinkDelta` | codegraph | `StreamThinkTagDelta` (Ask, `ask_service.go:289`), agent `Emit` (`agent.go:236`), `plainThinkStream.sender` reason + answer (`chat_pipeline.go:5059/5067`, AsyncChat and AsyncChatSolo), unit tests |
| `EnterReasoning` | codegraph | `plainThinkStream.sender`; `TestReasoningChannelWrapsThinkTags` |
| `ExitReasoning` | codegraph | `plainThinkStream.endReasoning` (from `sender` and `finish`); same unit test |
| `StreamThinkTagDelta` | codegraph | Ask `run`; four stream tests |
| `FlushRemaining` | codegraph | `StreamThinkTagDelta` EOF, agent `Finalize`, chat `endReasoning`/`finish`, unit tests |
| `ThinkStreamState.lastModelFull` | grep (field literal) | only `think_tag.go:39,94,109,200-205`; the sole reader is the prefix branch in `NextThinkDelta` |
| `ThinkStreamState.fullText` | grep (field literal) | readers outside think_tag.go: `chat_pipeline.go:1317` (chat final via `decorateStreamFinal`), `chat_pipeline.go:1644`, `think_tag_test.go:343`; Ask via the `StreamThinkTagDelta` closure |

## Answers to the questions

1. Head semantics. Fork `_think_delta_events` (`dialog_service.py:5024-5030`): `if not chunk: continue`,
   `full_text += chunk`, `pending = chunk`. Planned Go head: `chunk == ""` returns nil, `fullText += chunk`,
   `pending := carry + chunk`. Empty chunk: old Go also returned nil before any state change (both prefix branches
   leave `newPart == ""`), so no behaviour change, including with carry or a deferred close pending. The only
   behaviour change is the removed prefix inference. `carry` (partial-tag hold), the think-buffer batching and the
   deferred `</think>` are pre-existing Go deviations from the fork and are untouched (see F3).
   Reasoning channel: `sender` skips empty reason/answer; `EnterReasoning` still writes `<think>` to `fullText`,
   `endReasoning` flushes before `ExitReasoning` writes `</think>`, matching the fork driver's separate tag chunks.
2. Removing the `lastModelFull` appends in `EnterReasoning`/`ExitReasoning` is safe: no other reader exists.
3. Pins (traced, not run; minTokens 16 on all three paths, both inputs below threshold, one text event at flush;
   `thinkSequence` joins adjacent answer text and skips finals; `ForkVisibleAnswer` returns untagged raw unchanged):

   | Pin | Want C1 / C2 | Mutant (prefix check restored) |
   |---|---|---|
   | Unit flush text | `TheThere` / `11` | `There` / `1` |
   | Unit `fullText` C1 | `TheThere` | `There` |
   | Chat sequence, both paths | `["a:TheThere"]` / `["a:11"]` | `["a:There"]` / `["a:1"]` |
   | Ask final | `TheThere` / `11` | `There` / `1` |

   All predicted wants are correct and every cell goes red under the mutant. The mutant must restore the field to
   compile. P8 stays `["S","a:The","E","a:There"]` (raw `<think>The</think>There`); if the mutant restores the
   prefix branch without the reasoning-tag appends, P8 also goes red (`a:re`), so P8 doubles as a reasoning-boundary
   pin. Replacing the Ask `cumulative chunks` cell is right: under delta semantics its fixture yields
   `<think>TT</think>\n\nA`, i.e. it only protects removed behaviour.
4. Blast radius: see F1, F2.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | `internal/service/fork_visible_answer_test.go:505-509`; `docs/develop/go_lab_rebase_prompt.md:4406-4407` (L100) | The design updates only the `StreamThinkTagDelta` doc; the Ask test header still says "cumulative chunks keep reasoning and answer apart", and rebase invariant L100 still tells rebase work to put the tags into `lastModelFull`. A future rebase following L100 would reintroduce removed state. | Add both to the change list: rewrite the test header comment with the C1/C2 cells; amend L100 and add a U0-G rebase-prompt entry (invariant: every chunk is a delta, pins C1/C2) in the same commit. Dated audits stay as they are. Update the RC-369 register entry's lab status (`production_bug_register.md:6343-6353`) when U0-G lands. | VERIFIED |
| F2 | Low | `internal/service/chat_pipeline.go:1317` | The chat final (`decorateStreamFinal(thinkState.fullText)`) is a second `fullText` reader the chat pins do not cover: `thinkSequence` skips `Final` results. | Optional: in the C1/C2 chat cells also assert the final answer (`TheThere`/`11`), or state in the design that the Ask cell stands in for the final form. The non-final cells already go red under the mutant. | VERIFIED |
| F3 | Low, pre-existing | `internal/service/think_tag.go:62-65,305-313`; `chat_pipeline.go:5092-5093` | Comments attribute Go's deferred close and flush order to the fork; the fork (`dialog_service.py:5062-5075`) has no deferred close and no partial-tag carry (e.g. `"<think>R</think>"`, `""`, `"A"`: fork emits `R` and the close on chunk 1, Go holds them until `A`). | Not U0-G scope (outside DESIGN §4); record in the bug register as a pre-existing lab deviation, do not fix in this unit. | VERIFIED |

## Failure records

- UNIT: U0-G design r1. VERDICT: pass with changes. REASON: F1 (stale contract text, incl. rebase invariant L100).
  EVIDENCE: `fork_visible_answer_test.go:505-509`, `go_lab_rebase_prompt.md:4406-4407`. SCOPE: design change list
  plus those two texts and the register's RC-369 lab status; no code beyond `think_tag.go` and the named tests.
- UNIT: U0-G pins. VERDICT: pass (optional F2). REASON: chat final not asserted. EVIDENCE: `chat_pipeline.go:1317`,
  `rc352_think_routing_test.go:41-43`. SCOPE: `rc352_think_routing_test.go` only.

## Verdict

APPROVE WITH CHANGES (F1 required; F2 optional; F3 to the register, not this unit).
