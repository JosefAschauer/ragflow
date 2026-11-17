# Lab handover 2026-11-17 (ragflow-go-cf → next lab session)

Read this file first, then the top ledger entries of `docs/develop/go_migration_execution.md`. The standing rules are
in `.claude/CLAUDE.md`, `AGENTS.md` and the memory index. This session is the only writer of
`docs/develop/production_bug_register.md`; the prod session is "Ragflow Prod fixes" (reach it with SendMessage).

## State of the lab (deployed)

- Branch `spike/go-qdrant-rc1`. Binary `f75f2c0c521645dd` runs in api, admin and ingestor (units 1, 3, 4, 5, 7, 8 and
  the fork predicate).
- Logs are clean: 0 `byte drift|traceback|panic` since 19:37Z, 0 restarts.
- Backups:
  - DB: `/home/jo/rf/ragflow-go-lab/backups/ragflow_go_<ts>_pre_u7u4.sql.gz`;
  - binary: `backups/ragflow_server.pre-u7u4-<ts>`.
- Enrichment re-run: the 26 legacy rows were converted by `--migrate` and are re-running.
  - They spend nothing: `fork_sidecar.chat_model: stub`, and the lab's `enrichment_vlm_call_cap` of 0 means
    "no call" (production's 0 means unbounded).
  - Rows end `lane: capped` with 0 calls. Do NOT raise the cap: stub answers would be stored as verdicts.
  - The rows re-arm automatically when the lab runs cloud mode with a cap above 0, which is a separate operator
    decision.
- Ingestor throughput (pre-existing, P5 U2): enrichment children waiting in fork admission each hold one of the 5
  workers, so any later parse waits behind the backlog.

## Unit 7 acceptance (P1): FAILED at step 3

Evidence and scripts: `audits/unit7_create_form_20261117/p1_20261117/`.
- Scripts: `lib_api.sh` and `nonembed.sh`.
- Results: `nonembed.out` (all PASS except the mixed-refusal wording, a design attribution error).
- Snapshots: `snapshot_before.tsv` and `snapshot_after1.tsv`. The control holds; only dataset `415b04a6` grew, from
  the re-run's own writes.
- Throwaway upstream dataset `6c2e070eb49f4c1393a4b40569206f17` (tenant 18ae…, embedding
  `jinaai/jina-embeddings-v4@default@HuggingFace`). It holds:
  - doc `30f9d8d2bdf141f18270a0be36bf5835`, parse SCHEDULED behind the backlog; it will fail on the embedding until
    unit 7b is deployed;
  - doc `08ffb5ed2ba44178bfc3fe41dd116dff`, with no chunks.
  Keep it for the re-run, then delete it.
- The `trial-kb` leftover stays, by operator decision (6 points in `ragflow_trial-tenant`).

## Unit 7b (in progress): make upstream datasets usable in fork mode

- Worktree `/home/jo/rf/ragflow_go-u7b`, branch `lab/u7b-upstream-usable` at `d758eca2c` (CodeGraph indexed).
- Documents: `audits/unit7b_upstream_usable_20261117/enumeration.md` and `design.md`. The last section of
  `design.md`, "Coordinator decisions", overrides the earlier text: SSRF host allow-list, model-declared 2048,
  `fork_profile` wording kept, no add-chunk early refusal.
- NEXT:
  1. Read the sol design review r1. It was in flight at handover and writes to
     `/tmp/claude-1000/-home-jo-rf-ragflow-go/14ccc3de-b7f1-4ea2-bcd9-5b05134ada93/scratchpad/u7b_design_review_r1_sol.md`.
     If that file is missing or incomplete, re-run the review; the brief scope is design.md + enumeration.md,
     questions 1-5: contract parity, Embed callers, SSRF allow-list precision, /retrieval dispatch, pins and golden.
  2. Fold the findings (two rounds max), then brief an implementer:
     - hard-facts block, the pin table, mutation checks;
     - the Go golden plus a Python unittest in the lab image;
     - the SSRF allow-list config key, lab value `model-egress`, set in `/home/jo/rf/config_go/service_conf.go-lab.yaml`.
       That is a single-file bind mount: recreate the containers after the edit.
  3. One gpt-6-astra pass on the code diff: cross-boundary wire contract plus the SSRF transport.
  4. Merge, full suite, deploy with the recipe in the ledger, then re-run P1 steps 2-6 (`design.md` §7 of unit 7) and
     write the ledger entry.

## Other open items

- Register RC-188: three web Jest suites fail independently of unit 7. One small web unit fixes them.
- Prod items, owned by the prod operator:
  - RC-185 re-encode (504,743 text + 139,431 vision vectors, TCM Test and TCM, plus a visual-graph rebuild);
  - the RC-149 fork plan (Mythos plan under sol review; interim block deployed).
- Mythos: send `Mythos_session` nothing until Saturday 2026-11-21 (operator).
- Root-owned `/tmp/claude-1000/-home-jo-rf-ragflow-go/14ccc3de-b7f1-4ea2-bcd9-5b05134ada93/scratchpad/vit/` (2.2 GB)
  needs sudo to remove (operator).
- Later:
  - per-field lexical indexing for upstream datasets (wiki and nav keyword search);
  - text-to-SQL and GraphRAG units;
  - WP17 merge defects at the next upstream GA tag.
  Upstream PRs: "not yet".
