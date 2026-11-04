# Handover R63: P3 passed, next P4 (written 2026-11-04)

Supersedes R62. P3 (A2 stub) passed on a throwaway (`artifact_enrichment/p3_a2/results.md`, ledger entry "P3 (A2
stub on a throwaway) passed"). The lab is back to its pre-P3 state: no cap in `service_conf.go-lab.yaml`, 0
enrichment rows, throwaway and token deleted. The chat-stub container was recreated (it had run a stale
`chat_stub.py` since 2026-10-07; see results "First attempt").

## Next
1. P4 per `artifact_enrichment/tcm_grouping_plan.md`: cloud egress, **operator OK required, at most 10 paid calls**.
   On this excerpt the A2 run counted 3 candidates (3 calls). Reuse `p3_a2/p3_a2_stub.sh` as the base; the cloud
   variant needs `chat_model: cloud`, the key secret and the egress forwarder profile (`docker/compose.go-egress.yml`).
2. P5 (TCM switch and re-parse, then step 6 Psychology; operator go). Step 4's A3 estimate = Σ `candidates` over the
   step-3 capped rows.

Still open from R61/R62:
- tell the prod session which files the RC-49 port touches, and answer its re-vendor and RC-35 B question;
- check whether production can store RC-106's literal `\n`;
- fix `acceptance/a1_accept.sh` for `api_token.user_id`;
- operator decision: remove `vlm_dry_run` from the contract or give it a trigger;
- other single-file bind mounts outlive a checkout the same way the stub did (results "Open").
