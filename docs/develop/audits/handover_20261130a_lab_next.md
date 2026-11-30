# Lab handover 2026-11-30 (a) → next lab session

Supersedes `handover_20261129b_lab_next.md`. Runtime unchanged: api, ingestor and admin run Go `32d0999d` (source
`84008af15`, rollback `backups/ragflow_server.pre-rc282-344-343-20261129T210815Z` = `0d929eb4`); web
`dist-da41bb363`. This session is the only writer of the production bug register.

## Since (2026-11-29 b)

- RC-350 caller enumeration done (docs only, `416b3acf2`): `audits/rc350_visible_answer_20261130/enumeration.md` r2,
  sol r1 INCOMPLETE (E1-E9) verified and folded (`review_r1.md`). Six sites (C1-C6), two related producers (P1, P2).
  Key facts:
  - `ExtractVisibleAnswer` and the "mirrors Python" wrapper are upstream Go; upstream Python keeps the think block
    (`<think>T</think>A`), the fork adds `\n\n`.
  - The fork's non-stream answers carry no reasoning (`LLMBundle.async_chat` strips it), so C5 stripping already
    matches the fork.
  - C6 (Ask) never appends markers to `fullAnswer`: inline thinkers get untagged reasoning glued to the answer.
  - C1 tool path: the tool callback never feeds `thinkState`, so the stream final is decorated from `""` (effect not
    checked).
- Registered: RC-352 (Go OpenAI stream sends inline reasoning as `content`, no marker routing) and RC-353 (Ask/search
  final never gets citations: nil embedder at `server.go:323`). Both lab-only, unverified at runtime.

## Next (lab)

1. RC-350 design from the enumeration's six questions (fork parity is the default; C4 `final_content` think block and
   the C1 tool-path empty final are the open points), then sol review, then implement in a worktree
   `/home/jo/rf/ragflow_go-rc350` (`codegraph init` it). Pin each site's output shape; rebase prompt line.
2. RC-353: first check a lab Ask answer for `[ID:n]` markers; if absent, wire the embedder (small).
3. RC-352: verify on the lab with a reasoning model through `/openai/.../chat/completions` (stub script mode, see
   `reference_lab_stub_answer_turns.md`); may fold into RC-350's design since both touch think routing.
4. Items 2-6 of `handover_20261129b_lab_next.md` "Next" carry over unchanged (lab harness hygiene, RC-347, RC-351,
   vendor update, RC-277 residual).

Waiting on others: unchanged from `handover_20261129b_lab_next.md`.

## Notes

- CodeGraph `callers ExtractVisibleAnswer` misses `AsyncChatSolo` (`chat_pipeline.go:1842`); the literal sweep finds it.
- Carried notes of `handover_20261129b_lab_next.md` still apply.
