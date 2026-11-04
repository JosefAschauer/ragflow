# P4 A2 cloud: results (2026-11-04)

Runbook `../p4_a2_cloud.md`, script `p4_a2_cloud.sh` (codex gpt-6-astra r1 DO NOT SHIP → fixed; r2 SHIP WITH FIXES →
applied; `review_r1.md`, `review_r2.md`). Operator OK: at most 10 paid calls; the residual (HTTP attempts per counted
call) accepted 2026-11-04 ("run as is"). Lab binary `e5b865d8…`, input `stux_p138-161.pdf`.

## Outcome: passed, 3 real provider calls

| Phase | Result (`evidence/`) |
|---|---|
| setup | preflight clean (no ingestion, enrichment or decision row; no forwarder or cloud-chat network; ingestor on its default networks without the key); throwaway in Joe's tenant |
| run0 (stub, cap 0) | parse 22:10–22:14 UTC; row `lane: capped (calls 0, reused 0, errors 0, candidates 3, cap 0)`; 34 group points; 0 stub requests |
| arm (cloud, cap 0) | forwarder `chat-cloud-egress` at 172.31.250.2 → `openrouter.ai:443`, other forwarders untouched; ingestor recreated with the override (cloud-chat network, `openrouter.ai` → .2, key present); L14 probes 0 unexpected (`openrouter.ai:443` reachable; every production IP and gateway on 29 derived ports blocked); row unchanged over 35 s, 0 decisions |
| raise + run1 (paid) | cap 10 at 22:18:20; the startup sweep re-ran the same row; done 22:19:31 (~70 s): progress 1, stamp `7.vlm1.f316c2c5b6` = `expected_version`; **3 decisions = 3 counted calls** (merge 2, split 1); 36 group points ("36 groups (2 VLM-formed)"); stub tripwire 0 requests; no failed dial in the forwarder log; lab quiet throughout |
| revert | config restored (stub, no cap); ingestor recreated from `compose.go-app.yml` alone: default networks, no host mapping, no key, config hash = compose's; forwarder and both cloud-chat networks removed; other forwarders untouched; L14 probes 0 unexpected with `openrouter.ai:443` blocked |
| cleanup | delete code 0; 0 points, rows, decisions, inventory; token deleted |

Compared with P3's stub (3 merges, 37 groups), the real model merged 2 candidates and split 1: 34 + 2 = 36 groups.

## Gaps

- **Billed count:** the counted calls are 3. HTTP attempts per call (SDK retries, the fork's in-body loop) are not
  observable here; the forwarder logs only failed dials (none). The operator reads the billed count on the OpenRouter
  activity page (key: the lab's copy of the live chat key; window 2026-11-04 22:18–22:20 UTC).
- **Tokens per call:** not observable on this path (the sidecar's stderr is captured, not logged; a done row stores
  only the fork's message). UNVERIFIED.
- `docker logs` of the ingestor were saved (`ingestor_logs.txt`); they carry no per-call lines.
