# RC-350 design review r2 (final round)

Reviewer: codex gpt-6.2-sol (profile: default, 0.172.0) + own verification of every finding. Raw:
/tmp/claude-1000/-home-jo-rf-ragflow-go/233b32c6-0824-4745-b596-58e8e4563587/scratchpad/codex_rc350_design_r2.out
Tree untouched.

## Impact checked
- **ERROR** checks on finals (grep): chat_session.go:1399, 1426, 1461, 1510, 1614; bot_completion.go:534 (HasPrefix, unaffected).
- accumulateNonStreamAnswer (codegraph): ChatCompletions chat_session.go:1608 only (+2 tests); feeds structureAnswerWithConv
  :1610 (writes stored turn), the HTTP reply and chat_channel.go:389/423 (non-stream channel). bot_completion is stream-only (:449).
- StreamThinkTagDelta (codegraph): ask_service.go:251 only (+4 tests). decorateAnswer: :1420, :1459.

## Resolved: R4, R5, R6, R8, R9, R10. Helper specs (ForkVisibleAnswer, RemoveReasoningContent) match Python;
P-U1b expectations correct; Go stripThinkReplacer = same two literals as re.sub.

## Findings
G1 U4/D3 Medium FAIL: D3 sites incomplete and predicate lossy. Misses chat_session.go:1510 (native stream: reasoning quoting
   **ERROR** -> error-shaped frame, no final:true) and :1461 (legacy audio). ExtractVisibleAnswer("**ERROR**: x </think> y") -> " y":
   real error saved as success (fork guards exactly this, llm_service.py:531-534). Use RemoveReasoningContent (returns **ERROR** whole)
   then Contains, at all five sites. Line refs are :1399/:1426/:1614, not :1398/:1424/:1608.
G2 U2/D2 Medium FAIL: split count rule unstated. Fork splits only on exactly one </think> (dialog_service.py:3595-3599); 0 or >1 ->
   whole raw decorated (citations/self-cite check/doc_aggs over reasoning too). Last-close split diverges on S4. State "exactly one"
   and pin 0 and >1 closers in P-U2a.
G3 U3+U8(C4) Medium FAIL (new regression): fork solo sends no final (dialog_service.py:562-575), so fork OpenAI final_content =
   body deltas `A` (openai_api.py:160,186,211). Go today sends solo final `A`; after U3 `<think>T</think>\n\nA` -> final_content.
   Also C4 "fork form" carries the lab `\n\n` the fork lacks (fork verbatim decorated `<think>T</think>A`). SCOPE: C4/U3 decision + pin.
G4 U8 Medium FAIL: native non-stream / C5 strip with ExtractVisibleAnswer on U6's `<think>R</think>\n\nA` returns `\n\nA` (C5 trims,
   native does not) -> P-U8 native `A` fails; same error-truncation as G1. Placement: must be before structureAnswerWithConv
   (:1610) so reply, stored turn and channel agree (fork stores stripped A, chat_api.py:1919-1922). Unlisted pin:
   chat_session_test.go:369-371,404 "agentic non-stream" asserts stored content == `<think>agent reasoning</think>new answer`.
   (Codex "too late for citations" overstated: non-agentic non-stream answers carry no think after U7.)
G5 U5 Medium FAIL: raw tee concatenation != parser fullText; NextThinkDelta prefix-diffs cumulative chunks (think_tag.go:170-180):
   chunks `<think>T</think>`,`<think>T</think>A` -> tee `TT`, parser `T`. Tee is feasible (defer close(tee), drain upstream on ctx),
   but expose the parser's fullText instead (fork uses last_state.full_text).
G6 P-U5 Low FAIL: fork Ask runs _normalize_markdown_structure (.strip(), vision_pipeline.py:576) after citations, so fork S2 route
   final is `<think>T</think>`; Go (no normalizer, pre-existing) sends `<think>T</think>\n\n`. State as known gap, not "fork form".

## Remaining risks
- Regression (if implemented as r2): G1 (native stream error frame on reasoning mentioning **ERROR**; real errors with </think> saved),
  G3 (OpenAI solo final_content gains think block), G4 (`\n\nA` native non-stream + red pin), G5 (Ask duplication on cumulative
  streams), G2 (S4 citation divergence).
- Pre-existing: Go persists stream accumulation not the final (O2); Ask/chat lack fork markdown normalization; Ask adapter drops
  reasoning channel; tool path unreachable (F5).
Verdict: NEEDS CHANGES (all fixes local to the named units; no new unit needed).
