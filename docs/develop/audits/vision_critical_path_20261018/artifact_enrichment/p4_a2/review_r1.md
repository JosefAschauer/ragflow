# P4 A2 cloud review (runbook + script + override), 2026-11-04
Reviewer: codex gpt-6-astra (profile: default) + verification in-model. Codex verdict: DO NOT SHIP.
Paths: A = artifact_enrichment/p4_a2/p4_a2_cloud.sh, R = artifact_enrichment/p4_a2_cloud.md

## Blockers
B1 A:152-163 (R:33-39): paid work starts inside `raise`, before the probes. Ingestor startup runs sweepForkEnrichment at once
   (internal/ingestion/service/fork_document.go:296-297, then every 30 s); cap 10 > cap_used 0 -> SweepRow re-queues the capped
   row (forkrun/enrichment.go:592-593, 631) -> paid calls while `probe expect` is still running. A failed probe can't prevent spend.
   Also A:154-155 are `check`, not `need`: a failed forwarder / "other forwarders" check still writes the cloud config (A:156) and
   recreates (A:158). Fix: raise in two steps: (a) override + chat_model cloud, NO cap (cap 0 => capped row not eligible), probes
   and forwarder checks as `need`; (b) only then write the cap and recreate again (same override). The runbook's "paid only in run1" is then true.
   cappedBelow needs CapUsed < configuredCap; 0 < 0 is false, so step (a) leaves the row. Adjust the A:147 diff-count need (step a = 2
   changed lines, step b adds the cap). Step (a) does not exercise TLS end to end; the first real request is the paid one (acceptable).
B2 A:165-186 / R:48: no automatic stop after a non-done run1. A retryable terminal (backend/sidecar/timeout: enrich.go:414-442,469)
   is re-queued by the 30 s sweep with retry_count+1 and a FRESH per-run cap 10 (enrichment.go:652-683, MaxEnrichmentRetries=3)
   while cloud mode stays live until a human runs revert. Settled decisions are reused (SQL upsert per candidate, sql.go:110-125), so
   the extra cost is the unsettled/in-flight calls per retry; the 10-call bound holds only via N small, not via the cap.
   Worst case is (MaxEnrichmentRetries+1) x N = 12 for N=3: a decision put failure -> gateway 502 -> python logs and continues
   (canonical_enrich.py:485-489), all N calls made, none settled; Go classifies call.Backend as retryable (enrich.go:439-442);
   4 runs, fresh cap 10 each, nothing reusable. Low probability (lab MySQL failure), but it breaks the bound.
   Fix: run1, on any terminal other than progress 1 or on wait_row timeout, does as its next three actions: docker logs capture ->
   cat $BACKUP > $CONF -> recreate_ingestor (sweep ticks every 30 s, wait_row polls every 10 s). No N-based gate formula.

## Should-fix
S1 R:22-25, A:180-182: "calls = decisions <= N <= 10" counts adjudications, not HTTP requests. Per counted call
   (canonical_enrich.py:510-520) LLMBundle -> OpenAI_APICV.async_chat (cv_model.py:284-317) loops up to LLM_MAX_RETRIES=5 on
   HTTP-200 in-body errors, and AsyncOpenAI (cv_model.py:760, default max_retries=2) retries 408/409/429/5xx/timeouts/connection
   errors. fork_sidecar.env is [] so defaults apply. Mostly unbilled error replies, but a client timeout/reset after generation can be
   billed. Fix: state the residual; LLM_MAX_RETRIES=0 in fork_sidecar.env (child env = command.Env verbatim, caller.go:73) disables the
   fork loop only; the SDK's 2 retries stay (AsyncOpenAI built without max_retries) -> residual <= 3 HTTP attempts per counted call.
   That edit changes the A:147 diff count. Confirm on the OpenRouter activity page after run1.
   Soundness otherwise VERIFIED: a done row implies every call parsed to merge/split/abstain (parse failure = error = lane failure,
   artifact_enrichment.py:1081-1089,1193-1197) and every put succeeded (put failure -> recordBackend -> retryable, never done:
   forkindex/enrichment.go:620-628, enrich.go:439-442); one field per candidate (distinct member sets, upsert on kb,doc,field) -> one row.
   Runbook nit: "< 2 members ... not stored" is wrong (abstain IS stored, :1186) but unreachable (_emit rejects <2, :679-680).
S2 A:75-76: `for ip in $(timeout 60 docker network inspect ...)` drops the inspect's exit status; on failure/timeout the production-IP
   probes vanish and the remaining name probes (ragflow_test:9380, qdrant:6333...) pass trivially (DNS failure = OSError = "blocked",
   egress_probe.py:16-19). Fix: capture the IP list first, `need` it non-empty.
S3 A:77,80: port lists miss host-published production ports (docker ps today): 3300, 9382, 9384, 9385, 9001, 6334, 4180, 4181, 3010,
   3111, 8111 on the gateways; 80, 9382, 9384, 9001, 6334 on production IPs. Probably blocked anyway, but the probe claims "every
   production port". Fix: derive the published ports from `docker ps` / the network's containers.
S4 A:137-147: raise does not re-check "no active ingestion" (only setup does). Any document parsed or config-changed during the window
   (marker -> enrichment row) runs in cloud mode with cap 10 on the lab-wide config. Fix: re-check active ingestion and OTHER_ROWS
   (covers artifact_enrichment_backfill markers via LIKE) at raise, and again in run1 / revert as evidence that only D was billed.

## Nits
N1 A:201: CHAT_CLOUD_HOST not needed at rm (default interpolates); harmless.
N2 R:24: "<2 members ... not stored" wording (see S1).
N4 A:86: --expect openrouter.ai:443 proves only the forwarder's TCP accept (golabegress dials per connection, main.go:70);
   the forwarder's dial log after run1 is the route evidence.
N3 Uplink network gateway not probed: the ingestor has no route to it (all its networks internal), so it would be trivially blocked.

## Verified clean
- Egress up targets only chat-cloud-egress (no depends_on); other forwarders not selected; rm -sf + network rm scoped; revert
  disconnects the ingestor (recreate) before network rm. Base config hash target 067d05ae... (Codex rendered it).
- api unaffected: not recreated; --no-deps; no WatchConfig.
- Tripwire stub run is valid: cloud ChatEndpoint keeps api_base, no stub request expected.
- wait_row re-queue detection identical to P3 (ran OK). Config edit: sed \n produces 2 lines, diff count 3 correct.
- Forwarder log check: golabegress logs "forwarding <addr> -> openrouter.ai:443" (tools/golabegress/main.go:46).
- Gateways in the probe list match the ingestor's networks (172.20/.23/.24) + rf network 172.18 + bridge 172.17.
