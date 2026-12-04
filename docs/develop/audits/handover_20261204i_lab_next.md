# Lab handover 2026-12-04 (i) → next lab session

Supersedes `handover_20261204h_lab_next.md`; the probe-route notes of (f) still apply. The runtime is unchanged
(binary `20682f60`, sidecar `a481822de`, manifest md5 `3fd4c018`, web `dist-6e07737a9`). This was a docs-only
session.

## Operator questions first (T3, each with the lead's default)

From `audits/p_parsers_20261202/t3_enum/ENUMERATION.md` section 6. Ask the operator in one message; nothing in T3
is designed until the answers are in.
1. Split T3 into T3a (image egress) and T3b (chat endpoints)? Default: yes.
2. Key source. Default: one image key file for T3a, after a read-only prod check that both tenants' OpenRouter keys
   are equal (by hash). If they differ, use per-model keys from the database. T3b uses per-model keys.
3. A per-lane `fork_sidecar.image_model` mode, so that TOC, extras, enrichment and abstain stay on the stub. Default:
   yes.
4. Close T1 D8's key gap at API admission, in the form Q2 picks. Default: close it. Under file keys, the API's
   unread chat-key mount is also removed (T3-17).
5. A paid smoke after the T3a deploy, capped at 5 figures and 30 provider requests, counted from the forwarder log.
   Default: yes, with the OpenRouter price stated first.
6. The rate: no limiter (fork parity); size Phase 8's concurrency from the smoke. Default: yes.
7. Keep the 19 chat documents (and the enrichment-lane documents) out of Phase 8 until T3b. Default: yes.
8. T3b after Phase 8's image run, with P-DEPLOY's production-VLLM decision, carrying RC-396's `user` field with a
   golden. Default: yes.
9. L28: start `chat-cloud-egress` (`CHAT_CLOUD_HOST=openrouter.ai`) for each paid run and stop it after, or amend
   L14/L28 for a standing route. Default: per run for T3a.

## Done since (h)
- **T3 enumeration:** the ENUMERATION and `review_sol_r1.md` (sol APPROVE WITH CHANGES, R1 to R14 applied). Ledger
  checkpoint added.
- Prod's RC-417 fix had still not landed: prod HEAD is `56813ae48`, and no messages were queued.

## Next (lab)
1. Unchanged: wait for prod's RC-417 fix. Then one re-vendor pass with RC-410 (A) and RC-389, then trace RC-417's
   reach into the vision frame.
2. On the T3 answers:
   1. the T3-18 enrichment count (read-only prod);
   2. the Q2 key-hash check;
   3. the T3a design, then a sol review, then the build;
   4. one astra pass on the compose diff.
3. Lead-settled, any time (T3 S1, S3):
   - regenerate `docker/config_go/service_conf.go-lab.yaml.tmpl` from the live conf's structure, keeping
     `golabinfra`'s placeholder contract;
   - note in `p_parsers_20261202/ENUMERATION.md:305` that U10 settled the endpoint rule.
4. Still the operator's call: P-PARSERS Go text-layer unit (RC-418/424/428, see (f)); RC-430 residual availability
   unit with RC-432 (see (g)); oracle user deletion (admin login); Phase 8 cost estimate (after the RC-410/RC-389
   re-vendor and T3a).
