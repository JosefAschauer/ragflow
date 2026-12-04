# T3 enumeration review, sol r1 (2026-12-04)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.174.0, read-only sandbox, exit 0, tree unchanged
(`git status --short` before and after: only `.codegraph/`, `.serena/`, `t3_enum/`). Every Codex finding below was
re-opened at its file:line by the calling agent; findings R8 to R14 are the calling agent's own, from the same
verification pass. Scope: `t3_enum/ENUMERATION.md` sections 1 to 6 at `8c7033de5`. No secret value was read; the live
config was inspected by key name and by the non-secret `fork_sidecar` lines only.

## Impact checked

CodeGraph CLI (index present), callers:
- `ChatEndpoint` (`chatmodel.go:541`): `admitModels` (`runner.go:782`, `:800`, `:823`), `PrepareEnrich` (`enrich.go:156`),
  `resolveModel` (`forkeval/abstain/command.go:405`), tests `figure_test.go`, `toc_test.go`.
- `admitModels` (`runner.go:757`): `run` (`:377`), `admitResources` (`admit.go:332`), `PrepareEnrich` (`enrich.go:134`),
  `VisualGraphInput` (`visualgraph.go:115`, vision and embedding needs only, so no `ChatEndpoint` call), test
  `extras_test.go:259`.
- `RequireImageKey` (`runner.go:851`): `run` (`:385`) only.
- `requireChatKey` (`runner.go:844`): `runOnlyChecks` (`:654`), `PrepareEnrich` (`enrich.go:163`). The exported
  `RequireChatKey` (`runner.go:868`) is also called by the abstain wiring (`forkeval/abstain/wire.go:144`).
- `runOnlyChecks` (`runner.go:640`): `run` (`:371`).
- `admitResources` (`admit.go:330`): `admitDocuments` (`admit.go:294`) <- `AdmitDocumentsWith` (`:170`; callers
  `AdmitDocuments` `:162`, `admitGuarded` `document_reparse.go:85`) and `AdmitDocumentAs` (`:190`; caller
  `admitForkReparseAs` `document_parse.go:389`).
- Config wiring of `fork_sidecar.chat_model`: API admission `internal/server/api/fork_admission.go:98`; ingestor runner
  `internal/ingestion/service/fork_document.go:139`; abstain `internal/forkeval/abstain/wire.go:142`. No
  `image_model` key exists in `fork_sidecar_config.go`.

## Findings

### R1
- UNIT: section 2 (demand table, "Reading"), F4
- VERDICT: FAIL (Medium, VERIFIED)
- REASON: The chat demand is double-counted and misattributed. The four `cf42e596` extras documents have a NULL
  document `llm_id` and `toc_extraction: true`, so they fall under the "NULL, tenant default mimo, 5 with TOC" row.
  Distinct chat documents are 19 (13 + 5 + 1), not 23. Document `2522c93e` stands in the Tenant column (both extras
  datasets are tenant `18ae692a`). Its effective chat id is its own `Qwen/Qwen3-VL-8B-Instruct-FP8___VLLM@default@VLLM`
  (the document `llm_id` wins over the task's, and the task's is the tenant's). Dataset `46640130`'s `llm_id` is not
  used. So 14 distinct documents need production VLLM (13 TOC + `2522c93e`) and 5 need mimo on OpenRouter, not
  "13 of 23".
- EVIDENCE: `T2_DESIGN.md:136-137` (Q2 rows), `:152-156` (Q3, four NULL + TOC true, `2522c93e` VLLM + TOC NULL),
  `:159` ("Four use the tenant default (mimo) and also build a TOC. One uses a local VLLM model"), `:163-167`,
  `:171-176` (task `llm_id` is the tenant's; `parser_config.llm_id or ctx.llm_id`).
- SCOPE: section 2 table row "chat (extras)", "Reading: Chat", F4, and Q1/Q7 text that quotes the numbers.

### R2
- UNIT: section 1 bullet 1 and F1 (failure mechanism)
- VERDICT: FAIL (Medium, VERIFIED for code, the runtime outcome with a key present is SUSPECTED)
- REASON: The conclusion (one switch, no image-only mode) holds. The stated consequence does not. "For 13 TOC
  documents that endpoint is unreachable, and the run fails them after admission" mixes two cases. (a) Today the
  ingestor mounts no `/run/secrets/*`, so with `chat_model: cloud` every TOC or extras document fails in
  `runOnlyChecks` (`requireChatKey`), and every enrichment row with a VLM model fails with `CodeChatKey`, before any
  endpoint is contacted. This includes the mimo/OpenRouter documents, not only the VLLM ones. (b) With a chat key
  mounted, the fork's TOC call swallows every `Exception` per section (`gen_toc_from_text`), so an unreachable VLLM
  gives a document without a TOC, not a failed run. Extras provider errors are also silent per chunk (T2 finding 3).
  Also, "in the API and the ingestor at once": API admission only resolves and checks the three parse slots, it does
  not run enrichment or abstain.
- EVIDENCE: `runner.go:648-656`, `enrich.go:160-166`, `compose.go-app.yml:135-170` (no secrets mount in the ingestor),
  `vision_sidecar/vendor/rag/prompts/generator.py` `gen_toc_from_text` (`except Exception as e: logging.exception(e)`),
  `T2_DESIGN.md:68-69`, `admit.go:330-340`.
- SCOPE: F1 wording, section 1 bullet 1's last sentence.

### R3
- UNIT: section 1 bullet 1 (citation)
- VERDICT: FAIL (Low, VERIFIED)
- REASON: "with the same config value (`internal/ingestion/service/fork_document.go:140`)" cites the ingestor
  runner's wiring (`ChatMode: sidecar.ChatModel` at `:139`), not the API's. The API admission takes it at
  `internal/server/api/fork_admission.go:98`. The config field is at `fork_sidecar_config.go:27` (`:26` is its
  comment).
- EVIDENCE: `fork_admission.go:91-101`, `fork_document.go:139`.
- SCOPE: citations in section 1 bullet 1.

### R4
- UNIT: section 1 "API reach today"
- VERDICT: FAIL (Low, VERIFIED)
- REASON: The API has nine networks (lab, model-egress, answer-chat, answer-rerank, answer-xai, answer-hf,
  answer-dashscope, answer-litellm, chat-stub), not eight. Six `extra_hosts` is correct.
- EVIDENCE: `compose.go-app.yml:91-101`, `:102-108`.
- SCOPE: one number in section 1.

### R5
- UNIT: section 1 "API reach today", F3, S2
- VERDICT: FAIL (Medium, VERIFIED)
- REASON: The API does mount `chat-model-api-key` (`:125`), and the comment at `runner.go:636-638` is factually stale. But "for the answer and query workers" is wrong: the answer
  workers take keys from `tenant_model_instance.api_key` through the ORM, query mode reads only the rerank key, and
  W0 v3 records the chat-key mount as "read by no mode; its removal is a W1 follow-up". `ANSWER.md:5-6`, `:10-11`
  supports "SELECT-only user", not "keys included". F3 therefore builds the closable D8 gap on a dead mount that an
  open follow-up says to delete (AGENTS.md: legacy is liability). The design has to choose: keep the mount with a
  new reader (the D8 presence check), or delete it per W0 v3; it cannot be "today's mount for the answer workers".
- EVIDENCE: `audits/vision_critical_path_20261018/w0_design_v3.md:140-144`; `compose.go-app.yml:124-126`;
  no Go or sidecar answer/query reader of `/run/secrets/chat-model-api-key` (`canonical_index.py:653` is the only
  reader, index/parse/enrich/abstain modes).
- SCOPE: section 1 bullets "API reach" and "Per-model keys", F3, S2, and a section 3 row for the W1 follow-up (R9).

### R6
- UNIT: section 1 bullet 3, T3-15, S1
- VERDICT: FAIL (Medium, VERIFIED)
- REASON: The key-name diff proves divergence, not "not rendered from the template". `tools/golabinfra`
  `generate-private` reads `docker/config_go/service_conf.go-lab.yaml.tmpl` and writes
  `service_conf.go-lab.yaml` (exclusive create), which is the documented bootstrap. The live file was generated once
  and hand-maintained since. This also matters for S1: the template has a code reader, so "delete" would break
  `generate-private`; regenerating must keep the tool's placeholder contract. The diff list also omits the `abstain`
  block (and `log`), which the live file has and the template lacks.
- EVIDENCE: `tools/golabinfra/main.go:290`, `:299` (`os.ReadFile(.../docker/config_go/<name>.tmpl)`), `:364`;
  key-name diff run in this review: live-only `abstain`, `admit`, `answer`, `eval_store`, `query`, `validate`, `log`,
  look-ahead and sampling keys, `index_slots`, `vision_slots`, `embedding_runtime_endpoints`, `symbol_map_dirs`, ...;
  template-only `max_concurrent_workers`.
- SCOPE: section 1 bullet 3, T3-15 status text, S1 rationale (name `golabinfra` as the template's reader).

### R7
- UNIT: section 3 (citations)
- VERDICT: FAIL (Low, VERIFIED)
- REASON: Three source cites point at the wrong lines of `../ENUMERATION.md`: T3-11 (no LLM cache) is at `:312`, not
  `:316-317`; T3-15 (template source) is at `:201-203`, not `:191-198`; the 7,960 total (section 2 Reading) is at
  `:55`; `:66-73` holds the per-tenant 7,915 and 45. T3-10's T1 cite is `:982-985`.
- EVIDENCE: `sed -n` of the cited lines in this review.
- SCOPE: citations only.

### R8
- UNIT: section 3 completeness; section 6 (missing question)
- VERDICT: FAIL (Medium, VERIFIED)
- REASON: Missing item: which forwarder and which invariant. Q1 says "over one existing forwarder", which implies
  joining the ingestor to the standing `answer-chat-egress`. Rebase invariant L28 (go_lab_rebase_prompt.md) admits the
  cloud chat path "only by an explicit operator setting ... through a raw TCP forwarder that is defined under a
  compose profile and not started", and `compose.go-egress.yml:124-139` carries that runbook for
  `chat-cloud-egress`. A standing ingestor route to `openrouter.ai` is an L14/L28 amendment (as U3 was) and leaves the
  profile-gated forwarder and its runbook as dead config. Neither the amendment nor the fate of `chat-cloud-egress`
  is an item or an operator question.
- EVIDENCE: `docs/develop/go_lab_rebase_prompt.md:516-521`; `docker/compose.go-egress.yml:124-139`, `:140-169`,
  `:172-203`.
- SCOPE: a section 3 row, a section 6 question (standing vs per-run reach for the ingestor; retire or reuse
  `chat-cloud-egress`), section 7's design list (invariant amendment).

### R9
- UNIT: section 3 completeness
- VERDICT: FAIL (Low, VERIFIED)
- REASON: The open W1 follow-up "remove the API chat-key mount" (W0 v3) is T3-relevant and conflicts with F3; it is
  not listed. See R5.
- EVIDENCE: `w0_design_v3.md:143-144`.
- SCOPE: one section 3 row.

### R10
- UNIT: section 6 Q1/Q3/Q7 (consistency with Phase 8)
- VERDICT: FAIL (Medium, VERIFIED that the document is silent)
- REASON: With `image_model: cloud` and `chat_model: stub`, Phase 8's re-ingest (before T3b, per Q7) indexes stub
  output for every TOC document (18), the extras documents (5) and every enrichment VLM lane, and abstain uses the
  stub. The census documents that need chat are also figure-bearing DeepDOC documents (T2 Q3: "each also needs T1's
  image slot"), so re-parsing them after T3b re-describes their figures, a second paid run. The document asks no
  question on this: exclude TOC/extras/enrichment documents from Phase 8 until T3b, accept stub content and re-parse
  later (with the cost), or bring T3b first.
- EVIDENCE: `t3_enum/ENUMERATION.md:135-137`, `:146-147`, `:159-160`; `T2_DESIGN.md:162`; `../ENUMERATION.md:299-301`
  (Phase 8 re-describe, paid).
- SCOPE: a section 6 question (or an addition to Q7), and the demand section for the enrichment lane, whose demand
  section 2 does not enumerate (`../ENUMERATION.md` "Not computed: artifact_enrichment_vlm_model").

### R11
- UNIT: section 3 (T3-11) and section 6
- VERDICT: FAIL (Low, VERIFIED)
- REASON: T2's T3 hand-off includes "the cost of repeated extras calls without a cache". T3-11 marks only the cache
  decision settled; the cost item is not listed. RC-396's register entry names T3 as its trigger for a decision;
  T3-13 lists it but no question carries the decision (Q7 only schedules it).
- EVIDENCE: `T2_DESIGN.md:1444-1446`; `production_bug_register.md:7175-7181`.
- SCOPE: section 3 rows, Q7 text.

### R12
- UNIT: section 6 Q2 and Q4 (consistency)
- VERDICT: FAIL (Low, VERIFIED)
- REASON: Q2 falls back to (b) per-model keys when the tenants' keys differ, but Q4's recommended close is a file
  mount plus a file presence check. Under (b) that check proves nothing about the resolved row's key; F3 says so, Q4
  does not carry it. Q4 should be conditional on Q2. Also the Q4 guard reaches every `admitDocuments` path
  (`admitGuarded` re-parse, `admitForkReparseAs` parse, `AdmitDocuments`); the enumeration does not list them
  (first-shot rule: a new guard comes with its writer list).
- EVIDENCE: `runner.go:851-863`; callers listed under Impact checked.
- SCOPE: Q4 text; the T3a design's guard reach list.

### R13
- UNIT: F5, Q5, Q6
- VERDICT: FAIL (Low, VERIFIED)
- REASON: "At most 5 image calls" is counted in figure jobs, but each figure call goes through the OpenAI client
  (default `max_retries` 2, retries 408/409/429/5xx) and the fork's own retry layer (`LLM_MAX_RETRIES`, default 5),
  so provider attempts and paid requests can exceed figure jobs, and retried 429s are not visible as failures. Q6's
  "read the smoke's 429 count" needs a defined source (forwarder or client log). F5's "not bounded by any lab control"
  overstates: `ingestor.concurrent_workers` (5) and the look-ahead budget bound the children; only the per-call rate
  is unbounded.
- EVIDENCE: `vision_sidecar/vendor/rag/llm/cv_model.py:446`, `:137`; `.runtime/vision/site-packages/openai/_constants.py:10`;
  live conf `concurrent_workers` `:62`, `canonical_lookahead_slots` `:81`.
- SCOPE: F5 wording, Q5 cap definition, Q6 measurement source.

### R14
- UNIT: section 1 "Key files" (completeness)
- VERDICT: FAIL (Low, VERIFIED)
- REASON: The Go presence checks omit the abstain lane's `RequireChatKey` call (`forkeval/abstain/wire.go:144`).
- EVIDENCE: `codegraph callers RequireChatKey`.
- SCOPE: one clause in section 1.

## Verified clean

- One `fork_sidecar.chat_model` (`fork_sidecar_config.go:27`, read `:380-383`, default stub) drives TOC, extras and
  image (`admitModels`), enrichment and abstain; no `image_model` key exists. The wire already carries `mode` per
  slot (`canonical_index.py` `CHAT_MODEL_FIELDS` includes `mode`; the image slot has the chat slot's shape), so Q3's
  per-lane mode is a Go config change with no sidecar wire change.
- Live config: `chat_model: stub`, `chat_stub_url` at `:88-89`; `canonical_parallel: 2` `:80`,
  `canonical_lookahead_children: 5` `:82`. Bind mounts `compose.go-app.yml:31`, `:111`, `:155`.
- Ingestor networks `:150`, no `extra_hosts`, no secrets mount. Running forwarders match `docker ps`.
  `chat-cloud-egress` defined at `compose.go-egress.yml:140-169`, not started; `answer-chat-egress` `:174-203`.
- Secrets: `chat-model-api-key` non-empty, no `image-model-api-key` (names and sizes only).
- Sidecar: `CHAT_KEY_FILE` `:30`, `chat_model_key` `:644`, `IMAGE_KEY_FILE` `:64`, `image_model_key` `:727`,
  `CHAT_MODEL_REFUSED` `:58-59`, `IMAGE_MODEL_REFUSED` `:66-67`, `canonical_enrich.py:613`, `canonical_abstain.py:251`.
- `RequireImageKey` `runner.go:851` called at `:385`; `requireChatKey` `:844` called at `:654`, `enrich.go:163`.
- `ModelEndpoint` `endpoint.go:37`; golden `model_endpoint_cases.json:338` accepts `http://u[]@v1.foo/`;
  `ChatEndpoint` branches call it at `chatmodel.go:544`, `:549`; `SlotNames` `:511`; commit `bcb453781` is U10.
- U3-D: 6 instances, 31 models, LiteLLM rewritten to `litellm-gateway`; production `vllm:8000` a P-DEPLOY gap
  (`u3/README.md:70-95`).
- Image demand 7,915 + 45 = 7,960 in 14 datasets; T1 Q2 (`:971-973`), Q6 (`:982-985`), Q8 (`:986-988`), D8
  (`:304-309`); T2 `:697-701`, X5 `:1105`, X6 `:1106`, `:1533`; `deploy_t2/README.md:85`.

## Overall verdict

APPROVE WITH CHANGES. The core facts hold (one switch for all five lanes, no image-only mode, the chat key is
mounted in the API and the comment is stale, image demand correct). The changes are factual corrections (R1 to R7,
R13, R14) and missing items or questions (R8 to R12). None needs a new enumeration round; R8 and R10 add operator
questions, which is where the operator must see them before T3a's design. Codex's own verdict was REVISE on its
seven findings (R1, R2, R4, R6, R11, R12, R13 here); the calling agent downgrades it because each finding has a
stated, local fix.

## Applied (lead, 2026-12-04)

All fourteen findings were applied to `ENUMERATION.md`. The lead re-opened R1, R5, R6 and R8 at their sources
before applying them.
- R1 is in the table, the Reading and F4.
- R2 is in F1 and section 1.
- R3, R4, R7 and R14 are citation and count fixes.
- R5 is in section 1, F3 and S2.
- R6 is in section 1, T3-15 and S1.
- R8 is T3-16 and Q9.
- R9 is T3-17.
- R10 is F6 and Q7.
- R11 is T3-11b and Q8.
- R12 is in F3 and Q4.
- R13 is in F5, Q5 and Q6.

Lead correction while applying: the first draft of Q8 said the fork sends no `user` field. That is wrong:
`../T2_DESIGN.md:1105` shows the fork's LiteLLM chat path sends it. Q8 now defaults to carrying it, and the T3a
design checks the image (CV) path. No second review round was run, because this is a docs-only enumeration, every
finding has a local fix, and the reviewer's verdict needed none.
