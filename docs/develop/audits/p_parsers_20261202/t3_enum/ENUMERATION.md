# P-PARSERS T3 enumeration: cloud egress for parse (2026-12-04)

This is the enumeration only. No compose, secret, config or container change was made, and no model was called.
Designs come after the operator answers section 6. Sources were read in this session; every line number below was
re-derived on `spike/go-qdrant-rc1` at `8c7033de5`, not copied from `../ENUMERATION.md`'s network section (which
predates the U3, T1 and T2 deploys). Review: `review_sol_r1.md` (APPROVE WITH CHANGES, R1 to R14 applied).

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
| enrichment VLM lane | — | not computed | — | `../ENUMERATION.md`, "Not computed: artifact_enrichment_vlm_model" |

Dataset `46640130`'s `llm_id` is not used: the task's `llm_id` is the tenant's, and the document's own id wins
(`../T2_DESIGN.md:171-176`).

Reading:
- **Image:** 7,960 documents (`../ENUMERATION.md:55`; 7,771 active), one host (`openrouter.ai`), two tenants. One
  image key works if both tenants' OpenRouter rows carry the same key. That is unknown: `../T1_DESIGN.md:971-973`
  names it, and no key was read.
- **Chat:** 19 distinct documents today. 14 need production's VLLM, which the lab cannot reach (U3 README, "Not done
  here": production `vllm:8000` is a P-DEPLOY gap); 5 need mimo on OpenRouter. All 19 are figure-bearing DeepDOC
  documents, so each also needs the image slot (`../T2_DESIGN.md:162`). The other chat ids have no TOC or extras use
  today.

## 3. Items deferred to T3 (sweep of `p_parsers_20261202/`, the ledger, the register and handovers a-h)

| ID | Item | Source | Status |
|---|---|---|---|
| T3-1 | Ingestor joins the forwarder(s): network plus `extra_hosts` | `../ENUMERATION.md:276-282` | open; facts in section 1 |
| T3-2 | T3 is its own unit, one narrow astra pass on the compose diff | `../ENUMERATION.md:302-306` | decided (lead, operator "best practices") |
| T3-3 | Go vs sidecar endpoint rule (T1 F10, NFKC, brackets, `u[]@`) | `../T1_DESIGN.md:1040`, `../T2_DESIGN.md:1116`, `review_t2_r2.md:75-76` | **settled** by T2 U10 (section 1, last bullet). `../ENUMERATION.md:305` still lists it under T3; superseded |
| T3-4 | `profile` and `runtime_model_name` unbounded at admission | `../T2_DESIGN.md:638-641` | **settled** by U10 (`SlotNames`, `chatmodel.go:511`) |
| T3-5 | Cloud-key gap: the API purges a re-parse before the run finds a missing key | `../T1_DESIGN.md:304-310`, `:986-988` | open, operator (Q4) |
| T3-6 | One process-wide key per slot vs the endpoints documents name | `../T1_DESIGN.md:971-973`, `../T2_DESIGN.md:697-701` | open, operator (Q2) |
| T3-7 | Which chat endpoints the lab serves at go-live (T2 §13 Q4) | `../ENUMERATION.md:315` | open, operator (Q1, Q8) |
| T3-8 | LiteLLM literal-IP `base_url` needs the U3-D rewrite or a route | `../ENUMERATION.md:194-195` | U3-D rewrote the three LiteLLM instances to `litellm-gateway` (U3 README). Open only for rows U3-D did not copy |
| T3-9 | Ingestor expect targets in `l14_probes.sh` | `../ENUMERATION.md:199-200`, `:280` | open (design) |
| T3-10 | Call rate: 10 figure workers per parse child × concurrent children | `../T1_DESIGN.md:982-985`, `../T2_DESIGN.md:700` | open (Q6). Live: `concurrent_workers: 5` (`:62`), `canonical_parallel: 2` (`:80`), `canonical_lookahead_slots: 1` (`:81`), `canonical_lookahead_children: 5` (`:82`) |
| T3-11 | No LLM cache in parse mode, cloud included | `../ENUMERATION.md:312` | settled (operator 2026-12-03) |
| T3-11b | Cost of repeated extras calls without a cache | `../T2_DESIGN.md:1444-1446` | open, with T3b (Q8) |
| T3-12 | 80-minute extras deadline (deviation X6) | `../T2_DESIGN.md:1106`, `:1533` | open, with T3b (Q8) |
| T3-13 | Chat request `user` field never sent (deviation X5, RC-396) | `../T2_DESIGN.md:1105`; `production_bug_register.md:7175-7181` | open, operator (Q8) |
| T3-14 | Cloud mode never exercised by any deploy or oracle | `../deploy_t2/README.md:85` | open (Q5: paid smoke) |
| T3-15 | Live config's template source | `../ENUMERATION.md:201-203` | **settled** here (section 1): generated once by `golabinfra`, hand-maintained since; S1 |
| T3-16 | Forwarder and invariant: L28 admits the cloud parse path only per run, through the profile-gated `chat-cloud-egress` | `go_lab_rebase_prompt.md:516-521`; `compose.go-egress.yml:124-169` | open, operator (Q9) |
| T3-17 | W1 follow-up: remove the API's unread `chat-model-api-key` mount | `w0_design_v3.md:143-144` | open; interacts with Q4 |
| T3-18 | Enrichment VLM lane demand | `../ENUMERATION.md` "Not computed" | open; one read-only production count before T3a's design |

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
  - For the image lane at go-live this holds if both tenants' OpenRouter keys are equal. If not, one tenant's
    figures go out under the other's key or fail.
  - For chat it cannot hold: the named chat models span OpenRouter, VLLM, Tongyi-Qianwen and LiteLLM.
  - Memory D6 ("do not add safeguards production does not have") favours per-model keys from the database. That
    is a wire and isolation change in parse mode: the request today refuses a key, so the key would have to come
    from a database read in the child, as in answer mode.
- **F3. The D8 gap and the API chat-key mount.**
  - The comment at `runner.go:636-638` says the API "never mounts" the chat key file. The API does mount it
    (`compose.go-app.yml:125`), but no mode reads it, and W0 v3 lists the mount's removal as an open follow-up.
  - Closing the D8 gap with file keys needs the key file mounted in both containers and a presence check on the
    cloud lanes in `admitResources`. That gives the API mount a reader, which reverses the W1 follow-up.
  - With per-model keys (F2, option b), the check becomes "the resolved row has a key", and no file is mounted in
    the API. Q4 therefore depends on Q2.
  - The guard's reach is every `admitDocuments` path: `AdmitDocuments` (`admit.go:162`), `admitGuarded`
    (`document_reparse.go:85`) and `admitForkReparseAs` (`document_parse.go:389`). The design lists each of them.
- **F4. Most chat demand needs a host the lab cannot reach.** Of the 19 chat documents, 14 need production's VLLM.
  That host decision belongs to P-DEPLOY, not to the egress work.
- **F5. The per-call rate has no limiter.** The children are bounded by `ingestor.concurrent_workers` (5) and the
  look-ahead budget. Each child runs up to 10 figure calls (`../T1_DESIGN.md:982`), on one OpenRouter key. The fork
  has no limiter on this path either.
  - Each figure call goes through the fork's retry layer (`LLM_MAX_RETRIES`, default 5,
    `vision_sidecar/vendor/rag/llm/cv_model.py:137`, `:446`).
  - It also goes through the OpenAI client's retries (`max_retries` 2, on 408/409/429/5xx).
  - Provider requests can therefore exceed figure jobs, and a retried 429 does not show as a failure.
  - OpenRouter's limits for this key are unknown (not looked up; no key read).
- **F6. Phase 8 before T3b means stub content and a second paid run.** With the image lane in cloud and chat on the
  stub, a Phase 8 re-ingest indexes stub output for the 18 TOC documents, the 5 extras documents and every
  enrichment VLM lane. Those documents are also figure-bearing, so their re-parse after T3b re-describes their
  figures and is paid a second time.

## 5. Lead-settled items (no operator decision needed)

- **S1. Template:** regenerate `docker/config_go/service_conf.go-lab.yaml.tmpl` from the live file's structure,
  keeping `golabinfra`'s placeholder contract (`missingkey=error`, `main.go:299-305`). It cannot be deleted, because
  `generate-private` reads it. Separate docs commit; not part of the compose diff.
- **S2. Stale comment** `runner.go:636-638` ("which the API never mounts"): rewritten with whichever unit settles
  Q4 and T3-17.
- **S3. `../ENUMERATION.md:305`:** a note that the endpoint rule went to T2 U10 (T3-3).

## 6. Operator questions (each with the lead's recommended default)

1. **Split T3 into T3a (image egress) and T3b (chat endpoints)?** Recommended: **yes.** T3a gives Phase 8 its figure
   descriptions over one host. T3b waits for the go-live chat endpoint list and production's VLLM decision (F4).
2. **Key source.**
   - (a) One image key file, copied from production's OpenRouter row (as U3-D copied keys), mounted in the
     ingestor.
   - (b) Per-model keys from the lab database, as answer mode does (F2): fork parity, but a wire and isolation
     change in parse mode.

   Recommended: **(a) for T3a**, after a read-only production check that both tenants' OpenRouter rows hold the
   same key (compared by hash, never printed). If they differ, T3a moves to (b). **(b) is the default for T3b.**
3. **A per-lane mode (F1):** add `fork_sidecar.image_model` (`stub`/`cloud`, default `stub`), read only by the image
   branch and its key check, so T3a leaves TOC, extras, enrichment and abstain on the stub. Recommended: **yes.**
4. **The D8 gap (T3-5); depends on Q2.**
   - Under (a): mount the image key file in the API as well, and check its presence in `admitResources` when the
     image lane is cloud, on every path F3 lists. The unread API chat-key mount is then removed (T3-17), since it
     stays without a reader.
   - Under (b): check that the resolved row has a key, and mount nothing in the API.
   - Or accept the gap: a missing key fails a re-parse after its purge, and the document re-parses once the key is
     there.

   Recommended: **close it**, in the form that matches Q2.
5. **Paid verification.** Cloud mode has never run (T3-14). Recommended: one cloud smoke after the T3a deploy, on a
   throwaway lab dataset with one figure-bearing fixture, compared with the stub oracle's shape (not its text).
   - The cap counts provider requests, not figure jobs: at most 5 figures, and at most 30 requests with the
     retries of F5.
   - The forwarder's connection log is the count's source.
   - The lead states the price, read from OpenRouter's model page, before the run (not looked up yet).
6. **Rate (F5):** keep the fork's behaviour (no limiter) and the live concurrency for T3a, and size Phase 8's
   concurrency before the paid run. Recommended: **yes**; a limiter is a lab addition the fork lacks (D6). The 429
   and retry count is read from the sidecar's figure-call log lines of the smoke (the design names the exact lines).
7. **Phase 8 and the chat documents (F6).**
   - (i) Exclude the 19 chat documents, and the enrichment-lane documents, from Phase 8 until T3b.
   - (ii) Accept stub content, and re-parse them after T3b, paying for their figures twice.
   - (iii) Do T3b before Phase 8.

   Recommended: **(i)**. They are 19 of about 7,800 documents. The enrichment count (T3-18) comes first.
8. **T3b scope and timing.** Recommended: after Phase 8's image run, together with P-DEPLOY's decision on production
   VLLM reach. It carries the endpoint list (T3-7), per-model keys, the extras cost without a cache (T3-11b), the
   80-minute bound (T3-12) and RC-396's `user` field. For RC-396 the default is to follow the fork: its LiteLLM chat
   path sends `user` from the task's `user_id` (`../T2_DESIGN.md:1105`), so T3b carries the value on the wire with a
   golden. Whether the fork's image (CV) path sends `user` as well was not checked; the T3a design checks it.
9. **Forwarder and invariant (T3-16).** L28 admits cloud parse calls only per run, through `chat-cloud-egress`.
   - (i) Keep L28: start `chat-cloud-egress` with `CHAT_CLOUD_HOST=openrouter.ai` for each paid run (the smoke, then
     Phase 8), and stop it after.
   - (ii) Amend L14/L28 for a standing ingestor route through `answer-chat-egress`, as U3 did for the api, and
     retire `chat-cloud-egress` and its runbook.

   Recommended: **(i) for T3a**, because both paid runs are bounded and explicit. (ii) is go-live work, decided with
   P-DEPLOY.

## 7. Next

On the answers:
1. One read-only production count for T3-18, and the key-hash check of Q2.
2. The T3a design: the conf key, the compose diff, the key mount, the guard's writer list, probe targets, pins, and
   the L28 path of Q9.
3. A sol review of the design, then the build.
4. One astra pass on the compose diff before deploy.

Nothing in T3a calls a paid endpoint before Q5's OK.
