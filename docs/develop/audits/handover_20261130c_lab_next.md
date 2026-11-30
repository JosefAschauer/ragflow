# Lab handover 2026-11-30 (c) → next lab session

Supersedes `handover_20261130b_lab_next.md`. Runtime: api, ingestor and admin run Go `b2d3bc7c` (source merge
`faec18cc0`, rollback `backups/ragflow_server.pre-rc353-20261130T142006Z` = `c9522190`); web `dist-da41bb363`. This
session is the only writer of the production bug register.

## Since (2026-11-30 b)

- RC-353 confirmed at runtime, then designed (r3 after two sol rounds; `audits/rc353_ask_citations_20261130/design.md`),
  implemented (worktree `/home/jo/rf/ragflow_go-rc353`, branch `lab/rc353-ask-citations`, merged), code-reviewed by
  sol (r1: two regressions fixed; r2: SHIP), deployed, acceptance passed (`audits/rc353_deploy_20261130/`):
  `probe2.py` FAILS 0 (TCM Ask, upstream-kind Ask and stub chat turn each cite the quoted kept chunk), RC-350 smoke
  FAILS 0, logs clean. RC-360 (Go chat citations) fixed with it. Rebase prompt L99.
- Registered RC-359 (prod candidate: the fork's citation hydration never runs, so prod cites on tokens only;
  operator decision, sent to the prod session as info) and RC-361..368 (lab residuals, all Low/Medium candidates).
- Not observed at runtime: whether upstream-kind turns actually fetched vectors and blended (debug-level log; a
  verbatim quote wins on tokens alone). Unit pins cover the blend.

## Next (lab)

1. RC-352: OpenAI stream marker routing (`openai_chat.go` stream loop: route `Answer` between StartToThink /
   EndToThink to `reasoning_content`, fork `openai_api.py:172-186`). Runtime symptom captured in
   `audits/rc350_deploy_20261130/smoke/openai_stream_frames.json`.
2. RC-356: reload a lab turn with citations and compare the stored content with the final. Now feasible: an
   upstream-kind stub chat turn cites (`audits/rc353_ask_citations_20261130/probe2.py` builds one).
3. RC-350 residual: M6b / M8f need an agentic end-to-end turn; one runtime check of the agentic final's think form
   when a reasoning model is available in the lab.
4. RC-267 step 4 (prod DEPLOYED 2026-11-30, merge `781ac44d0`, HEAD `108911185`; register updated `8c3627d60`):
   vendor golden v2 `test/unit_test/rag/utils/rc267_vision_collection_name_golden.json` from fork `108911185`
   (sha256 `afdcd4ef27925a74baf035f08620cece716fcc0bf5ab752c77917e030fa6249a`, rechecked by the lab), and bind rows R4/R5 (empty `kb_id` refused with and without a
   generation) in the Go name code. Register: RC-267 entry, RC-357, RC-358.
5. RC-353 residuals, if picked up: RC-368 (numeric `pyUnescape` order, cheap), RC-365 (chat hydration dim), RC-362
   (`kb_prompt` parity, Medium).
6. Items 2-6 of `handover_20261129b_lab_next.md` "Next" carry over unchanged (lab harness hygiene, RC-347, RC-351,
   vendor update, RC-277 residual).

Waiting on others: unchanged from `handover_20261129b_lab_next.md`, plus the operator's call on RC-359.

## Notes

- `InsertCitations(ctx, scorer, answer, citationTexts, embedder, chunkVectors, tk, vt)`: the citation text is the page
  text (`citationTextForChunk`), not `cited_content_with_weight`. Unit tests inject a `citationScorer`; real-token
  parity is the manual-tier `TestInsertCitationsRealTokensMatchFork`.
- Lab Ask over fork-profile datasets scores on tokens only (no chunk vectors, = prod); upstream-kind chunks carry
  vectors and hydrate + blend.
- `probe2.py` needs a question whose kept chunks contain a long unique sentence; TCM's "Which herbs…" retrieves only
  headings. TCM Ask reference `content` is the cited caption; the page text comes from `/retrieval` by chunk id.
- The upstream-kind dataset create ignores `parser_config.chunk_token_size` (one chunk for the probe's 4-line txt).
- Worktree `/home/jo/rf/ragflow_go-rc353` is merged and can be removed (`git worktree remove`).
- Carried notes of `handover_20261130b_lab_next.md` and `handover_20261129b_lab_next.md` still apply.
