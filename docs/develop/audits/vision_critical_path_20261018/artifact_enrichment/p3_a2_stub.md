# P3: A2 stub on a throwaway (runbook, 2026-11-04)

Plan step P3 of `tcm_grouping_plan.md`. Lab only, no paid call: the VLM is the chat stub; embeddings use the lab's
jina egress (`jina-hf-runtime`), as every lab parse does.

## Hard facts (verified 2026-11-04, main `7d5a28454`, deployed binary `e5b865d8…`)

- **`vlm_dry_run` is unreachable on the deployed path.** It is part of the sidecar contract
  (`canonical_enrich.py`, `CANONICAL.md` "Dry run") and of `visioncanonical.EnrichRequest.VLMDryRun`, but the only
  production builder of the request (`forkrun/enrich.go:160-164`, `Runner.Enrich`) never sets it, and no config key,
  CLI flag or route does. Only tests set it.
- **A capped run reports the candidate count.** Stub mode with a VLM slot and cap 0 runs discovery; the sidecar counts
  `stats.vlm.candidates` from the wrapped `discover_abstain_candidates` (`canonical_enrich.py:622-629`) and stops at
  the cap. Go writes the row's terminal message `lane: capped (calls 0, reused 0, errors 0, candidates N, cap 0)`
  (`forkrun/enrich.go:454-465`), and the row keeps `lane.cause = capped` for the sweep (`fork_enrichment.go:175-250`:
  capped rows are re-published once when the configured cap rises).
- Lab: `fork_sidecar.chat_model: stub`, `chat_stub_url http://chat-stub:18090/v1`, `enrichment_vlm_call_cap` unset (0).
  No `artifact_enrichment*` task row exists anywhere in the lab (so a cap raise re-publishes nothing else). No
  ingestion task is active.
- The VLM `tenant_model` `2c389cc2a7a111f19b903bcfa63b3c9b` (`qwen/qwen3-vl-235b-a22b-instruct`, type 9, active) belongs
  to the Joe tenant `18ae692a25c011f0b40b0242ac140007`, whose owner user is the same id.
- The chat stub answers adjudication requests by member ids from the run's `adjudications` list (an unkeyed answer
  covers every request); a request without an answer is a miss (HTTP 500), recorded in the run transcript
  (`vision_sidecar/harness/chat_stub.py` header).
- Decisions are stored in MySQL `fork_enrichment_decision` (`forkindex/sql.go:77`), purged with the document.
- rc3 API tokens need `api_token.user_id` (`resolveAPITokenIdentity`).
- Input: the A1 PDF excerpt `p3_a2/stux_p138-161.pdf` (24 pages, A1 found 34 groups / 108 members; sha256 `f69176c8…`).
- The cap counts real model calls only (`canonical_enrich.py` `_adjudicate_candidate` wrapper). A candidate decided before
  its call (`no_crop`, fewer than 2 members) costs nothing and is not stored, so run1 can make fewer than N calls.
- A cap raise re-queues the **same** row (progress 0, same `retry_count`, message `re-queued: the call cap is now N`,
  `forkrun/enrichment.go` `SweepRow`). A done row's message is the fork's own last text, not the `calls …` lane format.
- Dataset delete purges `fork_object_inventory`, `fork_enrichment_decision` and the enrichment rows in one transaction,
  and Qdrant deletes wait (`?wait=true`), so cleanup needs no poll.

## Amendment to P3 (and to P5 step 4)

The plan's "`vlm_dry_run` (candidate count)" is replaced by the **cap-0 stub run's capped row**: its message carries
`candidates N`. This needs no code. The difference from a dry run: the cap-0 run writes the deterministic groups, which
P3 does anyway on a throwaway and P5 step 3 does by design. For P5 step 4 the A3 estimate is then Σ over the step-3
capped rows of `candidates` (settled decisions are 0 on a fresh re-parse). Whether `vlm_dry_run` should be removed
from the contract or given a trigger is a separate decision (AGENTS.md: unused surface is removed); not part of P3.

## Steps (`p3_a2_stub.sh setup|run0|raise|run1|revert|cleanup`)

1. **setup:** token (`source p3a2stub`, `user_id` = Joe owner); dataset in Joe's tenant: Docling, `chunk_token_num` 0,
   `children_delimiter` "", explicit OCR `en`, no LLM stage, vision off, enrichment on,
   `artifact_enrichment_vlm_model` `2c389cc2…`, embedding `jinaai/jina-embeddings-v4@default@HuggingFace` (TCM's).
   Check the stored config.
2. **run0 (cap 0):** begin stub run `p3a2-cap0` (strict, no adjudications: any VLM request would be a miss). Upload and
   parse the PDF; wait for the enrichment row to be terminal. Expect: row `progress -1`, message
   `lane: capped (calls 0, reused 0, errors 0, candidates N, cap 0)`, groups written, no stamp, 0 stub requests. Record
   N. If N = 0 the row ends `done` and stamped: the lane cannot be exercised on this input; stop and report.
3. **raise:** back up the live config; set `fork_sidecar.enrichment_vlm_call_cap: N`; begin stub run `p3a2-cap` with
   `adjudications: [{"decision": "merge"}]`; recreate the ingestor (`docker compose -f docker/compose.go-app.yml up -d
   --force-recreate --no-deps ingestor`); read the config back from the container.
4. **run1:** the sweep re-publishes the capped row once (same row). Wait until it was seen re-queued and is terminal
   again. Expect: one row for the document, `progress 1`, not capped, stamped (`artifact_enrichment_version` = the
   row's `expected_version`); stub transcript 0 misses and 1 ≤ adjudication hits ≤ N; `fork_enrichment_decision`
   holds exactly `hits` rows for the document (each hit is a stored merge); group points present.
5. **revert:** end whichever stub run is still active (summary saved); restore the config backup (cap unset); recreate the ingestor; read
   it back (`enrichment_vlm_call_cap` absent, `chat_model: stub`).
6. **cleanup:** delete the dataset (F5/F6: its decisions must not be reused by P4 and its rows must not be re-published
   later); check the delete's code, 0 text points, 0 `task` rows, 0 decision rows, 0 objects for the dataset; delete
   exactly this run's token.

The script exits before any change when a precondition fails (`need`), and each phase exits 1 when a check failed.
`raise` re-checks that no enrichment row exists outside the throwaway document (the cap is lab-wide and the sweep's
capped query has no dataset filter) and refuses an existing backup that differs from the live config.

Stop rules: any stub miss, any row ending `lane: error`, `unresolvable_model` or `exhausted`, or a run outside the
throwaway → revert (step 5) and stop. Evidence goes to `p3_a2/`.

## Outcome (2026-11-04)

Passed on the second attempt; the first failed on a stale chat-stub container (harness, not lane). See
`p3_a2/results.md`.
