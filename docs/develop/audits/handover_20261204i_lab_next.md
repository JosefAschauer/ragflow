# Lab handover 2026-12-04 (i) → next lab session

Supersedes `handover_20261204h_lab_next.md`; the probe-route notes of (f) still apply. The runtime is unchanged
(binary `20682f60`, sidecar `a481822de`, manifest md5 `3fd4c018`, web `dist-6e07737a9`). This session changed only
docs and ran read-only production probes.

## First: the operator message (T3, not yet sent)

**Delivery:** plain text in the next session's first reply, with no `AskUserQuestion`. The session keeps working on
T3a afterwards; it does not stop for the answers.

**Before the message, check whether Q-A is needed at all.**
- `compose.go-app.yml:124` calls the lab's `chat-model-api-key` a private copy of production's stored string.
- The TCM chat model is `qwen3-vl-235b…@def` on OpenRouter, which is tenant `3d85f46a`'s image default
  (`T1_DESIGN.md:71`).
- The probe found that both image rows share one key.
- So compare the lab's copy (the file, or the lab `tenant_model_instance` row) with production's key, by hash,
  under `timeout`, letting only a boolean out.
- If they are equal: drop Q-A and add a dated note under ENUMERATION 6.2. Paid use stays gated by Q-B and Q-E.
- If the comparison is refused or they differ: Q-A stands.

Send Q-A (if needed) to Q-D of `audits/p_parsers_20261202/t3_enum/ENUMERATION.md` section 6.2 in one message, with Q-E
as the map of later paid approvals. Each item has the lead's recommendation:
- **Q-A.** Copy production's OpenRouter key into the lab image-key secret, the U3-D way (mode-600 file, never
  printed). The probe shows both image tenants share one key.
- **Q-B.** A paid smoke of at most 5 figures. It is an explicit exception to the no-live-LLM-testing rule.
  Alternative: no smoke, and the first Phase 8 document serves as the check.
- **Q-C.** The 19 chat documents stay out of Phase 8 until T3b. The enrichment documents stay in, and their lane
  stays capped.
- **Q-D.** Start `chat-cloud-egress` (`CHAT_CLOUD_HOST=openrouter.ai`) for each paid run and stop it after. This needs
  an L28 wording amendment.
- **Q-E.** The later approvals: the Phase 8 cost confirmation after T3a and the smoke, and the enrichment cap raise
  only with T3b's cloud mode.

## Done since (h)
- **T3 enumeration:** sol r1 APPROVE WITH CHANGES and r2 SHIP WITH FIXES, all findings applied, review cap reached.
- **Read-only production probe** (`t3_enum/t3_probe/`):
  - the image defaults share one key;
  - the enrichment lane covers at most 467 documents, at most 449 of them on production `qwen-vl-server`.
- **Lead decisions L1-L6** (section 6.1):
  - T3a (image) now, T3b (chat and per-model keys) later.
  - A per-lane `fork_sidecar.image_model` mode.
  - No rate limiter.
  - The D8 gap is accepted for T3a and closed in T3b; the API's unread chat-key mount is removed in T3a.
  - One image key file, in the ingestor.
- Prod's RC-417 fix had still not landed: prod HEAD `56813ae48`, no queued messages.

## Next (lab)
1. Send the operator message above.
2. Without waiting for the answers, design T3a:
   - the `image_model` config key, read by the image branch of `admitModels` and by `RequireImageKey`;
   - the compose diff: the image-key mount in the ingestor, the forwarder route of Q-D, and removal of the API's
     `chat-model-api-key` mount;
   - the stale comment at `runner.go:636-638`;
   - the probe targets, the pins, and the check whether the fork's CV path sends `user`.

   Then a sol review of the design, the build (no key, no cloud call), and one astra pass on the compose diff.
   - **How far T3a goes without approvals:** design, review, build, merge, and a deploy with `image_model: stub` as
     the default. The approvals gate only the cloud window.
   - **The design separates standing changes from cloud-window changes.** The ingestor key mount uses
     `create_host_path: false`, so it cannot ship before the key file exists.
   - **It states `image_model` between paid runs under Q-D(i):** stub. Any other lab ingest of a figure document
     during a cloud window is a paid call.
   - **It decides whether sol r2 R2-3 gets a register entry:** rows that settle under the stub after a cap raise are
     never re-run in cloud. This is a lab-only hazard.
   - L4's move of the image slot to database keys is a T3b assumption, to be re-verified in the T3b design.
3. Unchanged: wait for prod's RC-417 fix. Then one re-vendor pass with RC-410 (A) and RC-389, then trace RC-417's
   reach into the vision frame.
4. Lead items, any time:
   - regenerate `docker/config_go/service_conf.go-lab.yaml.tmpl` from the live conf's structure, keeping
     `golabinfra`'s placeholder contract (T3 S1);
   - add a note at `p_parsers_20261202/ENUMERATION.md:305` (S3).
5. Still the operator's call: the P-PARSERS Go text-layer unit (RC-418/424/428, see (f)); the RC-430 residual
   availability unit with RC-432 (see (g)); deleting the oracle user (needs the admin login).
