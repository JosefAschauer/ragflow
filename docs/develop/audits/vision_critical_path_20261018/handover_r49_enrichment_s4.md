# Handover: artifact enrichment, slices S1–S3 done, S4 next (written 2026-10-31 ~11:15 UTC)

Supersedes `handover_r48_enrichment_implement.md` (its slice plan, constraints and acceptance still apply).

## Hard facts (verified 2026-10-31)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. The "Ragflow Prod fixes" session works
  on **production** (`ragflow_p1`) and commits to `docs/develop/production_bug_register.md` here: `git diff` before
  staging; leave RC-40/41/45 entries to it.
- Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment` (CodeGraph-indexed). **Nothing merged or
  deployed**; single-merge rule (design.md G1): S1–S5 land in one merge + one deploy, because `vision_sidecar/` is
  live-mounted and the deployed binary's strict plan validation would reject the new `enrichment` key.
- Restart window of 2026-10-31 08:30 UTC has passed: the deploy needs a new operator-opened window.
- **Reviewer: back to codex** (`codex-code-reviewer`, `TIER: complex` gpt-6-astra for S4; regular for docs/fix
  rounds) once credits return (~2026-11-01 00:00 UTC). Grok only as fallback (memory `reference_grok_readonly_reviewer.md`;
  run it as a tracked background command, never `nohup … &` — that run died silently with 0 bytes).
- Model tiers (operator 2026-10-31): Opus implements S4/S5; Sonnet for mechanical work; Fable only by exception
  (genuinely complicated code, stuck after a failed Opus attempt, hard design) plus a sparing advisor.
- `localhost:6333` is **production** Qdrant; lab `qdrant-go` at 172.20.0.2. Lab MySQL: `docker exec
  ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD=$(cat /run/secrets/mysql-password) mysql -ugolab ragflow_go'`.
  Deployed lab binary `3dd3ee43…`.

## State (worktree commits)

| Slice | Commits | Evidence |
|---|---|---|
| S2 gateway (`Enrichment`/`DryRun` attempt, W1–W13, `/enrichment/*`, `/objects/exists`) | `a49d4f545`, `948ee39fb`, `e1b2ec614` | forkindex 560/560 in lab builder, 53/53 mutants; Grok r1 F1–F5 fixed; `artifact_enrichment/s2_mutation_log.md` |
| S1 schema/plan (`document.artifact_enrichment_version`, `resetDocumentForRun`, copier manifest, `PlanResult.Enrichment`, plan verdict + golden) | `5464b6a1e`, `0f15a3be7`, `480a51e98` | 44 Go pkgs ok; Python plan/admit OK host + lab; Grok r1 handled; `s1_mutation_log.md` |
| S3 sidecar mode `fork-enrich.v1` (`canonical_enrich.py`, dispatch, `BUDGETS["enrich"]=3h`, CANONICAL.md) | `cff7cbc3e`, `942efef70` (review r1 fix) | host 60 OK (17 lab-skipped), lab image 60/60, 53/53 mutants, vendor verify true; `s3_mutation_log.md` |

S3 Grok review r1: `/tmp/claude-1000/-home-jo-rf-ragflow-go/910c3224-565d-420e-9c09-06167099c897/scratchpad/s3_review_r1.md`
(brief `s3_brief.md` beside it). Outcome recorded in the section below.

## S3 review outcome

Grok r1: changes requested, one High, verified by the main agent. Go's stale 409 on `PUT /enrichment/version` was
an `http.Error` text body, and the sidecar insisted on JSON, so a stale document exited as the retryable
`gateway_refused` instead of `document_stale`. Fixed in `942efef70` (Opus fix round; forkindex 560/560 in the lab builder, sidecar host 60 OK + lab 60/60, mutants Go 4/4 + sidecar 7/7): Go
writes JSON `{"stale": true}` on the generation 409, the cancel 409 stays plain text and retryable, and the sidecar
pins send Go's exact bodies. Deviation 3 was REJECTED until this fix landed; the other 9 deviations were ACCEPTED.
Low finding, for S4: a 502 on document, version or objects-exists also exits `gateway_refused`, so classify from the
gateway's `BackendFailure()`/`Refusal()`, never from the stderr name. Round 2 (codex, regular) only if the fix diff
needs it; the cap is two rounds.
Notes from the fix round (not defects, recorded for S4/S5): (a) the VLM cap counts adjudicator entries, so a
`no_crop`/short-member `abstain` that returns before `async_chat` also uses a slot (over-counts, never under-counts:
the bound stays safe); (b) `serveEnrichmentLease` calls `WriteHeader(409)` before `writeJSON`, so its Content-Type is
text/plain; harmless today (`lease_alive` reads status only); (c) CANONICAL.md says "S4 retries" the cancel 409,
which S4 must make true (`gateway_refused` with `Refusal()==nil` = retryable row, `document_stale` = abandon row).

## Next

1. S4 Go handler (Opus `implementer`, worktree above): row create/publish, NATS `fork_enrichment` dispatch,
   claim/resume, sweep, backfill, purge widening, `fork_enrichment_decision` table; pins P4–P12, P32–P34, P55–P56,
   P60–P61. First settle in one design line: can recording `vlm_call_cap` on the row and letting the sweep re-publish a
   `lane: capped` row replace the N2 operator re-queue (no new write surface)? Codex review TIER complex.
2. S5 `Image2TextConfig`, chat-stub `adjudication` rule, plan refusal removal (regenerate golden refusal lists); P37, P43.
3. One merge + one deploy in an operator-opened window: via the entrypoint (runs `--migrate`, which creates the column),
   0 active ingestion, backup, help per mode, log scan; then A1 (throwaway, lane off), A2 (VLM sample under cap, cloud
   only with operator OK), A3 (TCM estimate first). Then visual graph (re-vendor RC-42/40/41/45, own enumeration).

## Constraints carried into S4/S5 (from the slice logs)

- Gateway (S2): set `VisionCollection` whenever the vision collection exists; stamp 409 = stale (abandon row), 403 =
  admission gap; never call `Compensate` on the `Enrichment` attempt kind; `vision_for_doc` decides whether the vision
  model is resolved.
- Sidecar request (S3) = `REQUEST_FIELDS` in `canonical_enrich.py`: index-mode fields minus chunks/source/
  chat_model_config, plus `vlm_model_config` (ref = picker value verbatim, `model_type` `image2text`, mode stub/cloud),
  `vlm_call_cap` (0 when the lane is off), `vlm_dry_run`, `parse_generation` (= `Enrichment.Generation`, served by the
  gateway as `process_begin_at`). `object_keys` must include **every** member crop key of the inventory.
  `vision_model_config` present iff `is_vision_enabled_for_doc`, also on dry-run requests.
- Result: `outcome ∈ done|abandoned|lane_failed|lease_lost|dry_run`; `done ⇔ stamp_version != null` (cross-check with
  `gateway.Stamp()`); `progress_msg ≤ 4096`. Exit code `document_stale` maps to the stale/abandon row, not the
  retryable sidecar row. Go's deadline must not be shorter than `BUDGETS["enrich"]` = 3 h. Dry run calls none of
  `/enrichment/document`, `/lease`, `/document/status`, decisions.
- S5: chat stub `adjudication` answers `{"decision","member_ids"}` from the locator JSON and `**ERROR**…` for the
  stop-on-error case; `Image2TextConfig` emits the `vlm_model_config` shape above.
- Open risk: the S3 lab tier used Python stand-ins for QdrantConnection and the gateway, so Python↔Go wire agreement is
  first exercised end-to-end at A1: scan sidecar stderr for `canonical: <code>` on the first real run.

## Standing constraints

No paid or live LLM turn outside D26; `python3 -B`; no host pytest over `vision_sidecar/` (named files only); 0 active
ingestion before a merge touching `vision_sidecar/`; never touch `ragflow_p1` or its containers (read-only probes under
`timeout`); never push; commit reviewed work without asking; never `pkill -f` a pattern in your own command line.
