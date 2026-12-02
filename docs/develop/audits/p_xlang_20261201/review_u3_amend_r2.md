Reviewer: codex gpt-6.2-sol (profile: default; Codex app v0.173.0, exit 0, tree untouched: `git status --short` shows only ?? .codegraph/ ?? .serena/), plus lead-side verification of every cited line

# U3 amendment review r2 (FINAL, cap reached) — APPROVE WITH CHANGES

Scope: commit c92353afe, docs/develop/audits/p_xlang_20261201/ENUMERATION.md, U3 amendment (U3-N, U3-D) and place-6 bullet. Fixes R2-R9 only. R1 (operator OK) and R10 (RC-381) are not reopened.

## Impact checked
- `allow_endpoint` (vision_sidecar/canonical_bootstrap.py:104). `codegraph callers` returns canonical_answer.py:1041 (main), canonical_query.py:856, canonical.py:471 and allow_database:119. The answer allow list comes from `forkAnswerPoolConfig` (internal/server/api/fork_answer.go:61-66): the gateway plus `answer.Endpoints`. Each entry is resolved before `ready` with no catch (canonical_answer.py:1040-1041). U3 adds no query endpoints, so canonical_query is not reached.
- Writers to tenant_model / tenant_model_instance, from `codegraph callers TenantModelDAO.Create`: AddModel (model_service.go:3099), createModelRecord (:1016) and ensureOCRProviderFromEnv (:2311). The instance-update path calls modelDAO.UpdateByID and addModelToInstance (model_service.go:2488-2495). The DAO also exposes UpdateByID, DeleteByIDs and DeleteByInstanceIDs (internal/dao/tenant_model.go:132-147, tenant_model_instance.go:134-149).
- The R8 readers are verified line by line. Each cited line reads `extra["base_url"]`: llm_credentials.go:155-163 and :316-329, chatmodel.go:280, visionmodel.go:110, dispatch_model.go:290 and :355, model_service.go:393, :1213 and :1804. Codex also found model_factory.go:891 (decodeModelInstanceExtra, on the NewChatModel path from chat_pipeline.go:1564) and model_service.go:1311 (CheckConnection, saved base_url).
- Probe tooling: l14_probes.sh:12-20 exits `FAIL (discovery)` on any failed or empty discovery. egress_probe.py:15-19 treats a resolver error as "blocked". The ingestor mounts /sidecar (compose.go-app.yml:135), so ingestor-side probes can run. golabegress has one listener (tools/golabegress/main.go:25-40).

## Findings

UNIT: U3-N probes (R4)
VERDICT: FAIL, Medium (VERIFIED; Codex #1 and lead agree)
REASON: The R4 lines can't run as stated before the change. Uplink-side addresses are read with `docker inspect` on uplink networks and forwarders that don't exist yet. Under the script's discovery pattern the baseline run then exits `FAIL (discovery)` before it shows the expect and gating lines fail, as ENUMERATION.md:363 requires. If missing addresses are skipped instead, the post-change run can pass with the uplink lines silently absent. The plan also doesn't say that an empty `getent ahostsv4` or `ip route` result fails the run. Block lines on addresses that don't exist yet pass trivially, so the baseline proves only the expect and gating lines.
EVIDENCE: ENUMERATION.md:351-357 and :363; l14_probes.sh:12-20.
SCOPE: Probe text in U3-N only. Use two discovery modes. Baseline: uplink discovery is skipped and logged, and only the expect and gating lines must fail. Post-change: each of the four uplink addresses, the `getent` IPv4 set per host and the LAN gateway must be non-empty, or the result is `FAIL (discovery)`.

UNIT: U3-N rollback data (R7) and U3-D writers (R8)
VERDICT: FAIL, Low-Medium (VERIFIED)
REASON:
- "Writers reached: none. U3-D is the only writer" is false. The Go model service writes these tables (AddModel; the instance update adds and updates models under an existing instance).
- R7 deletes by copied ids. A model added later under a copied instance, for example through the UI on a LiteLLM instance, survives the rollback with a dangling `instance_id`. So "the lab returns to its state before U3" does not hold.
- The plan expects the operator to point music, Tarot and History at these models later (ENUMERATION.md:400-402). A rollback after that also breaks those dialogs, and the plan says nothing about it.
- The copied ids themselves can be recovered: queries/xl_q8.out records full instance and model ids. That part is not a defect.
EVIDENCE: ENUMERATION.md:366-369, :389, :400-402; model_service.go:2488-2495 and :3099; internal/dao/tenant_model.go:147 (DeleteByInstanceIDs).
SCOPE: U3-D "Writers reached" wording: no automatic writer, but the Go model service API writes these rows once they exist. R7 rollback text:
- delete `tenant_model` by `instance_id` of the copied instances, not by copied model ids;
- before deleting, list any dialog, KB or canvas that references these models and report it to the operator, rather than deleting silently.

UNIT: U3-N same-recreate rule (R2)
VERDICT: PASS on correctness; one Low gap (VERIFIED)
REASON: The rule is correct. The allow list reaches workers only through the start frame, workers resolve it at start, and `extra_hosts` and the conf change both take effect only on an api recreate. The per-destination rollback inherits "remove the api's network attachments" from ENUMERATION.md:227-228 ("as for U3 above, per forwarder"). The gap: nothing after the U3 api recreate checks that answer workers started. The U3-N probes are TCP and TLS only. A mapping or conf mismatch, the exact failure R2 guards against, would go unseen until a user turn.
EVIDENCE: ENUMERATION.md:324-328, :358-363; canonical_answer.py:1040-1041.
SCOPE: Add one post-recreate check to U3-N: the answer pool reports ready, or one stub-bound fork chat turn succeeds (no paid call).

UNIT: U3 named port set (R3)
VERDICT: PASS with Low text defect (VERIFIED; Codex #2)
REASON: The finite set fixes the argv problem. But the claim that it is "the union of the ports the probe script ... already use[s]" is false: the script also uses 8001 and 53 (l14_probes.sh:35-36).
EVIDENCE: ENUMERATION.md:340-343; l14_probes.sh:30, :34-36.
SCOPE: Add 8001 and 53 to the set, or drop the "union" claim.

UNIT: U3-D readers (R8)
VERDICT: PASS with Low inventory gap (VERIFIED by reading the cited lines; Codex #4)
REASON: Two readers of the rewritten `base_url` are missing:
- ModelFactory (model_factory.go:891, reached from chat_pipeline.go:1564 for KB-less chat);
- CheckConnection's saved-instance path (model_service.go:1311).
The conclusion ("the rewrite holds for all") is unaffected.
EVIDENCE: as cited.
SCOPE: Add the two lines to the reader list.

UNIT: U3-N probe vantage (R5)
VERDICT: PASS with Low nit (VERIFIED)
REASON: The api container is named. The ingestor container is not: "or the ingestor container", where R5 asked for the name.
EVIDENCE: ENUMERATION.md:337-339.
SCOPE: Name the ingestor container.

R6 (L14 base_url exception) and R9 (BaseModel timestamps; entity/base.go:31-36): PASS, no defect.

## Verdict
APPROVE WITH CHANGES. Codex returned REVISE. The lead downgrades that because every finding is a bounded text change in U3-N or U3-D, with no design change and no change to R1 or R2. The R4 discovery-mode fix is the only one that changes what the implementer builds.

## Remaining risk (cap reached; record as binding on the implementation step)
- R4 baseline/post discovery semantics: a regression introduced by the r1 fix, and the only finding that changes the script's logic.
- R7 rollback can orphan models added after the copy, and can break operator-repointed dialogs. Regression in the r1 fix text; no code exists yet.
- No answer-worker readiness check after the U3 recreate: a gap in the r1 R2 fix (regression in plan coverage).
- R3 port-set claim, the R8 reader list and the R5 ingestor name: documentation accuracy, Low.
- Pre-existing, not in scope: the Go readers that decode `extra` into map[string]string (llm_credentials.go:160, dispatch_model.go:288, model_service.go) drop `base_url` if a copied `extra` ever holds a non-string value. The copied rows in xl_q8.out hold only string values, so U3 does not reach this today.

## Applied (lead, 2026-12-02; review cap reached, no round 3)

- Every finding was checked against the code and applied in ENUMERATION.md (marked "amendment r2"): the R4 discovery
  modes, the R7 rollback (by `instance_id`, a report of referencing dialogs first), "Writers reached", the readiness
  check after the recreate, the port set (adds 53 and 8001), the two extra readers, and the ingestor container name.
- Pre-existing `map[string]string` decode of `extra`: registered as RC-382 (class C).
- Remaining risk, binding on implementation: the `--before` and default discovery modes of `l14_probes.sh` are new
  script logic and are covered only by the astra narrow pass on the compose and allow-list diff.
