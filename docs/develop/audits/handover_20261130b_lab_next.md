# Lab handover 2026-11-30 (b) → next lab session

Supersedes `handover_20261130a_lab_next.md`. Runtime: api, ingestor and admin run Go `c9522190` (source merge
`9fb8c04a5`, rollback `backups/ragflow_server.pre-rc350-20261130T103544Z` = `32d0999d`); web `dist-da41bb363`. This
session is the only writer of the production bug register.

## Since (2026-11-30 a)

- RC-350 designed (r3 after two sol rounds; `audits/rc350_visible_answer_20261130/design.md`), implemented
  (worktree `/home/jo/rf/ragflow_go-rc350`, branch `lab/rc350-visible-answer`), sol code review r1 (tests only,
  folded), merged `9fb8c04a5`, deployed, smoke 26/26 (`audits/rc350_deploy_20261130/`).
- RC-352 confirmed at runtime by the RC-350 smoke. Registered RC-354 (tool stream, latent), RC-355 (markdown
  normalizer), RC-356 (stored stream turn may lack citations).

## Next (lab)

1. RC-353: the RC-350 smoke's Ask final had no `[ID:n]`, but its answer was a stub table unrelated to the chunks, so
   that is not evidence. Ask a real question on a lab dataset (stub script answer quoting a chunk sentence), check
   for markers; if absent, wire the embedder at `server.go:323` (small).
2. RC-352: OpenAI stream marker routing (`openai_chat.go` stream loop: route `Answer` between StartToThink /
   EndToThink to `reasoning_content`, fork `openai_api.py:172-186`). Runtime symptom already captured.
3. RC-356: reload a lab turn with citations and compare the stored content with the final.
4. RC-350 residual: M6b / M8f need an agentic end-to-end turn (fork chat with the agentic route); one runtime check
   of the agentic final's think form when a reasoning model is available in the lab.
5. RC-267 step 4 (unblocked 2026-11-30): vendor golden v2 from fork `6a21c9db9` (branch `rc267-step4`, not yet
   deployed in prod: confirm the golden's sha256 against prod's final commit before vendoring; at `6a21c9db9` it is
   `afdcd4ef…fa6249a`, checked by the lab 2026-11-30; prod's deploy notice will name the deploy commit and sha256) and bind rows R4/R5
   (empty `kb_id` refused with and without a generation) in the Go name code. Register: RC-267 entry, RC-357, RC-358.
6. Items 2-6 of `handover_20261129b_lab_next.md` "Next" carry over unchanged (lab harness hygiene, RC-347, RC-351,
   vendor update, RC-277 residual).

Waiting on others: unchanged from `handover_20261129b_lab_next.md`.

## Notes

- `StreamThinkTagDelta` now returns `(deltas, rawText func() string)`; read `rawText` only after the channel closes.
- The OpenAI-compatible route is `POST /api/v1/openai/:chat_id/chat/completions`; Ask can be smoked through a
  throwaway search app (`search_config {kb_ids, chat_id}`, `/searches/<id>/completions`) without shared config
  changes (`audits/rc350_deploy_20261130/smoke.py`).
- `OpenAIChatService` holds a concrete `*ChatPipelineService` (`openai_chat.go:112-115`): authoritative OpenAI finals
  cannot be faked at unit tier.
- Carried notes of `handover_20261129b_lab_next.md` still apply.
