# Handover R65: r36 re-vendor deployed, next P5 (written 2026-11-05)

Supersedes R64. The lab runs vendor fork `22bb64331` (invariants 208-230) with Go binary `b1c433c1…` since 2026-11-05
02:35 UTC (`revendor_r36.md` §10-§12; ledger checkpoint "r36 re-vendor deployed"). Lab state: `chat_model: stub`, no
cap, no throwaway, 0 enrichment rows, 0 decisions, config equal to `backups/service_conf.go-lab.yaml.20261105_pre_r36`.

## Next
1. **P5** per `artifact_enrichment/tcm_grouping_plan.md` (TCM switch and re-parse, then step 6 Psychology; operator
   go). Step 4's A3 estimate = Σ `candidates` over the step-3 capped rows; reuse `p4_a2/p4_a2_cloud.sh` (arm/raise
   split, auto-off, 2N ≤ cap).
2. **Deploy rule learned in r36:** a server-mode start does not migrate `knowledgebase` (rc3). Any deploy that adds a
   fork column: app stopped → one `docker compose -f docker/compose.go-app.yml run --rm --no-deps api --migrate -f
   /ragflow-go/lab-conf/service_conf.yaml` → api → admin → ingestor; check the answer worker's `masked` line.
3. **Deploy coupling:** the Go gateway and the sidecar ship together (an old gateway refuses every text search of the
   new sidecar); the web ships with, never before, the Go PUT merge.

## Open from r36
- Agentic KB-wide compiled-expansion turn on the live lab: not run (the stub emits no tool calls; the TCM dialog has
  `reasoning` false). Covered by the column present and unmasked plus `test_canonical_answer` A1/A2.
- `vision_region_skips`: not observed live (Go writes it only when `skipped > 0`); needs a document with skipped
  region images.
- 15 vendored pins cannot run in the lab test environment (ES/MySQL/Redis); classified in `revendor_r36.md` §5.
- D1 (10 of 23 `recorded_requests.json` cases derived), D2 (`/documents/exists` absent from 4 recordings, cause
  unproven).
- Qdrant snapshots `*-2026-11-05-02-29-*` of the 3 text collections (about 5 GB in qdrant-go): delete after P5.
- Lab `tenant` masking lists 18 columns (r35 summary: 4): possible lab schema drift, not checked.

## Still open (from R64)
- Operator: P4 billed count on the OpenRouter activity page (2026-11-04 22:18–22:20 UTC).
- RC-106 literal `\n` in production; `acceptance/a1_accept.sh` needs the `api_token.user_id` binding.
- Operator decision: `vlm_dry_run` (remove from the contract or give it a trigger).
- Single-file bind mounts outlive a checkout (P3 results "Open").
- From the prod session: RC-35 B commit id pending; evidence-unit RFC waits on the operator (fork
  `prodbug_round4_20261025/enum_evidence_unit.md` r3).
