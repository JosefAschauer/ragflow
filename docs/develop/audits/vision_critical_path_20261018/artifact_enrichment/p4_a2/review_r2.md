# P4 A2 cloud review round 2 (final), 2026-11-04 (draft; Codex r2 pending)
A = p4_a2/p4_a2_cloud.sh, R = p4_a2_cloud.md

## Fix verification
#1 arm/raise split: FIXED. arm writes conf.arm (no cap); cappedBelow 0<0 false (enrichment.go:592) AND even a run would make
   0 calls (bounded_adjudicator blocks at calls>=cap 0, canonical_enrich.py:512). All arm gates are `need`. Paid run starts only at raise.
   35 s tick: window recreate->A:191 = conf_live + probes (minutes) + 35 s, ticker 30 s after the startup sweep -> >=1 tick inside.
   Negative-only (a "left" row logs nothing), so it cannot prove a pass ran; the guarantee is the code above. OK.
#2 run1 cloud_off: FIXED with residual race (see R2-1, R2-2).
#3 documented R:25-28: OK.
#4 ips captured, >=5 gate, return 2: OK.
#5 ports derived; baseline 699 targets unexpected 0: OK. Script lists 172.31.250.9 as "uplink gw" (coordinator's note) — it is
   ragflow-go-lab_answer-chat's gateway (172.31.250.8/29); cloud-chat-uplink has no ipam, auto subnet (answer-chat-uplink got
   172.25.0.0/16). Harmless (probing .9 is still a valid block), uplink gw still unprobed (unroutable from the ingestor anyway).
#6 quiet: `echo "$(...)|active=..."` -> "${q%%|*}" is exactly "true" or "": OK.
#7 OK. #8 dial grep: golabegress logs "<date> <time> dial <target>: <err>" (main.go:70) -> ' dial ' matches; accept errors not covered.

## Codex r2 (gpt-6-astra, default profile): DO NOT SHIP; findings C1-C3 below, verified/adjusted.

## Findings r2
R2-1 Should-fix (pre-existing, incompletely fixed) A:162, A:206-213 [Codex C1, adjusted]: cloud_off narrows but cannot close the race.
   Retryable terminal -> re-queue at the next 30 s tick; detection <=10 s + MY + `docker logs` x2 + compose recreate + docker stop
   (StopTimeout unset -> 10 s, then SIGKILL). A retry can start and spend calls before the old ingestor dies; in the put-failure case
   nothing is settled, so the retry re-asks from candidate 1. Bound per started retry <= N. Gate `N <= CAP` allows N=10 -> 11+.
   Fix: gate 2N <= 10 (N <= 5; P3 measured N=3), so first run + one full retry stays <= 10. Codex's "ten calls then call eleven"
   scenario needs N=10; with N=3 it cannot happen.
R2-2 Should-fix (new by the split) A:192-202, R:51-53: the auto-off watcher lives in run1, but the paid run starts in raise. If
   run1 is not started immediately, a non-done terminal is re-queued (up to 3 times, fresh cap each) before anyone watches; wait_row
   then waits for a LATER terminal. Fix: raise execs the run1 body itself (or `exec bash "$0" run1` at its end on success).
R2-3 Should-fix (regression) A:194-196 [Codex C2]: raise accepts the armed state without proof arm's gates passed (a probe failure at
   A:189 leaves conf.arm + network + key in place; raise's preconditions still pass). Fix: arm ends with
   `save ARMED "$(docker inspect -f '{{.Id}}' $ING)"`; raise needs ARMED == current container id (and clears it).
R2-4 Low (regression, wording) A:190, R:50 [Codex C3, downgraded from Medium]: the 35 s sleep is a timed no-change observation, not
   evidence of a sweep pass (a "left" row logs nothing). Safety does not depend on it: cappedBelow 0<0 and the sidecar's cap-0
   block (canonical_enrich.py:512) both hold. Fix: reword ("no change over >=1 tick interval").
R2-5 Nit A:211: forwarder log capture runs before cloud_off although the comment says cloud off "before anything else"; the forwarder
   survives cloud_off, so capture it after. Also in the not-done path /ragflow-go/logs/* (A:217) is read from the NEW container.
R2-6 Nit A:90: 172.31.250.9 is answer-chat's gateway, not cloud-chat-uplink's (auto subnet, e.g. answer-chat-uplink = 172.25.0.0/16).
   Still a valid block target; label it correctly.

## Remaining risk
- HTTP attempts per counted call (SDK max_retries 2 + fork in-body loop 5): PRE-EXISTING (vendored fork behaviour), documented, not
  enforced; billed count only observable afterwards on the OpenRouter page. Operator decision.
- Retry race after a non-done run1 (R2-1/R2-2): PRE-EXISTING mechanism (sweep), narrowed by the fixes; bounded by 2N with R2-1/R2-2 fixed.
- New uploads/config changes by another lab user during arm..revert would run TOC chat in cloud mode (not under the VLM cap):
  PRE-EXISTING, mitigated by quiet() snapshots only.
- R2-3: REGRESSION introduced by the split; procedural mitigation only (runbook "always revert after arm").
- Host sshd reachable on docker gateways (T-c-3): PRE-EXISTING, out of scope.

## Verdict
SHIP WITH FIXES (R2-1..R2-3; R2-4..6 optional). Codex says DO NOT SHIP; its blocking scenario requires N=10 and is closed by the
N<=5 gate plus R2-2; the HTTP-retry residual is an operator call, not a script defect.
