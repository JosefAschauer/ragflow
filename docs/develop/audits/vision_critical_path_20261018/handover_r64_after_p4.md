# Handover R64: P4 passed, next the re-vendor round, then P5 (written 2026-11-04)

Supersedes R63. P3 (stub) and P4 (cloud, 3 real calls) passed (`artifact_enrichment/p3_a2/results.md`,
`artifact_enrichment/p4_a2/results.md`). The lab is back to its default state: `chat_model: stub`, no cap, no
forwarder or cloud-chat network, ingestor on its default networks without the key, 0 enrichment rows, 0 decisions.

## Next
1. **Re-vendor round** (agreed with the prod session 2026-11-04: after P4, before P5). The lab vendor tree is at fork
   `9b5b74784` (2026-10-27); pending fork fixes: RC-42, RC-40/41, RC-45, RC-34, RC-46/47 (collapses the lab's
   bounded_adjudicator wrapper), RC-12 (d-core `22bb64331`, invariant 230: adds `Knowledgebase.structure_published`,
   the API server must migrate before the executors run new code), RC-36/37/38, RC-43/44, RC-51, RC-48 (confirm no
   gap). Send the prod session the list of what is taken. 216-230 are not deployed in production.
2. **P5** per `artifact_enrichment/tcm_grouping_plan.md` (TCM switch and re-parse, then step 6 Psychology; operator
   go). Step 4's A3 estimate = Σ `candidates` over the step-3 capped rows; reuse `p4_a2/p4_a2_cloud.sh` (arm/raise
   split, auto-off, 2N ≤ cap).

## From the prod session (2026-11-04)
- RC-35 B is not in the fork yet; it sends the commit id. Until then the lab keeps primary-key order (F-Q-10).
- Evidence unit (section group = one grounding unit, glued page panels, per-dialog "max pages glued per panel",
  default 3): one design; the lab ports the fork RFC `docs/develop/rfc_section_evidence_unit.md` (not written yet).
  Fork enumeration `prodbug_round4_20261025/enum_evidence_unit.md` r3 (fork `36449962a`): §3 text path, §4 grounder
  sites G1-G25, §6 answer decoration, reference serialization and turn state A0-A5c (re-check all of them, incl. bare
  numeric slice caps, at port time); the RFC waits on the operator. §5 the lab's Go facts (Go passes the ranked package through; the setting
  needs Go dialog API + web plumbing; whether the Go handler validates `llm_setting` keys is still open).
- RC-49 port: queued on the prod side behind its r20 list; it takes the file list from the register.

## Still open
- Operator: read the billed count for P4 on the OpenRouter activity page (2026-11-04 22:18–22:20 UTC).
- Check whether production can store RC-106's literal `\n`; fix `acceptance/a1_accept.sh` for `api_token.user_id`.
- Operator decision: remove `vlm_dry_run` from the contract or give it a trigger.
- Single-file bind mounts outlive a checkout (P3 results "Open").
