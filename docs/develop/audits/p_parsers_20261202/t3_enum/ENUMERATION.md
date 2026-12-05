# P-PARSERS T3 enumeration: cloud egress for parse (2026-12-04)

This is the enumeration only. No compose, secret, config or container change was made, and no model was called.
Section 6 separates lead decisions from operator approvals; the T3a design does not wait for the approvals. Sources were read in this session; every line number below was
re-derived on `spike/go-qdrant-rc1` at `8c7033de5`, not copied from `../ENUMERATION.md`'s network section (which
predates the U3, T1 and T2 deploys). Reviews: `review_sol_r1.md` (APPROVE WITH CHANGES, R1 to R14 applied) and
`review_sol_r2.md` (SHIP WITH FIXES, R2-1 to R2-6 applied; review cap reached).

## 1. Hard facts (runtime and code, observed 2026-12-04)

- **One mode switch for every lane.** `fork_sidecar.chat_model` (`internal/server/config/fork_sidecar_config.go:27`,
  read at `:380-383`, default `stub`) is the only mode. `ChatEndpoint` (`internal/ingestion/forkrun/chatmodel.go:541`)
  applies it to:
  - the TOC slot (`runner.go:782`), the extras slot (`runner.go:800`) and the image slot (`runner.go:823`), all
    inside `admitModels`;
  - the enrichment lane (`enrich.go:156`);
  - the abstain lane (`internal/forkeval/abstain/command.go:405`).

  The value is wired into API admission (`internal/server/api/fork_admission.go:98`), the ingestor runner
  (`internal/ingestion/service/fork_document.go:139`) and abstain (`internal/forkeval/abstain/wire.go:142`). API
  admission (`admitResources`, `admit.go:330-340`) resolves and checks only the three parse slots; it runs no
  enrichment and no abstain. There is no image-only setting. The wire already carries a `mode` per slot, so a
  per-lane mode is a Go config change with no sidecar wire change (review, "Verified clean").
- **The live config is one host file**, `/home/jo/rf/config_go/service_conf.go-lab.yaml`, bind-mounted read-only
  into api, ingestor and admin (`docker/compose.go-app.yml:111`, `:155`; the `x-app` anchor `:31`). Today:
  `chat_model: stub`, `chat_stub_url: http://chat-stub:18090/v1` (live file `:88-89`).
- **The live config has diverged from its template.** `tools/golabinfra` `generate-private` reads
  `docker/config_go/service_conf.go-lab.yaml.tmpl` and creates the live file once (`tools/golabinfra/main.go:290`,
  `:299`); since then the live file is maintained by hand. A key-name diff shows the template lacks `index_slots`,
  `vision_slots`, the look-ahead and sampling keys, `embedding_runtime_endpoints`, `symbol_map_dirs`, and the `query`,
  `admit`, `validate`, `answer`, `abstain`, `eval_store` and `log` blocks. The template still names
  `max_concurrent_workers` where the live file has `concurrent_workers`. Last template commit: `73473a870`. The host
  file is the runtime source of truth (S1).
- **Ingestor reach today:** networks `[lab, model-egress, chat-stub]` (`compose.go-app.yml:150`). It has no
  `extra_hosts` and no `/run/secrets/*` mount (`:135-170`).
- **API reach today:** nine networks and six `extra_hosts`, among them `openrouter.ai:172.31.250.10`
  (`compose.go-app.yml:91-108`). It mounts `chat-model-api-key` and `rerank-model-api-key` (`:125-126`).
  - Query mode reads the rerank key.
  - No mode reads the chat key file there: answer mode takes its keys from `tenant_model_instance.api_key`
    through the ORM, and the removal of that mount is an open W1 follow-up
    (`audits/vision_critical_path_20261018/w0_design_v3.md:140-144`).
- **Forwarders.**
  - Running (`docker ps`, 2026-12-04): `answer-chat-egress` (`openrouter.ai:443`, `172.31.250.10`,
    `compose.go-egress.yml:174-203`), `answer-rerank`, the four U3 forwarders and `jina-egress`.
  - Defined, not started: the profile-gated `chat-cloud-egress` (`:140-169`, `172.31.250.2`, target
    `${CHAT_CLOUD_HOST}`). Its runbook (`:124-139`) and rebase invariant L28 (`docs/develop/go_lab_rebase_prompt.md:516-521`)
    admit the parse-time cloud chat path only by an explicit operator setting, through that forwarder, started per run
    and stopped after it.
- **Key files.** Host `/home/jo/rf/config_go/secrets/` holds `chat-model-api-key` (non-empty) and no
  `image-model-api-key`. Values were not read.
  - The sidecar reads one process-wide chat key (`vision_sidecar/canonical_index.py:30`, `chat_model_key` `:644`).
    That key serves the TOC, extras, enrichment (`canonical_enrich.py:613`) and abstain (`canonical_abstain.py:251`)
    slots. There is one image key (`IMAGE_KEY_FILE` `:64`, `image_model_key` `:727`). Stub mode reads neither.
  - Go checks presence before work: `RequireImageKey` (`runner.go:851`, called at `:385`); `requireChatKey`
    (`:844`, called in `runOnlyChecks` `:654` and `enrich.go:163`); `RequireChatKey` from the abstain wiring
    (`wire.go:144`).
- **Per-model keys are the fork's own source.** The fork, and the lab's answer mode, resolve `api_key` from
  `tenant_model_instance` (`w0_design_v3.md:140-142`). U3-D copied six instances and 31 models, keys included, into
  the lab (`audits/p_xlang_20261201/deploy/u3/README.md`, "U3-D"). The parse lanes refuse a key in the request
  (`CHAT_MODEL_REFUSED`, `IMAGE_MODEL_REFUSED`, `canonical_index.py:58-59`, `:66-67`) and take it only from the files.
- **Endpoint rule: settled by T2 U10** (commit `bcb453781`). `ModelEndpoint` (`internal/visioncanonical/endpoint.go:37`)
  is the netloc port; the shared golden `vision_sidecar/testdata/model_endpoint_cases.json` pins it on both sides,
  including `http://u[]@v1.foo/` as accepted (`:338`). Both `ChatEndpoint` branches call it (`chatmodel.go:544`,
  `:549`).

## 2. Demand: slot × endpoint × documents

The figures come from the production census already recorded (read-only SELECTs, 2026-12-02); nothing was
re-queried.

| Slot | Tenant | Model (endpoint) | Distinct documents | Source |
|---|---|---|---|---|
| image (figures) | `18ae692a` | `xiaomi/mimo-v2.6-pro@openrouter@OpenRouter` (`https://openrouter.ai/api/v1`) | 7,915 in 13 datasets (upper bound: only documents with figures call) | `../ENUMERATION.md:71`, `../T1_DESIGN.md:70` |
| image (figures) | `3d85f46a` | `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible` (`https://openrouter.ai/api/v1`) | 45 in 1 dataset | `../ENUMERATION.md:72`, `../T1_DESIGN.md:71` |
| chat (TOC) | `18ae692a` | document id `Qwen/Qwen3-VL-8B-Instruct-FP8___VLLM@default@VLLM` (production VLLM) | 13 | `../T2_DESIGN.md:136` |
| chat (TOC; 4 of them also extras) | `18ae692a` | tenant default mimo (OpenRouter) | 5 (the 4 `cf42e596` extras documents are among them) | `../T2_DESIGN.md:137`, `:152-159` |
| chat (extras only) | `18ae692a` | document `2522c93e`'s own `Qwen/Qwen3-VL-8B-Instruct-FP8___VLLM@default@VLLM` (production VLLM) | 1 | `../T2_DESIGN.md:156`, `:171-176` |
| chat (other document ids) | `18ae692a`, `3d85f46a` | VLLM ×3, Tongyi-Qianwen, LiteLLM `deepseek-V4-Pro` | 0 with TOC or extras today | `../T2_DESIGN.md:132-146` |
| enrichment VLM lane | `18ae692a` | dataset pick `Qwen/Qwen2.5-VL-3B-Instruct-AWQ` (row `62812a38`, VLLM, `http://qwen-vl-server:8000/v1`, production-local) | 449 (447 active) in 3 datasets | probe below |
| enrichment VLM lane | `18ae692a` | dataset pick mimo (row `d04c6b8c`, OpenRouter) | 18 in 1 dataset | probe below |

Dataset `46640130`'s `llm_id` is not used: the task's `llm_id` is the tenant's, and the document's own id wins
(`../T2_DESIGN.md:171-176`).

**Read-only production probe (2026-12-04, after sol r1; `t3_probe/t3_probe.py` and `t3_probe_model.py`, output `t3_probe/output.txt`, run in `ragflow_test` under
`timeout 60` with `SET SESSION TRANSACTION READ ONLY`; only counts, names and booleans left the database):**
- The two image defaults: mimo (tenant `18ae692a`, instance `openrouter`, `cefc83fc…`) and qwen3-vl-235b
  (tenant `3d85f46a`, instance `def`, `1f17d32e…`). Two rows on two instances, **one distinct key**
  (`COUNT(DISTINCT SHA2(api_key,256))` = 1). Both keys are non-empty.
- The enrichment lane follows the dataset's `artifact_enrichment_vlm_model`, never the document's
  (`vision_sidecar/vendor/rag/utils/vision_rag.py:195-204`). Four datasets set it, all with
  `artifact_enrichment_enabled: true`: the two rows of the table above.
- The lab runs that lane capped. `fork_sidecar.enrichment_vlm_call_cap` is unset in the live conf, so it defaults
  to 0, and a document with a lane model ends "lane: capped" (`fork_sidecar_config.go:30-34`).

Reading:
- **Image:** 7,960 documents (`../ENUMERATION.md:55`; 7,771 active), one host (`openrouter.ai`), two tenants.
  **One image key serves both:** the probe found one distinct key.
- **Enrichment:** at most 467 documents (dataset membership; a document-level opt-out wins, `vision_rag.py:169-170`,
  and the probe read no document `parser_config`). At most 449 of them need production's `qwen-vl-server`, which the lab cannot reach; 18
  need mimo.
- **Chat:** 19 distinct documents today. 14 need production's VLLM, which the lab cannot reach (U3 README, "Not done
  here": production `vllm:8000` is a P-DEPLOY gap); 5 need mimo on OpenRouter. All 19 are figure-bearing DeepDOC
  documents, so each also needs the image slot (`../T2_DESIGN.md:162`). The other chat ids have no TOC or extras use
  today.
  - **Correction (2026-12-04, `../phase8_estimate/ESTIMATE.md`):** only 7 of the 19 are DeepDOC and pass the
    figure gate. The other 12 use a VLLM layout (7), MinerU (3) or Docling (2). `../T2_DESIGN.md:162` covers only
    the 5 extras documents. F6 and Q-C therefore concern 7 documents for the figure cost.

## 3. Items deferred to T3 (sweep of `p_parsers_20261202/`, the ledger, the register and handovers a-h)

| ID | Item | Source | Status |
|---|---|---|---|
| T3-1 | Ingestor joins the forwarder(s): network plus `extra_hosts` | `../ENUMERATION.md:276-282` | open; facts in section 1 |
| T3-2 | T3 is its own unit, one narrow astra pass on the compose diff | `../ENUMERATION.md:302-306` | decided (lead, operator "best practices") |
| T3-3 | Go vs sidecar endpoint rule (T1 F10, NFKC, brackets, `u[]@`) | `../T1_DESIGN.md:1040`, `../T2_DESIGN.md:1116`, `review_t2_r2.md:75-76` | **settled** by T2 U10 (section 1, last bullet). `../ENUMERATION.md:305` still lists it under T3; superseded |
| T3-4 | `profile` and `runtime_model_name` unbounded at admission | `../T2_DESIGN.md:638-641` | **settled** by U10 (`SlotNames`, `chatmodel.go:511`) |
| T3-5 | Cloud-key gap: the API purges a re-parse before the run finds a missing key | `../T1_DESIGN.md:304-310`, `:986-988` | accepted for T3a, closed in T3b (L5) |
| T3-6 | One process-wide key per slot vs the endpoints documents name | `../T1_DESIGN.md:971-973`, `../T2_DESIGN.md:697-701` | T3a: one image key (L6, probe); T3b: per-model keys (L4) |
| T3-7 | Which chat endpoints the lab serves at go-live (T2 §13 Q4) | `../ENUMERATION.md:315` | T3b (L1, L4) |
| T3-8 | LiteLLM literal-IP `base_url` needs the U3-D rewrite or a route | `../ENUMERATION.md:194-195` | U3-D rewrote the three LiteLLM instances to `litellm-gateway` (U3 README). Open only for rows U3-D did not copy |
| T3-9 | Ingestor expect targets in `l14_probes.sh` | `../ENUMERATION.md:199-200`, `:280` | open (design) |
| T3-10 | Call rate: 10 figure workers per parse child × concurrent children | `../T1_DESIGN.md:982-985`, `../T2_DESIGN.md:700` | L3. Live: `concurrent_workers: 5` (`:62`), `canonical_parallel: 2` (`:80`), `canonical_lookahead_slots: 1` (`:81`), `canonical_lookahead_children: 5` (`:82`) |
| T3-11 | No LLM cache in parse mode, cloud included | `../ENUMERATION.md:312` | settled (operator 2026-12-03) |
| T3-11b | Cost of repeated extras calls without a cache | `../T2_DESIGN.md:1444-1446` | T3b (L4) |
| T3-12 | 80-minute extras deadline (deviation X6) | `../T2_DESIGN.md:1106`, `:1533` | T3b (L4) |
| T3-13 | Chat request `user` field never sent (deviation X5, RC-396) | `../T2_DESIGN.md:1105`; `production_bug_register.md:7175-7181` | T3b, follow the fork (L4) |
| T3-14 | Cloud mode never exercised by any deploy or oracle | `../deploy_t2/README.md:85` | operator, Q-B |
| T3-15 | Live config's template source | `../ENUMERATION.md:201-203` | **settled** here (section 1): generated once by `golabinfra`, hand-maintained since; S1 |
| T3-16 | Forwarder and invariant: L28 admits the cloud parse path only per run, through the profile-gated `chat-cloud-egress` | `go_lab_rebase_prompt.md:516-521`; `compose.go-egress.yml:124-169` | operator, Q-D |
| T3-17 | W1 follow-up: remove the API's unread `chat-model-api-key` mount | `w0_design_v3.md:143-144` | T3a removes the mount (L5) |
| T3-18 | Enrichment VLM lane demand | `../ENUMERATION.md` "Not computed" | **settled** by the probe (section 2): at most 467 documents, at most 449 on production `qwen-vl-server` (upper bounds) |

## 4. Findings

- **F1. T3 cannot turn on the image lane alone.** With one switch (section 1), cloud image descriptions also turn the
  TOC, extras, enrichment and abstain slots to cloud. What follows depends on the keys:
  - Today the ingestor mounts no secret, so every TOC or extras document fails in `runOnlyChecks`
    (`runner.go:648-656`), and every enrichment row with a VLM model fails at `enrich.go:160-166`. This happens
    before any endpoint is contacted, and it includes the mimo documents.
  - With a chat key mounted, the fork's TOC call swallows exceptions per section (`gen_toc_from_text`,
    `vision_sidecar/vendor/rag/prompts/generator.py`), and extras provider errors are silent per chunk
    (`../T2_DESIGN.md:68-69`). An unreachable VLLM therefore gives a document without a TOC or extras, not a failed
    run. This was read in code and not observed at runtime.

  An image-only cloud setting needs a per-lane mode: a second config key read by the image branch of `admitModels`
  and by the image key check.
- **F2. Process-wide keys are a lab construct; the fork keys per model.** The fork resolves `api_key` from the
  model instance row, and the lab's answer mode does too (section 1). The parse lanes take one file per slot.
  - For the image lane at go-live it holds: both tenants' OpenRouter rows carry one key (probe, section 2).
  - For chat it cannot hold: the named chat models span OpenRouter, VLLM, Tongyi-Qianwen and LiteLLM.
  - Memory D6 ("do not add safeguards production does not have") favours per-model keys from the database. That
    is a wire and isolation change in parse mode: the request today refuses a key, so the key would have to come
    from a database read in the child, as in answer mode.
- **F3. The D8 gap and the API chat-key mount.**
  - The comment at `runner.go:636-638` says the API "never mounts" the chat key file. The API does mount it
    (`compose.go-app.yml:125`), but no mode reads it, and W0 v3 lists the mount's removal as an open follow-up.
  - Closing the D8 gap with file keys needs the key file mounted in both containers and a presence check on the
    cloud lanes in `admitResources`. That gives the API mount a reader, which reverses the W1 follow-up.
  - With per-model keys from the database (F2), the check becomes "the resolved row has a key", and no file is mounted in
    the API. L5 therefore closes the gap once, in T3b's form.
  - The guard's reach is every `admitDocuments` path: `AdmitDocuments` (`admit.go:162`), `admitGuarded`
    (`document_reparse.go:85`) and `admitForkReparseAs` (`document_parse.go:389`). The design lists each of them.
- **F4. Most chat demand needs a host the lab cannot reach.** Of the 19 chat documents, 14 need production's VLLM.
  That host decision belongs to P-DEPLOY, not to the egress work.
- **F5. The per-call rate has no limiter.** The children are bounded by `ingestor.concurrent_workers` (5) and the
  look-ahead budget. Each child runs up to 10 figure calls (`../T1_DESIGN.md:982`), on one OpenRouter key. The fork
  has no limiter on this path either.
  - The figure call path is `picture.vision_llm_chunk` → `LLMBundle.describe_with_prompt` →
    `GptV4.describe_with_prompt`, which calls `client.chat.completions.create` once
    (`vision_sidecar/vendor/rag/app/picture.py:198`, `api/db/services/llm_service.py:394-400`,
    `rag/llm/cv_model.py:451-460`). The fork's own retry loop (`LLM_MAX_RETRIES`, `cv_model.py:137`, `:305`) wraps
    only `async_chat`, not this path. (This corrects sol r1 R13, which nested both layers.)
  - The OpenAI client retries 2 times (openai 2.41.0 `DEFAULT_MAX_RETRIES`, `../T1_DESIGN.md:1006-1010`) on
    408/409/429/5xx and on connection errors and timeouts. So each figure makes at most 3 SDK attempts per parse
    attempt. That is not a ceiling on HTTP sends: the SDK follows redirects (`openai/_base_client.py:838`; sol r2
    R2-1, an offline mock run gave 6 sends for one call on 307 then 500). A retried 429 does not show as a failure.
  - OpenRouter's limits for this key are unknown (not looked up).
- **F6. Phase 8 before T3b means stub content and a second paid run.** With the image lane in cloud and chat on the
  stub, a Phase 8 re-ingest indexes stub TOC or extras output for the 19 chat documents. Those documents are also
  figure-bearing, so their re-parse after T3b re-describes their figures and is paid a second time.
  - The enrichment documents (at most 467) are a different case. The lane is capped in the lab (section 2). A
    document whose lane model resolves and which has an unsettled candidate ends as a capped enrichment row
    (`progress = -1`, lane cause `capped`). The sweep re-runs that row without a re-parse once the configured cap is
    higher (`internal/ingestion/forkrun/enrichment.go:684-688`, `:727`). A refused model ends as
    `LaneUnresolvableModel` instead, which the capped sweep does not pick up (`enrich_failure.go:412-416`).
  - **The cap may be raised only together with the lane's cloud mode (T3b).** The lane follows `chat_model`
    (`enrich.go:156`), which L2 keeps on the stub. The expected enrichment version hashes the model id, not the
    mode (`vision_rag.py:225-229`). A raise under the stub therefore settles the rows on stub answers and closes
    them as done (`enrichment.go:741`), and a later switch to cloud does not re-run them. What the stub returns to a
    lane call was not observed.
  - A raise in cloud mode is a paid run (the 18 mimo documents; the 449 need production's `qwen-vl-server` in any
    case), so it needs the operator's OK (Q-E).

## 5. Lead-settled items (no operator decision needed)

- **S1. Template:** regenerate `docker/config_go/service_conf.go-lab.yaml.tmpl` from the live file's structure,
  keeping `golabinfra`'s placeholder contract (`missingkey=error`, `main.go:299-305`). It cannot be deleted, because
  `generate-private` reads it. Separate docs commit; not part of the compose diff. **Done 2026-12-04** (ledger
  checkpoint of that date): the template's parsed YAML equals the live file's, with the five infra placeholders in
  place of the rendered values. Only comments differ:
  - line 2 and the `chat_model` block stay the template's, because the live file's are stale;
  - the `answer` and `log` comments were corrected after review.
- **S2. Stale comment** `runner.go:636-638` ("which the API never mounts"): rewritten in T3a, which removes that
  mount (L5).
- **S3. `../ENUMERATION.md:305`:** a note that the endpoint rule went to T2 U10 (T3-3).

## 6. Decisions

The operator's standing rule (memory `feedback_ask_fable_before_operator`, 2026-12-04) reserves operator approval for
production, pushes, paid runs and backfills. Everything else here is a lead decision, taken with the advisor.

### 6.1 Lead decisions (advisor-checked, recorded as assumptions)

- **L1. Split:** T3a (image egress) now; T3b (chat endpoints and per-model keys) later. T3a gives Phase 8 its figure
  descriptions over one host. T3b waits for the go-live chat endpoint list and P-DEPLOY's production-VLLM decision
  (F4).
- **L2. Per-lane mode:** add `fork_sidecar.image_model` (`stub`/`cloud`, default `stub`). It is read only by the image
  branch of `admitModels` and by `RequireImageKey`. TOC, extras, enrichment and abstain stay on `chat_model: stub`.
  The wire already carries `mode` per slot (section 1).
- **L3. Rate:** fork parity, with no limiter (D6). The live concurrency is kept for T3a. Phase 8's concurrency is
  sized from what the smoke shows before the paid run.
- **L4. T3b scope:** the endpoint list (T3-7), per-model keys from the database (F2) for the chat slots **and the
  image slot** (one key source, so T3a's image key file and its mount go in T3b), the D8 presence check on every
  `admitDocuments` path F3 lists (L5), the enrichment lane's cloud mode (F6), the extras cost without a cache
  (T3-11b), the 80-minute bound (T3-12) and RC-396. RC-396 follows the fork: its LiteLLM chat path sends `user`
  from the task's `user_id` (`../T2_DESIGN.md:1105`), so T3b carries the value with a golden. Whether the image
  (CV) path sends `user` too is checked in the T3a design.
- **L5. The D8 gap (T3-5) for T3a: accepted, and closed once in T3b's per-model form.** A file-presence check plus an
  API image-key mount would be deleted again when keys move to the database (AGENTS.md: no dual paths). Under T3a the
  gap needs a deployment fault (the image key missing in the ingestor while `image_model: cloud`), and such a
  re-parse fails visibly and re-parses once the key is there. The API's unread `chat-model-api-key` mount (T3-17)
  is removed in T3a's compose diff.
- **L6. Key source for T3a:** one image key file, `/run/secrets/image-model-api-key`, in the ingestor only. The
  probe shows both tenants' image rows carry one key. Copying it from production is the operator's Q-A.

### 6.2 Operator approvals (production, paid)

- **Q-A. Copy production's OpenRouter key into the lab image-key secret** (as U3-D copied keys: a read-only
  production SELECT into a mode-600 file, never printed). Recommended: yes.
  - **Dropped (2026-12-04, handover (i) precheck).** The lab already holds this key: the SHA-256 of
    `/home/jo/rf/config_go/secrets/chat-model-api-key` (raw or CR/LF-stripped) equals `SHA2(api_key,256)` of both
    image rows `2c387eae` and `d04c6b8c` (`t3_probe/qa_probe.py`, output `t3_probe/output.txt`; hashes passed on
    stdin, only booleans returned). T3a's image-key file is a copy of that lab file, so no new production read is
    needed. Paid use stays gated by Q-B and Q-E.
- **Q-B (answered 2026-12-04: option 1). A paid cloud smoke: an explicit exception to the no-live-LLM-testing rule** (memory
  `feedback_no_live_llm_testing`, operator 2026-10-07: no paid figure descriptions just for tests).
  - Option 1 (recommended): one throwaway lab dataset with one fixture of at most 5 figures, after the T3a deploy.
    It is compared with the stub oracle's shape, not its text.
    - Cap: at most 5 figures. The figure count is taken from the fixture's stub run before the paid run. Each figure
      makes at most 3 SDK attempts (F5), so about 15 requests are expected; redirects could add HTTP sends.
    - The cost is read on OpenRouter's activity page for the key (not opened in this session). The forwarder is a
      raw TLS pipe and sees connections, not requests.
    - The lead states the per-call price, read from OpenRouter's model page, before the run.
  - Option 2, which needs no exception: no smoke. The first document of the Phase 8 run approved under Q-E is the
    verification. The run stops after that document until its output and the request count are checked.
- **Q-C. Phase 8 scope:** keep the 19 chat documents out of Phase 8 until T3b (F6), so their figures are paid
  once. The enrichment documents stay in: their lane stays capped through Phase 8 and re-runs later without a
  re-parse (F6). Recommended: yes.
  - Restated with the cost estimate (2026-12-04): 7 figure-bearing documents, not 19 (correction in section 2);
    cost effect under $10 (`../phase8_estimate/ESTIMATE.md`).
  - **Settled (operator, 2026-12-04): moot.** Phase 8 covers only the 23 PDFs that production has parsed ("Just the
    23"), and none of the 7 is among them.
  - **Answered (operator, same day): no.** The 7 DeepDOC chat documents join Phase 8 (30 documents,
    `../phase8_estimate/scope_30_docs.txt`). If they are parsed before T3b serves their chat slot, they index stub
    TOC/extras content and the T3b re-parse pays their figures again (mid $0.2, high $7.5).
  - **Reversed (operator, 2026-12-05): yes.** The 7 stay in the 30, but are parsed only after T3b serves their
    chat slot: 5 need mimo, and 2 need production VLLM, so those 2 also wait for P-DEPLOY
    (`../phase8_estimate/ESTIMATE.md`).
- **Q-D. Forwarder:**
  - (i) Per paid run: start `chat-cloud-egress` with `CHAT_CLOUD_HOST=openrouter.ai` and stop it after. This needs
    an L28 wording amendment, because L28 names only the TOC chat model (`go_lab_rebase_prompt.md:516-521`).
  - (ii) A standing ingestor route through `answer-chat-egress`: an L14/L28 amendment as U3 made for the api, and
    `chat-cloud-egress` is retired.

  Recommended: (i) for the smoke and Phase 8. (ii) is go-live work, decided with P-DEPLOY.
- **Q-E. Which approval unlocks which paid path.** Each needs its own OK, asked when it is due:
  - the smoke: Q-B;
  - the Phase 8 re-describe run: the cost estimate the operator confirms before it starts
    (`../ENUMERATION.md:299-301`), asked after T3a is deployed and the smoke (or option 2) has run;
  - the enrichment lane's cap raise in cloud mode: with T3b (F6).

  Nothing in this message approves Phase 8 or the cap raise.

**Operator answers (2026-12-04, handover (q) session):** Q-B option 1, Q-D (i), Q-E yes ("Recommendations on 1 and
2, 3 yes"). This approves one paid smoke parse of one fixture of at most 5 figures, a one-off exception to
`feedback_no_live_llm_testing` (the rule itself stands), and the per-run forwarder; it approves neither Phase 8 nor
the cap raise. Q-C is not answered; it is asked with the Phase 8 cost estimate. The L28 amendment text is shown to
the operator before the forwarder starts (`../T3A_DESIGN.md` 3.2).

## 7. Next

1. Ask Q-A to Q-D in one operator message, with Q-E stated as the map of later approvals.
2. Without waiting: the T3a design (L2 config key, the compose diff with L5's mount removal, the key mount, probe
   targets, pins, the CV `user` check), then a sol review of the design.
3. The build, which uses no key and no cloud call.
4. One astra pass on the compose diff before deploy.
5. Nothing calls a paid endpoint without the matching Q-E approval.
