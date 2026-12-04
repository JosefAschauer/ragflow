# P-PARSERS T3a design: image egress (figure descriptions in cloud mode)

Inputs: `t3_enum/ENUMERATION.md` (sol r1 + r2 applied; lead decisions L1-L6 in section 6.1, operator questions in
6.2). Date 2026-12-04. Lab only; production is read, never changed.

## 0. Hard facts (verified in this session)

- **Key.** The lab file `/home/jo/rf/config_go/secrets/chat-model-api-key` (73 bytes, `640 jo:jo`) holds the
  same key as both production image rows `2c387eae` and `d04c6b8c` (hash probe, `t3_enum/t3_probe/qa_probe.py`;
  ENUMERATION 6.2, Q-A dropped). No production read is needed for T3a.
- **Container user.** `x-app` runs as `user: "0:1000"` with `cap_drop: [ALL]` (`compose.go-app.yml:16-17`), so
  root has no `CAP_DAC_OVERRIDE`: a secret is readable only through its group bit (gid 1000 = `jo`). A key file
  must be `640 jo:jo`, like its siblings; `600` would be unreadable in the container.
- **Sidecar side needs no change.** Each slot carries its own `mode`. `image_model_key(config["mode"])` reads
  `IMAGE_KEY_FILE` only in cloud mode (`vision_sidecar/canonical_index.py:727-737`), `chat_model_key` reads
  `CHAT_KEY_FILE` only for a cloud chat slot (`:649-653`), and nothing compares the two slots' modes
  (`canonical_index.py`, `canonical.py`). Parse mode's audit hook admits the image key path
  (`canonical_bootstrap.py:82`, `:365`).
- **No figure cache.** The figure path `picture.vision_llm_chunk` → `LLMBundle.describe_with_prompt` →
  `GptV4.describe_with_prompt` uses no LLM cache (no `llm_cache` in `vendor/rag/app/picture.py`,
  `vendor/api/db/services/llm_service.py`, `vendor/rag/llm/cv_model.py`). The cache adapters are installed only
  with a chat slot (`canonical_index.py:891-895`). A cloud run therefore cannot be served stub text from a cache.
- **CV `user` (L4 check): not sent.** `GptV4.describe_with_prompt` and `describe` call
  `client.chat.completions.create(model, messages, extra_body)` (`cv_model.py:444-460`); `OpenAI_APICV` and
  `OpenRouterCV` inherit them (`:766`, `:808`). The extra body holds only `provider_order` or qwen3's no-think
  flag. RC-396's `user` value is a chat-path matter for T3b.
- **`cloud-chat` network does not exist today** (`docker network ls`; `compose.go-egress.yml` declares it under the
  `cloud-chat` profile). An ingestor attachment to it can therefore only exist during the cloud window.
- **The API and the ingestor read one conf file** (`/home/jo/rf/config_go/service_conf.go-lab.yaml`, a single-file
  bind mount in `x-app` and in the ingestor's repeated list). A conf change needs both containers recreated
  (single-file bind mounts keep the old inode).

## 1. Impact (CodeGraph callers, 2026-12-04)

| Symbol | Callers | T3a effect |
|---|---|---|
| `admitModels` (`runner.go:757`) | `Runner.run` (`runner.go:377`), `Admissions.admitResources` (`admit.go:332`), `PrepareEnrich` (`enrich.go:134`), `VisualGraphInput` (`visualgraph.go:115`), `TestExtrasAndTOCResolveTheEffectiveID` | gains the image mode; only the first two pass `figures: true` |
| `ChatEndpoint` (`chatmodel.go:541`) | `admitModels` ×3, `PrepareEnrich` (`enrich.go:156`), `abstain.resolveModel` (`command.go:405`), tests | signature unchanged; the image branch passes the image mode; default-branch error text made slot-neutral |
| `RequireImageKey` (`runner.go:851`) | `Runner.run` (`runner.go:385`) | error text names `image_model` |
| `Runner` construction | `newForkRunner` (`ingestion/service/fork_document.go:56-160`) | validates and wires `ImageMode` |
| `Admissions` construction | `forkAdmissions` (`server/api/fork_admission.go:91-101`), validated at `:38` | validates and wires `ImageMode` |
| `ForkSidecarConfig` (`server/config/fork_sidecar_config.go:23-34`, load `:360-390`) | every reader of `GetForkSidecarConfig` | new field `ImageModel`, default `stub` |
| `abstain.NewCommands` (`forkeval/abstain/wire.go:104`, `:142-144`) | `cmd/fork_abstain.go:50` | **unchanged**: no image slot |

Reach of the image mode is exactly the two callers that pass `figures: true` (`run`, `admitResources`).
`PrepareEnrich` and `VisualGraphInput` pass `imageDefault{}` with no `figures`, so the enrichment lane and the
visual graph stay on `chat_model` (L2).

## 2. Standing changes (ship with the T3a deploy; no key read, no cloud call)

### 2.1 Config key `fork_sidecar.image_model`

- `ForkSidecarConfig.ImageModel string \`mapstructure:"image_model"\``, values `stub`/`cloud`, default `stub`;
  loaded like `chat_model` (`fork_sidecar_config.go:380-383`). Constants reuse `ForkChatModelStub/Cloud`.
- Both constructors refuse any other value, as they do for `chat_model`: `newForkRunner`
  (`fork_document.go:62`) and `forkAdmissions`' validation (`fork_admission.go:38`), with the text
  `fork_sidecar.image_model %q is neither stub nor cloud`.
- Stub mode for the image slot uses the same `chat_stub_url` as today (the stub serves figure descriptions now).
- Lab conf and template: add `image_model: stub` under `chat_model` with a comment: figure descriptions only;
  `cloud` only inside an approved paid window (section 3). The template line goes into the same commit (the
  template's S1 regeneration stays a separate docs commit).

### 2.2 Go wiring

- `Runner.ImageMode string` and `Admissions.ImageMode string`, set from `sidecar.ImageModel`.
- `admitModels` takes the modes as one value instead of two strings:
  `type endpointModes struct{ chat, image, stubURL string }`. The vision, TOC and extras branches use `chat`;
  the figures branch uses `image` (`runner.go:823`). `PrepareEnrich` and `VisualGraphInput` pass
  `endpointModes{chat: r.ChatMode, image: r.ImageMode, stubURL: r.ChatStubURL}` unchanged in effect (no figures).
- `RequireImageKey` stays where it is (`runner.go:383-389`, keyed on `models.image.Mode`, which now follows
  `image_model`). Its two error texts change from `fork_sidecar.chat_model is cloud` to
  `fork_sidecar.image_model is cloud`.
- `ChatEndpoint`'s default branch (`chatmodel.go:554`) says `fork profile: model mode %q is neither stub nor cloud`
  (it is unreachable after construction-time validation, and it now serves two keys).
- Comments: the `ChatMode` field comment (`runner.go:196-198`), the `ImageKeyFile` comment (`:205-209`: "Cloud
  mode" → "`image_model: cloud`"), and the stale `runOnlyChecks` comment (`:636-638`, S2): "the chat key file,
  which only the ingestor mounts". The run comment at `:383-384` ("the API never mounts it") stays true.

### 2.3 Compose (standing diff, `docker/compose.go-app.yml`)

- **Ingestor:** add
  `{type: bind, source: /home/jo/rf/config_go/secrets/image-model-api-key, target: /run/secrets/image-model-api-key, read_only: true, bind: {create_host_path: false}}`
  with a comment: read only when `image_model: cloud`; stub mode never opens it.
- **API (the chat-key mount in `services.api.volumes`, `compose.go-app.yml:124-126`; T3-17 / L5):** remove
  `chat-model-api-key`'s mount and fix the comment above it (only the rerank key remains). No API-side reader
  (sol r1 verified): Go's `RequireChatKey` is called only from `runOnlyChecks`, `PrepareEnrich` and the abstain
  command, all in the ingestor; the sidecar's `chat_model_key` is called only by parse/index
  (`canonical_index.py:147`, `:673`), enrich (`canonical_enrich.py:250`, `:613`) and abstain
  (`canonical_abstain.py:86`, `:251`), all ingestor-side. Query, probe and validate read no chat key; answer reads
  only the DB password. The audit hook allows the path in every mode (`canonical_bootstrap.py:207-209`), so the
  claim rests on call paths, not on the hook.
- **Decision: the image key mount is standing, not window-only.** The handover assumed the key file could not
  exist before Q-A; Q-A is dropped and the file is a lab copy. A standing mount under `image_model: stub` is never
  opened (sidecar `image_model_key("stub")` returns the placeholder; Go reads it only for a cloud image slot), and
  it removes one recreate from every window.
- **Decision: copy, do not rename (sol r1 F2).** At deploy, `cp -p chat-model-api-key image-model-api-key`
  (`640 jo:jo`). The chat file keeps a reader until T3b: the P4 enrichment cloud harness binds it in its own
  override and preflights it on the host
  (`vision_critical_path_20261018/artifact_enrichment/p4_a2/compose.ingestor-cloud.yml:12`, `p4_a2_cloud.sh:64`,
  `:168`), and enrichment cloud mode reads `CHAT_KEY_FILE`. Two lab copies of one key, both 640, until T3b moves
  every slot to database keys (L4) and removes both files. The harness's `key_state` checks the chat path only, so
  the standing image mount does not change its preflight. The `compose.go-egress.yml` cloud-chat comment
  (`:124-137`) gains the image variant (image key mount is standing; `image_model: cloud`) next to the chat one.
  Rollback of the T3a deploy needs no file step (the old API mount's source still exists).

### 2.4 Pins (Go unit tier, `bash build.sh --test ./internal/ingestion/forkrun/... ./internal/ingestion/service/... ./internal/server/...`)

Input shapes against code paths; one pin per cell. Each pin gets a mutation check (break the line, see it fail).

| # | Cell | Path | Expected |
|---|---|---|---|
| P1 | conf without `image_model` | config load | `ImageModel == "stub"` |
| P2 | `image_model: cloud` / `bogus` | config load + `newForkRunner` + `forkAdmissions` | cloud kept; bogus refused by both constructors with the key name |
| P3-P6 | chat {stub, cloud} × image {stub, cloud}, figures + TOC + extras document | `run` | image slot `Mode`/`APIBase` follow `image_model`; TOC and extras slots follow `chat_model` |
| P7-P10 | same four cells | `admitResources` (via `AdmitDocuments`) | `admitResources` discards the resolved models (`admit.go:330-338`), so these pins observe the verdict: the image default's base is an http(s) endpoint only the cloud rule admits (or a stub URL only the stub rule admits), so admission refuses exactly when the wrong mode is applied to the image slot, and likewise for the chat slot |
| P11 | image cloud, chat stub, image key missing or blank | `run` | refused before purge with `image_model is cloud`; chat key never read |
| P12 | image stub, chat cloud, image key missing; figures + TOC document | `run` | not refused for the image key (the image slot is present and stub); chat key required |
| P12b | image cloud, image default unresolvable (`ErrImageModelUnresolvable`), image key missing | `run` | parses without descriptions; key never required (`figure_test.go:118` covers only stub) |
| P13 | image cloud, enrichment lane model set, chat stub | `PrepareEnrich` | VLM slot stays stub (lane follows `chat_model`) |
| P14 | `ChatEndpoint` with an unknown mode | unit | slot-neutral error text |

Fixtures: `figureRunner` (`figure_test.go:44`) and `admissionsFor` (`admit_test.go:63`) set `ImageMode: "stub"`
next to `ChatMode: "stub"`; without it every figures test would hit `ChatEndpoint`'s default branch. Other fixtures
that build a `Runner` or `Admissions` for a figures document get the same field (the build step lists them).

Existing tests that set `ChatMode = cloud` to obtain a cloud image (`figure_test.go:198`, `:228`, `:264`, `:505`,
`:520`; the complete set, sol r1) move to `ImageMode = cloud`. Two keep `ChatMode = cloud` as well: the shared-row
test (`:212`/`:228`, asserts `chat.Mode == cloud` at `:244`) and the chat lane of `TestEndpointRefusedBeforeThePurge`
(`:483`). Tests that expect the old error text are updated, not deleted.

Sidecar pin (host pytest, named file only): `test_canonical.py` gains one case: a parse request with a cloud image
slot and a stub extras chat slot is read, `image_model_key` opens only the image file, and the chat key file is
not opened (patch `_secret` to fail on the chat path). This is the mixed request no run has sent yet.

### 2.5 Deploy probes (stub default; no key read, no cloud call)

1. `docker compose config` of the app file shows the ingestor mount and no API chat-key mount.
2. After recreate (api, ingestor, admin): ingestor `test -r /run/secrets/image-model-api-key` as the container
   user (boolean only, never `cat`); API: `/run/secrets/chat-model-api-key` absent.
3. Binary help for `--api` and `--ingestor`; logs scanned for `byte drift|traceback|panic`.
4. Regression: one throwaway figure document parsed under `image_model: stub` gives stub descriptions as before;
   one retrieval smoke per test dataset (CLAUDE.md deploy rule).

## 3. Cloud-window changes (only with the operator's Q-B/Q-E approval and Q-D(i))

### 3.1 Override file, not an edit-and-revert

`docker/compose.go-app.image-cloud.yml` (new, used only during a window):

```yaml
networks:
  cloud-chat:
    name: ragflow-go-lab_cloud-chat
    external: true
services:
  ingestor:
    networks: [lab, model-egress, chat-stub, cloud-chat]
    extra_hosts: ["openrouter.ai:172.31.250.2"]
```

The ingestor's full network list is repeated (the stub stays attached: chat stays on the stub). The build step
verifies the merge with `docker compose -f compose.go-app.yml -f compose.go-app.image-cloud.yml config` (the list
form must merge, not append twice); if it does not merge cleanly, the override uses the mapping form. The astra pass
reviews the standing diff and this file together. Precedent: the P4 enrichment window used the same shape
(`artifact_enrichment/p4_a2/compose.ingestor-cloud.yml`). The header of `compose.go-app.yml` (`:5-6`, "never
combine with other files, except … q1e") is amended in the same commit to name this override (sol r1 F7).

### 3.2 Window procedure (Q-D(i); L28 amendment wording is the operator's)

Preflight: no RUNNING or queued ingestion task in the lab (any figure document parsed during the window is a paid
call), the `artifact_enrichment` task rows counted (deploy preflight rule).

1. `CHAT_CLOUD_HOST=openrouter.ai docker compose -p ragflow-go-egress -f docker/compose.go-egress.yml --profile cloud-chat up -d chat-cloud-egress`.
2. Mode switch with no request in flight (sol r1 F1). Admission keeps the mode it read at start
   (`fork_admission.go:91-101`) and a re-parse is purged before it is queued (`document_parse.go:160-178`), so
   during a recreate gap one service's mode could admit a re-parse that the other runs: API cloud with ingestor stub
   writes stub descriptions inside a paid window; API stub with ingestor cloud lets the run refuse after the purge.
   Therefore: stop api and admin (no parse request can arrive) and confirm no queued or RUNNING task; set conf
   `image_model: cloud`; recreate the ingestor with the override; start api and admin from the same conf; check the
   conf md5 inside both containers equals the host file before any request.
3. L14 probes from the ingestor: reachable only `model-egress:18080`, the chat stub, and `openrouter.ai:443`
   (through 172.31.250.2); every production IP, the host gateway and published ports blocked.
4. The approved run (smoke or Phase 8 under Q-E). Under Q-B option 2 the run stops after its first document until
   its output and the request count are checked; under Q-C the 19 chat documents are not in the run.
5. Reverse, in the same order as step 2: stop api and admin, confirm nothing queued or running, conf
   `image_model: stub`, recreate the ingestor without the override, start api and admin, check both conf md5s; stop
   and remove `chat-cloud-egress` and remove the networks `ragflow-go-lab_cloud-chat` and
   `ragflow-go-lab_cloud-chat-uplink` (the P4 harness preflight requires them absent, `p4_a2_cloud.sh:119`, `:258`);
   repeat probe 3 to show `openrouter.ai` unreachable from the ingestor.

**Between paid runs `image_model` is `stub`** (Q-D(i)). The standing state never has a cloud image slot.

## 4. Decisions recorded

- **D1. R2-3 (enrichment rows settled under the stub after a cap raise are never re-run in cloud): no register
  entry.** It is a lab-only hazard (the fork has no stub mode) and not a production defect, so it does not belong in
  the production bug register. It is enforced by F6's rule (the cap is raised only together with the lane's cloud
  mode, in T3b) and carried as a binding input of the T3b design.
- **D2. L4's move of the image slot to database keys** is a T3b assumption, re-verified in the T3b design. When it
  lands, the image key file, its ingestor mount and `image_model`'s key check go with it.
- **D3. The D8 gap (T3-5) stays accepted for T3a** (L5): only a deployment fault (key missing in the ingestor while
  `image_model: cloud`) exposes it, and the window procedure's step 2 recreates both services together.

## 5. Order

1. Sol review of this design (TIER regular).
2. Build in a worktree `/home/jo/rf/ragflow_go-t3a` (implementer): sections 2.1-2.4, the override file of 3.1.
   No key read, no cloud call. Gates: package-scoped `--test`, sidecar named-file pytest, `docker compose config`
   for both file sets.
3. Astra pass on the compose diff plus the override file (TIER complex, narrow question: egress reach and mount
   behaviour).
4. Merge, deploy with `image_model: stub`, probes 2.5.
5. The cloud window waits for Q-B/Q-D/Q-E.
