# Lab handover 2026-11-30 (d) → next lab session

Supersedes `handover_20261130c_lab_next.md`. Runtime: api, ingestor and admin run Go `518a61da` (source merge
`0b545337d`, rollback `backups/ragflow_server.pre-rc352-20261130T162015Z` = `b2d3bc7c`); web `dist-da41bb363`; chat
stub recreated with the `reasoning_channel` option. This session is the only writer of the production bug register.

## Since (2026-11-30 c)

- RC-352 fixed and deployed (`audits/rc352_deploy_20261130/README.md`). It had two causes: the OpenAI stream ignored
  the think markers, and the plain streams never parsed inline `<think>` tags. Design r2 (sol r1 folded), code sol r1
  + r2 (both FIX-THEN-SHIP, fixed; review cap reached), rebase prompt L100. Acceptance `smoke_rc352.py`: all RC-352
  checks pass in both stub modes; the 2 FAILs are RC-370.
- Registered RC-369 (fork + lab, Low: the prefix dedupe cuts a delta; sent to the prod session as info), RC-370 (lab,
  Low: Go Ask disables thinking and drops the reasoning channel; keep the upstream choice or follow the fork) and
  RC-371 (RC-352 residuals).

## Next (lab)

1. RC-356: reload a lab turn with citations and compare the stored content with the final
   (`audits/rc353_ask_citations_20261130/probe2.py` builds an upstream-kind stub chat turn that cites).
2. RC-350 residual: M6b / M8f need an agentic end-to-end turn; one runtime check of the agentic final's think form
   when a reasoning model is available in the lab. The stub's `reasoning_channel` mode now gives a reason-channel
   reply for free.
3. RC-267 step 4: vendor golden v2 `test/unit_test/rag/utils/rc267_vision_collection_name_golden.json` from fork
   `108911185` (sha256 `afdcd4ef27925a74baf035f08620cece716fcc0bf5ab752c77917e030fa6249a`) and bind rows R4/R5 (empty
   `kb_id` refused with and without a generation) in the Go name code. Register: RC-267, RC-357, RC-358.
4. RC-370 needs an operator decision (upstream summary-quality choice vs fork parity) before any code.
5. RC-353 residuals, if picked up: RC-368 (numeric `pyUnescape` order), RC-365, RC-362 (Medium).
6. RC-371 residuals (Low), and RC-369 on the lab side together with prod if the operator wants it.
7. Items 2-6 of `handover_20261129b_lab_next.md` "Next" carry over unchanged.

Waiting on others: unchanged from `handover_20261129b_lab_next.md`, plus the operator's call on RC-359 and RC-370, and
on the RC-352 r2 fix `bcef4f2b6`: it was deployed without a third review, so the operator can accept it or ask for one
narrow review of `664218522..bcef4f2b6` (README process note).

## Notes

- Smoke recipe for reasoning turns: `audits/rc352_deploy_20261130/smoke_rc352.py` (both stub modes, assertions, not
  notes). Stub run spec `{"mode": "script", "default": "<think>T</think>A", "reasoning_channel": true}` sends T as
  `reasoning_content`.
- Native marker frames now carry the flag only (fork form); a client that rebuilt the tags from the `answer` text
  must read `start_to_think` / `end_to_think` (the web merge and `consumeChannelStream` do).
- Worktrees `/home/jo/rf/ragflow_go-rc353` and `/home/jo/rf/ragflow_go-rc352` are merged and can be removed
  (`git worktree remove --force`; only untracked index dirs inside). The auto-mode classifier refused the removal in
  this session, so it needs the operator.
- Carried notes of `handover_20261130c_lab_next.md`, `handover_20261130b_lab_next.md` and
  `handover_20261129b_lab_next.md` still apply.
