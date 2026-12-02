# P-XLANG enumeration (2026-12-01, lead; sol r1 and r2 REVISE, both applied, review cap reached: `review_r1.md`, `review_r2.md`)

Package (triage `facts.md:55`, readiness WP4 subset): lift the `cross_languages` refusal for fork chat, and https
egress for api.x.ai, router.huggingface.co and DashScope. Class-B entry riding along: RC-139. Base: the current
`v1.0.0`-based tree (operator 2026-12-01, "we merge only on releases"). The delta report scores the package
upstream-quiet in the files it edits (`upstream_delta_20261201/REPORT.md:57,63`).

## Hard facts (verified this session)

- Runtime: api, ingestor and admin run Go `27e0bc2b`. `vision_sidecar/` is bind-mounted live into the lab app
  containers, so vendor edits happen in a worktree and reach the lab only by merge plus a container recreate.
  A `manifest.json` change needs api, ingestor and admin recreated.
- Go tests run through `bash build.sh --test <pkg>` only. Sidecar checks: named-file host pytest (never the whole
  directory), `python3 -B vision_sidecar/vendor_tool.py verify`, and pyright with `pyrightconfig.lab.json`.
- No paid model calls in tests. Lab end-to-end turns go through the chat stub's script mode
  (memory `reference_lab_stub_answer_turns.md`).
- `/home/jo/rf/config_go/service_conf.go-lab.yaml` is outside git. A change to it is recorded in the ledger.

## Census facts (production, read-only SELECTs under `timeout 60`, 2026-12-01)

Queries: `queries/xl_q.py` … `xl_q7.py` (`xl_q2.py` failed on an int id and was superseded by `xl_q3`-`xl_q5`), through `docker exec -i ragflow_test python3` with a READ ONLY session.

### Dialogs with `cross_languages` set

There are 7 rows; 6 have status 1. None sets `keyword` or `reasoning`, so after the lift those refusals still do
not fire for them.

| dialog | name | chat model → instance base_url | conv 90d / all |
|---|---|---|---|
| `9f3f7f84` | music | deepseek-V4-Pro@LLM → `http://192.168.178.70:4000/v1` (LAN) | 9 / 29 |
| `eae1f4a2` | psychology | qwen3-vl-235b@def → `https://openrouter.ai/api/v1` | 13 / 13 |
| `8d737d04` | Tarot | deepseek-V4-Pro@LLM → LAN `:4000` | 0 / 4 |
| `d2fc809a` | music (personal copy) | deepseek-V4-Pro@LLM → LAN `:4000` | 0 / 0 |
| `5d68309a` | History | Qwen3-14B-AWQ@vllm-8000 → `http://vllm:8000/v1` | 0 / 3 |
| `eb9fe09a` | astro (0 kbs) | Qwen3-8B-FP8@vllm-8000 → `http://vllm:8000/v1` | 0 / 2 |
| `1c384c46` | music copy, status 0 | LAN `:4000` | 0 / 0 |

- The translation call uses `dialog.llm_id` (`generator.py:1282-1299`, called at `dialog_service.py:1529`). None of
  these dialogs uses x.ai, the HF router or DashScope.
- **So the lift does not depend on the new egress (U3)**, but it does depend on the scheme change U1b. Under the current lab egress, only psychology's model
  (OpenRouter) is reachable. The LAN LiteLLM (`192.168.178.70:4000`) and production `vllm:8000` are not.
- **Gap for the operator, not in P-XLANG:** music, the most used of these dialogs, runs on the LAN LiteLLM. Go-live
  reach to it, and to `vllm:8000`, is a deployment-topology item (P-DEPLOY).

### The three https hosts

- **api.x.ai:** instance `api-x-ai`, models grok-3-beta (chat) and grok-2-vision-1212 (`model_type` 8, image2text).
  Two dialogs use them: `00722482` "default" (grok-3-beta, 1 kb) and `ab668b12` "Grok Vision" (1 kb). Neither has a
  conversation in 90 days (3 and 1 in total). Two tenants carry a malformed `grok-3-beta''@default@BAAI` `llm_id`.
- **router.huggingface.co:** model Qwen2.5-VL-72B-Instruct:ovhcloud (image2text).
- **dashscope-intl.aliyuncs.com** (`/compatible-mode/v1`): model qwen-plus (image2text).
- Neither the HF router nor DashScope is referenced by any dialog, tenant, `user_tenant` or `knowledgebase` row
  (full-row scan for the model and instance names). They are registered models with no consumer today.
- **The https scheme check misses the `"vision"` type (sol r1 F1, verified).**
  - `HTTPS_MODEL_TYPES = ("chat", "image2text")` (`canonical_answer.py:52`) gates every model construction
    (`:213-221`).
  - A `tenant_model` bitmask with bit 8 reads as the human type `"vision"` (`constants.py:96,106`;
    `resolve_model_type`, `tenant_model_service.py:795-813`).
  - The answer path resolves `LLMType.VISION`, so the config carries `model_type` `"vision"` and is admitted on http
    only, at these sites:
    - the dialog model without the chat bit: `dialog_service.py:511-523` and `:1287-1299`; this is grok-2-vision,
      dialog `ab668b12`;
    - the translation call whenever `"vision"` is among the types, even beside `"chat"`: `generator.py:1291-1292`;
    - `generator.py:1047`, which only `agent_with_tools.py:293` reaches, with `chat_mdl` set, so it is not on the
      answer path.
  - Grounding resolves IMAGE2TEXT (`vision_pipeline.py:5922,5957`) and is unaffected.
  - Production psychology's model `2c389cc2` (qwen3-vl over OpenRouter https) has bitmask 9 (`xl_q4.py`). So its
    first translated turn would end in `FailBoundary` without a sidecar change. U1 therefore includes U1b below.

## Unit U1: lift the fork-chat `cross_languages` refusal

- **Job:** a fork chat whose `prompt_config.cross_languages` is non-empty is served instead of refused.
- **Input:** the current tree.
- **Output:** the Go diff and pins.
- **Failure state:** if any listed site cannot be changed as stated, U1 stops and reports. It is not partially lifted.

### Go sites

1. `internal/service/chat_fork.go:392-394`: delete the refusal.
2. `internal/forkanswer/laberror.go:86,112`: the alias `RefuseCrossLanguages` and its message. After the deletion,
   check its readers (`codegraph callers`, Serena `find_referencing_symbols`). If only the table test reads it,
   delete it and the `laberror_test.go:38` entry. The route keeps its own constant.
3. `internal/service/chat_fork_test.go:555`: flip the case to served. Add a cell where `cross_languages` and `keyword`
   are both set, which must still refuse with `RefuseKeyword` (order pin).
4. `internal/service/chat_fork.go:325-329`: the `forkRefusals` doc names W0 §6. Record the change there and in the
   rebase prompt's chat refusal list, `go_lab_rebase_prompt.md:2651` only. Lines `:3124` and `:3128` describe the
   retrieval adapter's list, which keeps the refusal (sol r1 F5).

### U1b: admit https for the `"vision"` model type (sidecar, not vendor)

1. Add `"vision"` to `HTTPS_MODEL_TYPES` (`vision_sidecar/canonical_answer.py:52`). The host:port allow list still
   applies to every type unchanged. The guard narrows nothing, so it has no new writer to fail.
2. **The guard's reach:** every model construction in the answer worker (`install_endpoint_check`, `:236-246`).
   - It admits https for every answer-worker construction whose config carries `model_type` `"vision"`. The four
     sites listed under census facts are the known resolution sites. `vision_retrieval` stays http-only
     (`test_canonical_answer.py:613,650`).
   - No other model type changes.
   - The query and probe workers' own endpoint checks are separate and unchanged. Before the edit, confirm with
     `codegraph callers model_endpoint` that this is the only caller.
3. **Pin:** a cell in `test_canonical_answer.py` `EndpointCheckTests`. An allow-listed `https` host with `model_type`
   `"vision"` is admitted; the same host off the list is denied.
   - **Mutation check:** drop `"vision"` and the cell fails.
4. Update the comment at `canonical_answer.py:51` and the ANSWER.md endpoint text, if it names the types.

### Not changed, with evidence

- **The fork retrieval route's refusal** (`internal/forkquery/route/route.go:630-631`, "needs a chat model
  (Gate Q3)"). It applies to `POST /api/v1/retrieval` and the chunk/dataset search bodies, not to chat. Census:
  `/retrieval` and the search routes are not in census use (`register_triage_20261201/facts.md:40-44`). The answer
  worker translates in `dialog_service` and calls the vendored retriever itself (`dialog_service.py:1636`). The
  gateway carries vectors and filters, never question text or `cross_languages` (no hit in `canonical_answer.py` or `canonical_query.py`), so this refusal is not
  on the chat path.
- **Upstream Go `CrossLanguages`** (`internal/service/generator.go:120`) serves non-fork chats. Not touched.

### Vendored behaviour that becomes reachable

This is the fork's own behaviour; no edit except RC-139 (U2).

- `dialog_service.py:1522-1529`: `pre_translation_question` is kept, then `cross_languages()` is called under
  `call_kind("query.translate")`.
- `dialog_service.py:1168` / `:1916`: the follow-up retrieval retry is off when cross_languages is on.
- `dialog_service.py:1664-1669`: the no-hit raw-history fallback retrieves with the untranslated
  `" ".join(raw_questions)`. It runs when cross_languages is on, `refine_multiturn` is on, there is more than one
  user question and the expanded query differs from the primary one (`:1670`) (sol r1 F3, r2 R2-5).
- `dialog_service.py:3423`: the delivery render uses `pre_translation_question`, so the answer is written for the
  question as asked (A1 row 45, inventory row 44, question-language rule).
- `generator.py:1302-1304`: an `**ERROR**` reply falls back to the original query. An exception is not caught there. For
  example, `SideEffectDenied("model_endpoint")` for a model not on the allow list becomes a boundary terminal
  (`canonical_answer.py:399-400`). The client sees `FailBoundary`, and `model_endpoint` appears only in the api's
  Warn log (`chat_fork_stream.go:216-219`). The question row is already written (`chat_fork.go:227`).
- **Timing:** translation is one extra chat call before the first answer token. It runs under the fork's own
  silence clock (`chat_fork_stream.go:20-22,92-97`; keepalive in every silence, inv-199a), so no Go change is needed.

### Pins

The lab cases run end to end through the stub, on a throwaway stub-bound fork dialog with cross_languages
`["German"]`.

| cell | input | expected | where |
|---|---|---|---|
| P1 | cross_languages `["German"]`, no other trigger | served (forkRefusals nil) | Go unit, chat_fork_test |
| P2 | cross_languages + keyword | RefuseKeyword | Go unit |
| P3 | cross_languages `[]` | served (existing row 556) | Go unit |
| P4 | stub-bound dialog, cross_languages `["German", "English"]`; the stub matches the translate request by `contains` `"A streamlined multilingual translator"` (only in `cross_languages_sys_prompt.md`; never `**Output:**`/`**Input:**`, which other prompts share) and replies `"<de text>===<en text>"` (no spaces: `generator.py:1306` does not strip the pieces) | (a) the transcript holds the translate request; (b) a later model request carries the joined translation `"<de text>\n<en text>"`, in a grounding prompt (`dialog_service.py:2422,2549,2737`) or the faithfulness check (`:3931`), because `question_text` is rendered there; (c) the answer request carries the original question | lab e2e (stub), mandatory |
| P5 | the stub replies `**ERROR**` to the translate request (same `contains`) | the turn is served, and a grounding or faithfulness request carries the original question. The answer request carries it in every case, so it proves nothing here (r2 R2-2) | lab e2e (stub), unconditional |
| P6 | the dialog's model row has the vision bit (bitmask 9, as the stub row `1cf6ecad` already has) and an https base_url | the translation's model construction passes the endpoint check | the U1b sidecar cell; the lab stub is http, so it cannot show this |

The throwaway dialog runs the grounding path, as `966f337e` does (`llm_id` and `vision_grounding_id` on the stub), so
(b) is observable there. With the stub's plain-text grounding reply, only the grounding-failure path runs. So P4(c)
does not exercise the `:3423` delivery render; that render is covered by U2's unit pin (r2 R2-1).

The gateway carries vectors and filters, never question text, so a multi-line question has no boundary to cross
(sol r1 F2).

`cross_languages` input shapes:

| shape | pinned by |
|---|---|
| absent or null | existing served cases |
| `[]` | P3 |
| one language | P1 |
| several | P4 |
| non-list truthy | not pinned: the fork's validation (`validation_utils.py:1221,1255`) makes it a list on save, and Go reads `pyTruthy` only |

**Mutation checks:**
- Restore the refusal: P1 and P4 fail.
- Swap the keyword and cross_languages order: P2 fails.
- Drop `"vision"` from `HTTPS_MODEL_TYPES`: P6 fails.

## Unit U2: RC-139, the budget render and the delivery render see the same question

The unit fixes this in the lab vendor. The production fork is the prod session's; it gets the register lab line by
message.

- **Job:** the evidence-budget render uses the same question string as the delivery render.
- **Input:** the vendor tree at `vision_sidecar/vendor/api/db/services/dialog_service.py`, which is byte-identical to
  production at these lines (production `9bb626445`: `:1526`, `:3423`).
- **Output:** the vendor edit, manifest and golden digests, a sidecar pin, the rebase prompt line and the register
  lab line.
- **Effect (sol r1 F4, verified):** in this tree `evidence_token_budget` (`:2695`, `:2933`) is read only by the log
  at `:2852-2861`. Stage-2 packing (`_render_grounded`, `_window_cost`, `:3420-3450`) measures the real delivery
  prompt. So RC-139 changes a logged diagnostic value, not what is packed or sent. It is a correctness fix of the
  diagnostic, and it rides with U1 because U1 makes it reachable. It is not a deploy gate.
- **Failure state:** if `vendor_tool.py verify` or a digest golden cannot be brought green, revert U2 alone. U1 then
  deploys without it, and the register line records that RC-139 is open in the lab.

### The site

- The budget render, `dialog_service.py:2923-2931`, passes `question=question_text` to the answer template.
- The delivery render, `:3421-3429`, passes `question=pre_translation_question or question_text`.
- `question_text` (`:1816`) is the translated question, plus keywords when `keyword` is on (`:1532-1534`).
- `pre_translation_question` (`:1526`) is neither.
- **Fix:** the budget render takes the delivery expression. Only the cross_languages half is reachable in the lab,
  because keyword stays refused.

### Observed, not in scope

The budget render passes `domain_context=""` and the delivery render passes `answer_guidance["domain_context"]`.
This is not a defect. The budget-site comment (`:2915-2919`) renders the template with empty evidence and domain on
purpose, the value is a logged diagnostic only, and delivery packing (`_render_grounded`, `_window_cost`,
`:3420-3450`) measures the real prompt, `domain_context` included (sol r1 F4, r2 R2-5).

### Pin

The test is a sidecar unit test in the vendor's test location for `dialog_service`, named in the manifest's test
list (`manifest.json:18,291-294`). With cross_languages on and a translated `question_text`, the budget render's
question equals the delivery render's. The pin asserts the render input (the question string), not a packing
outcome. **Mutation check:** revert the one line and the pin fails.

### The vendor protocol

1. `vendor_tool.py verify`, and the two golden digests (memory `reference_lab_vendor_digests_and_vision_smoke.md`).
2. The rebase prompt line.
3. The register RC-139 lab line, written by this session as the only writer.
4. A SendMessage to the prod session naming the fix.

## Unit U3: https egress for api.x.ai, router.huggingface.co and dashscope-intl.aliyuncs.com

- **Job:** the api's answer workers can reach the three hosts under their real names, each through a
  single-destination TLS-preserving forwarder, following the L14 Q2/Q3 amendment pattern
  (`go_lab_rebase_prompt.md:657-680`).
- **Input:** `docker/compose.go-egress.yml`, `docker/compose.go-app.yml`, the lab conf and the rebase prompt L14.
- **Output:** compose and conf changes, an L14 amendment, and the probe log.
- **Failure state, two triggers (sol r1 F6):**
  - a non-admitted destination is reachable;
  - an admitted host fails its positive probe (DNS mapping, TCP or the TLS handshake).
- **Rollback for either trigger:** stop the forwarders, remove the api's network attachments and `extra_hosts`, revert
  `fork_sidecar.answer.endpoints`, then recreate the api and report.

### Places each host must appear

1. **A forwarder service** in `compose.go-egress.yml`, a copy of `answer-chat-egress`: `EGRESS_TARGET <host>:443`,
   `:443` listen, the same hardening, and a static address.
   - **Address:** one new internal /29 per host, keeping "each internal network holds one forwarder"
     (`compose.go-egress.yml:41-42`). The reviewer agreed: it also keeps the forwarders from reaching each other.
     The compose files use only `.0`, `.8` and `.16`. Candidates are 172.31.250.24/29, .32/29 and .40/29, checked
     with `docker network inspect` before use.
2. **Network definitions** in `compose.go-egress.yml` (pattern `:41-57`): per host, an internal network with IPAM
   for the /29, and its own uplink bridge.
3. **The api side** in `compose.go-app.yml` (pattern `:45-63` and `:75-84`):
   - top-level `external` declarations of the three internal networks;
   - the api's `networks` entries;
   - `extra_hosts` `<host>:<static ip>`.
   - The ingestor joins none of them, so parse-time use of these models is P-PARSERS'.
   - **Reach note (sol r1 F7):** `extra_hosts` applies to the whole api container, and to admin through the shared
     namespace. Once key rows exist, upstream Go paths (KB-less chat, the OpenAI route, related questions) can call
     these paid hosts directly, not only the answer workers. The L14 amendment states this, as the Q2/Q3 text does for
     OpenRouter (`go_lab_rebase_prompt.md:671-674`).
4. **`fork_sidecar.answer.endpoints`** in the lab conf: add `api.x.ai:443`, `router.huggingface.co:443` and
   `dashscope-intl.aliyuncs.com:443`. That is the worker's allow list, built at `internal/server/api/fork_answer.go:67`.
5. **Keys:** only the lab `tenant_model_instance.api_key` rows of copied instances. The answer workers read the DB
   row, so no secrets file is needed.
   - This is operator data: the lead does not copy production keys without an explicit OK.
   - Without a key the forwarders are reachable but unused.
6. **L14 amendment and probes:** the probe script
   (`audits/vision_critical_path_20261018/w1/l14_probes.sh:28-36`) hardcodes its expect and block lists, so a rerun as
   it stands passes with the forwarders missing (sol r1 F6). Extend it:
   - **expect** the three hosts on `:443` from the api;
   - **block** them on `:80`, and block the named port set below on each new forwarder IP (amendment r1 R3);
   - **from the ingestor**, block the three hosts and the new forwarder IPs on `:443`;
   - **a gating TLS handshake per host** through its forwarder IP: SNI set to the host name, certificate verified, no
     request body. `egress_probe.py` is TCP connect only, and a forwarder that accepts locally passes `--expect`
     even when its upstream TLS fails (r2 R2-3);
   - keep the declared sshd exception and the existing set.
   - Run it before the change (the new expect lines fail, which shows the probe bites) and after it (all pass).

### Reach and verification

- **Reach today:** x.ai has two dialogs with no conversation in 90 days. HF router and DashScope have no consumer.
- **Verification is a TLS handshake probe only** (SNI and certificate match through the forwarder, no request
  body). A paid completion needs the operator's OK (memory `feedback_no_live_llm_testing.md`).

**Review:** astra, one narrow pass on the compose and allow-list diff (readiness plan WP4 review column).

### U3 amendment: operator answers 2026-12-02

- **Q1:** "yes". The keys are copied into the lab instance rows.
  - Q1 covered the x.ai, HF and DashScope keys. The LAN LiteLLM instances' key was a separate question (amendment r1
    R1). The operator answered it on 2026-12-02: "Copy the LiteLLM key". All six instances keep their prod key.
- **Q2:** "make my LiteLLM gateway reachable". The LAN LiteLLM `192.168.178.70:4000` becomes a fourth U3 destination.
  - The answer does not cover production `vllm:8000` (History and astro). It stays a P-DEPLOY gap, recorded in the
    handover. It is not built here.

Facts, verified 2026-12-02:
- `queries/xl_q8.py` is a read-only prod query; its output is `xl_q8.out`, with key lengths only.
- The LiteLLM gateway is a separate LAN machine (this host is `.30`/`.122`). The host reaches `:4000`, and
  `GET /health/liveliness` and `/health/readiness` answer 200 with no key.
- The subnets `172.31.250.24/29`, `.32/29`, `.40/29` and `.48/29` are unused by every Docker network.
- The lab `tenant_model_instance` and `tenant_model` tables match production column for column. Each has only a
  primary key as its unique index, and no prod model id below exists in the lab.

The lab tenant is `18ae692a` (the TCM copy; its OpenAI-API-Compatible provider is `290ba289` in both prod and lab).
Its prod instances behind the four destinations are:

| destination | prod instance (name) | models (`model_type`) |
|---|---|---|
| api.x.ai | `0e8dbf42` (`api-x-ai`) | grok-2-vision-1212 (8), grok-3-beta (1), and their `___OpenAI-API` twins |
| router.huggingface.co | `0e890ac4` (`router-huggingface-co`) | Qwen/Qwen2.5-VL-72B-Instruct:ovhcloud (8), and its `___OpenAI-API` twin |
| dashscope-intl.aliyuncs.com | `23c67032` (`default-e7ce1b2f`) | qwen-plus___OpenAI-API (8) |
| LAN LiteLLM | `9fd4bfca` (`LLM`), `34c02f7c` (`LLM-graph`), `e687ed42` (`LLM-graphrag`) | 18, 1 and 5 models, among them deepseek-V4-Pro (9) |

#### U3-N: the network part (places 1-4 and 6 above, one more destination)

- **Forwarders** (static addresses, one /29 each):

  | forwarder | static IP | /29 | listens on | target |
  |---|---|---|---|---|
  | answer-xai-egress | 172.31.250.26 | `.24/29` | `:443` | `api.x.ai:443` |
  | answer-hf-egress | 172.31.250.34 | `.32/29` | `:443` | `router.huggingface.co:443` |
  | answer-dashscope-egress | 172.31.250.42 | `.40/29` | `:443` | `dashscope-intl.aliyuncs.com:443` |
  | answer-litellm-egress | 172.31.250.50 | `.48/29` | `:4000` | `192.168.178.70:4000` |

  - Each forwarder has its own uplink bridge.
  - The LiteLLM uplink reaches the LAN through the host's NAT, as every Docker bridge does.
- **LiteLLM naming:**
  - The prod `base_url` is the IP literal `http://192.168.178.70:4000/v1`. `extra_hosts` cannot remap an IP literal,
    and putting the api on a route to the LAN would break L14's rule of one destination per network.
  - So the lab rows of the three LAN instances take `base_url` `http://litellm-gateway:4000/v1`. The api gets
    `extra_hosts` `litellm-gateway:172.31.250.50`.
  - This is a lab-only data difference. A fresh go-live deployment sets its own `base_url` (P-DEPLOY).
  - The traffic is plain http, as in production. `model_endpoint` admits http for every model type.
- **The allow list `fork_sidecar.answer.endpoints`** gains four entries: `api.x.ai:443`, `router.huggingface.co:443`,
  `dashscope-intl.aliyuncs.com:443` and `litellm-gateway:4000`.
- **Allow entry and mapping land together (amendment r1 R2).** An answer worker resolves every allow-list host when it
  starts (`allow_endpoint`, `vision_sidecar/canonical_bootstrap.py:104-112`), with no catch. A conf entry whose name
  has no `extra_hosts` mapping raises a resolver error, so no answer worker starts and every fork chat is down.
  - The conf entries and the api's `extra_hosts` lines ship in the same api recreate.
  - Every rollback removes a destination's conf entry and its `extra_hosts` line together, in one api recreate.
  - **Readiness check after every U3 api recreate (amendment r2):** the probes are TCP and TLS only and would not show a
    mismatch between mapping and conf. After the recreate:
    - the api log shows `canonical-answer: ready` for the answer workers (`canonical_answer.py:1052`);
    - one P4 stub turn on the throwaway chat `p-xlang-e2e-stub-throwaway` succeeds (`e2e/e2e_xlang.py`; stub model,
      no paid call).
    - Either check failing is the U3-N failure state.
- **Reach note:**
  - `extra_hosts` and the networks cover the whole api container, and admin through the shared namespace. Once the
    keys exist, upstream Go paths can also call these hosts.
  - LiteLLM forwards to paid upstreams (deepseek, gemini and others). The L14 amendment states this, alongside the x.ai,
    HF and DashScope hosts.
- **L14 text (amendment r1 R6).** The Q2/Q3 sentence "the lab model instances keep production's base_urls"
  (`go_lab_rebase_prompt.md:668-669`) gets one stated exception: the three LiteLLM instances take
  `http://litellm-gateway:4000/v1`, because production's `base_url` is an IP literal that `extra_hosts` cannot remap.
- **Probes** (the extended `l14_probes.sh`, place 6). Every probe runs inside a named container:
  `ragflow-go-app-api-1` (the api, and admin through the shared namespace) or `ragflow-go-app-ingestor-1`, never on
  the host (amendment r1 R5, r2).
  - **Named port set (amendment r1 R3, r2).** "Every other port" cannot be probed: one argv entry per target would be
    about 262k arguments. `golabegress` listens on one port only (`tools/golabegress/main.go:25-40`). On each forwarder
    IP the script blocks the set 22, 53, 80, 443, 3306, 4000, 6333, 6379, 8000, 8001, 8080, 9000, 9380 and 18080, minus
    the forwarder's own listen port. That set is the union of the ports the probe script and the lab topology already
    use.
  - **From the api:**
    - expect `api.x.ai:443`, `router.huggingface.co:443`, `dashscope-intl.aliyuncs.com:443` and `litellm-gateway:4000`;
    - block the three https hosts on `:80`;
    - block the named port set on `.26`, `.34`, `.42` and `.50`;
    - block `192.168.178.70:4000` directly.
  - **From the ingestor:** block the three https hosts on `:443`, `litellm-gateway:4000`, `192.168.178.70:4000`, and
    each forwarder IP on its listen port.
  - **Further block lines, from both the api and the ingestor (amendment r1 R4):**
    - each forwarder's uplink-side address, read at run time with `docker inspect` on its uplink network, on its listen
      port and on `:22` and `:80`;
    - each https host's real IPv4 addresses, resolved on the host at run time (`getent ahostsv4`), on `:443`. From the
      api the host name maps to the forwarder, so only the literal address shows whether a direct route exists;
    - other LAN hosts: `192.168.178.70` on `:22` and `:80`, and the LAN gateway (read with `ip route` on the host) on
      `:80` and `:443`.
  - **Gating checks**, run by `docker exec` inside `ragflow-go-app-api-1` (amendment r1 R5):
    - per https host: a TLS handshake to its forwarder IP with SNI set to the host name and a verified certificate,
      sending no request body;
    - LiteLLM: an HTTP `GET /health/liveliness` to `litellm-gateway:4000` that answers 200. It sends no key and makes no
      model call.
  - **Two discovery modes (amendment r2).** The uplink networks and the forwarders do not exist before the change.
    - `--before`: uplink discovery is skipped, and the script logs that it skipped it. The `getent` and gateway
      discovery still run. Only the expect lines and the gating checks must fail; every block line must pass.
    - The default mode, after the change: the four uplink-side addresses, a non-empty `getent ahostsv4` result for each
      https host, and the LAN gateway are all required. Any of them empty or failing ends the run with
      `result=FAIL (discovery)`, as the existing discovery steps do (`l14_probes.sh:12-20`). A block line is never
      dropped because its address is missing.
  - The `--before` run comes before the change (the expect lines and the gating checks fail). The default run comes
    after it (all pass).
- **Failure state and rollback:** as for U3 above, per forwarder. A failed LiteLLM probe rolls back only the LiteLLM
  forwarder, its mapping and its allow-list entry, together (R2).
  - **Data with a network rollback (amendment r1 R7, r2).** If a destination's network part is rolled back after U3-D,
    its data goes in the same step. A row left active would point at an unreachable destination, and the answer path
    would fail closed on it (`canonical_answer.py:221`).
    - First, the rollback lists every lab dialog, KB and canvas that refers to that destination's models, and reports
      them. An operator may have repointed a chat at them since the copy.
    - Then one lab transaction deletes the `tenant_model` rows by the copied instances' `instance_id`, which also
      catches models added later through the Go model service, and then the copied instance rows by id. The copied ids
      are recorded in `queries/xl_q8.out`.
    - The lab returns to its state before U3 for that destination, except for the dialogs the report lists.

#### U3-D: the data part (place 5)

- **Job:** copy the six prod instances above and their `tenant_model` rows into the lab, keeping the ids:
  - instance fields: `instance_name`, `provider_id` `290ba289`, `api_key`, `status` and `extra`, with the LAN
    `base_url` rewritten as above;
  - model fields: `model_name`, `provider_id`, `instance_id`, `model_type`, `status` and `extra`;
  - on both tables, the `BaseModel` timestamps `create_time`, `create_date`, `update_time` and `update_date`, copied
    as production holds them (amendment r1 R9).
- **Input:** a read-only prod SELECT, run inside `ragflow_test`. It writes one JSON file into the scratchpad, with
  mode 600, and prints nothing.
- **Output:**
  - one lab transaction that inserts the 6 instance rows and their model rows;
  - a `mysqldump` backup of both lab tables taken first;
  - a count check (inserted rows equal the prod rows read; no other lab row changed, compared by a checksum of the
    non-inserted rows);
  - the JSON file is deleted afterwards.
  - Key material is never printed, logged or committed. The audit records key lengths only.
- **Failure state:** an insert error or a count mismatch rolls the transaction back. The backup restores both tables.
- **Writers reached (amendment r2):** there is no automatic writer, and the lab tenant has no `tenant_llm` rows. Once the
  rows exist, the Go model service API writes them: `AddModel` (`model_service.go:3099`), and the instance update,
  which adds models and updates them (`model_service.go:2488-2495`).
- **Readers reached (amendment r1 R8).** Each reads the instance's `extra.base_url`, so the LiteLLM rewrite holds for all
  of them:
  - Go agent credentials: `internal/agent/component/llm_credentials.go:155-163` and `:316-329`;
  - Go fork query models: `internal/forkquery/route/models.go:154`;
  - Go ingestion fork run: `internal/ingestion/forkrun/chatmodel.go:280` and `visionmodel.go:110`;
  - Go ingestion dispatch: `internal/ingestion/component/dispatch_model.go:290` and `:355`;
  - Go model service: `internal/service/model_service.go:393`, `:1213`, `:1311` (`CheckConnection` on a saved
    instance) and `:1804`;
  - Go `ModelFactory`: `internal/service/model_factory.go:891`, reached from KB-less chat (`chat_pipeline.go:1564`);
  - the sidecar `TenantLLMService` and the answer workers.
- No lab dialog, KB, `user_tenant` or canvas row refers to the copied ids or names (sol r1, verified). No lab dialog is
  changed:
  - The lab chats keep `lab-chat-stub` and the OpenRouter model, so no turn calls a paid host until someone points a
    chat at these models.
  - Pointing music, Tarot or History at them is operator data work, outside this unit.
- **Order:** U3-N first, then U3-D, so no key row exists while its destination is unprobed.
- **Verification:** the network probes above, plus one lab Go read that lists the tenant's models and shows the new
  models (no model call). No completion is run; a paid call needs a separate operator OK.

## Order, worktree and deploy

1. **Worktree:** `/home/jo/rf/ragflow_go-xlang`, branch `lab/p-xlang` from `9e8bffacc`, then `codegraph init`.
   One implementer builds U1, U1b and U2. U3 has disjoint files (compose, conf and the L14 prose) and is done by the lead,
   or by a second worktree after U1+U2.
2. **Deploy:** one new lab binary carries U1 and RC-157 (merged, not yet deployed; handover c item 2).
   - **U1b ships in the same api recreate as the U1 binary, never after it (r2 R2-4).** `canonical_answer.py` is
     bind-mounted live, is not in the manifest, and is loaded once when an answer worker starts. If the U1 binary goes
     live without U1b, psychology's first translated turn fails.
   - Merge U1b and U2 into the main checkout only after the preflight.
   - The U2 vendor change needs api, ingestor and admin recreated. If U2 is reverted, the api recreate is still
     needed for U1b.
   - **Preflight:** no RUNNING ingestion task and no running `artifact_enrichment` task rows.
   - **After the deploy:** smoke one retrieval per test dataset, scan the logs for `byte drift|traceback|panic`, run
     P4 (and P5), and run RC-157's runtime-path check.
3. **Rebase debt for WP17:** none expected for U1 and U2 (upstream-quiet files). U3 touches `compose.go-*.yml`, which
   P-RFCHAT and P-DEPLOY also edit; there is no upstream change to them.

## Open questions for the operator (asked after review, not blocking U1/U2)

- **Q1:** copy the x.ai key (and the HF and DashScope keys) into lab instance rows, yes or no? Or build the
  forwarders without keys? With keys, the whole api (upstream Go paths included) can reach these paid hosts.
- **Q2:** the music, Tarot and History dialogs' models (LAN LiteLLM and production `vllm:8000`) are outside the
  P-XLANG egress list. Record them as a P-DEPLOY item?
