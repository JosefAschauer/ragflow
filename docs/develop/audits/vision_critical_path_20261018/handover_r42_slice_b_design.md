# Handover: D24 slice B design (written 2026-10-29)

Supersedes `handover_r41_slice_b.md`.

## Hard facts (verified 2026-10-29)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. Another session commits to
  `docs/develop/production_bug_register.md` (last seen `59e528205`): `git diff` it before staging, never stage it with
  other work.
- **Done:** slice B enumeration `r35_3b/slice_b_enumeration.md` + review r1 `r35_3b/review_slice_b_enum_r1.md`
  (in-model fallback: codex default profile at its spend cap, work profile failed token refresh; SHIP WITH FIXES,
  7 findings verified and applied), commit `86bcc7cda`; ledger entry "D24 slice B enumerated". No code changed.
  Deployed state unchanged since slice A (binary `02e7000b…`).
- Correction to r41: the document **list** answers the fork document config (`projectForkDocumentList`,
  `internal/handler/document.go:1300`); `GET /documents/:id` has none. No new backend read route is needed for the
  fork dialogs; `artifact_enrichment_version` is missing from the lab list.
- Defect: the chat settings save drops every stored `llm_setting` key outside `LlmSettingFieldSchema` (zodResolver
  strip probed with node in the `ragflow_go-d24a` web install; PUT replaces, lab `chat.go:889-893`, fork
  `chat_api.py:912`). Lab: TCM would lose 19 keys. **Do not save the TCM chat from the lab web** until the port lands.
  Production: register **RC-37** (API-only keys `rerank_window`, `citation_fallback_max`, `answer_revision_enabled`,
  `vision_grounding_request_timeout_seconds`; latent, 0 of 18 active chats).
- Reviewer (operator 2026-10-29): **Grok is the reviewer until 2026-10-31** unless told otherwise (memory
  `feedback_grok_reviewer_until_1031.md`; recipe `reference_grok_readonly_reviewer.md`). Review r2 of the enumeration
  (Grok) ended on an xAI 403 (credits / monthly spending limit) before its findings table; its one contradiction (the
  fork PUT does not merge) was verified and applied. **The xAI account needs credits** before the design review; if
  it stays blocked, ask the operator which reviewer to use.
- Web probe environment: `/home/jo/rf/ragflow_go-d24a/web/node_modules` exists (zod 3.25.76, resolvers 3.10.0, same
  pins as HEAD); the main checkout's `web/` has no `node_modules`. The d24a worktree (branch `lab/d24a`, merged) can be
  reused for probes or removed.
- Lab DB read access: `docker exec -i ragflow-go-stack-mysql-go-1 sh -c 'mysql -ugolab -p"$(cat
  /run/secrets/mysql-password)" ragflow_go'` (SELECT only without an operator OK).

## Next

1. **Slice B design** (Grok review) from the enumeration's "Open for the design" 1-7 and the amendments:
   fork chunk-method dialog for fork datasets (fill-if-absent defaults, no `pipeline_id` key, fork `chunk_method`);
   what the lab pipeline/change-parser dialog does on fork datasets; enrichment override + reparse vision toggle;
   chat gate source (`fork_parser_config` vs a by-ids projection, which reaches the agent retrieval node and file link
   dialog); chat save keeps unknown stored keys (schema vs PATCH/merge); GET default fill (`_DEFAULT_LLM_SETTING`,
   `rerank_blend_alpha` caveat); `vision_rerank_id` turn refusal vs save; `tenant_vision_grounding_id` write and model
   existence check. Open check: whether every stored document shape (31 with legacy `ext`, some `raptor`/`graphrag`)
   passes the lab validator from the ported dialog. Impact analysis with codegraph for every symbol changed.
2. Still open from slice A: the TCM copy's first save (operator decision) and the browser pass in the dev server.
3. Then F-SET-4 v2 (`fset4_design.md`), inv-199b (own enumeration), W6 f3 (`rf-chat-go`).

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; lab-data `--apply` needs an operator OK; `python3 -B`
always; no host pytest over `vision_sidecar/`; 0 RUNNING ingestion before changing `vision_sidecar/` in the main
checkout; never touch `ragflow_p1` or its containers (read-only probes fine); never push; commit reviewed work without
asking. Reviewer: Grok through 2026-10-31 (above), then codex by tier. Build/test/deploy recipe as in r38/r39.
