Reviewer: codex gpt-6.2-sol (profile: default; Codex 0.173.0, one session, exit 0, read-only sandbox)

Reviewed bytes: docs/develop/audits/vision_critical_path_20261018/w1/l14_probes.sh, sha256 b47c2197...17b51eb. The hash was identical at the start and at the end of the review.
Note: the shared /tmp/ragflow-go-review.patch held a compose diff, not this script (another session overwrote it). Codex saw this and reviewed `git diff` directly. My copy of the diff is in the scratchpad as u3n.patch.

## Impact checked
- Script, not Go, so CodeGraph does not apply. Codex used rg across docs/ and scripts/; I used grep.
- Callers that run it:
  - docs/develop/go_lab_rebase_prompt.md:709 (runbook: `--before`, then the default mode).
  - handover_20261201d_lab_next.md:73 (mention only).
- vision_sidecar/harness/w2a_step0.py:102-112 only cites W1's recorded set as a constant. It does not run the script or parse its output.
- Nothing parses the old `exit=$rc` line or relies on the old exit code. The new codes are 0, 1 and 2 (usage).
- Helper: vision_sidecar/harness/egress_probe.py:13-24. TCP connect only. An OSError (resolver failure included) counts as blocked. A target listed in both lists counts as expect.
- Codex reported no edits. The `git status` changes during the run are the lead's own files (go_lab_rebase_prompt.md, queries/xl_u3d_*.py), not the reviewed script.

## Findings

UNIT: F1 after-mode gating pass rests on the exit code alone
VERDICT: FIX (Medium; Codex said High, downgraded because it needs a broken stdin attach to trigger)
REASON: After mode sets gate_ok from `grc = 0` only. An exec that runs zero checks and exits 0 still passes. `gfail` is parsed but never checked in after mode.
EVIDENCE:
- l14_probes.sh:150 `[ "$grc" = 0 ] && gate_ok=1`
- l14_probes.sh:145 parses gfail.
- Reproduced here: `printf '' | python3 -B -` exits 0. If `docker exec -i` delivers empty stdin, the run prints result=PASS with no TLS or liveliness check run. That is the "gating check silently dropped" case in question (1).
SCOPE: line 150 only. Fix: `[ "$grc" = 0 ] && [ "$gfail" = 0 ]`. Optionally also require 3 TLS-OK lines and one `LITELLM-HEALTH 200` line in $gout.

UNIT: F2 LAN gateway discovery fails open on a route without `via`
VERDICT: FIX (Low on this host)
REASON: `awk '{print $3}'` assumes the form `default via X`.
- For a route like `default dev wg0 scope link`, $3 is `wg0`, so the targets become wg0:80 and wg0:443.
- Those fail to resolve, egress_probe counts that as blocked, and the line passes without probing any address.
- The spec says a block line is never dropped because its address is missing.
EVIDENCE:
- l14_probes.sh:69.
- egress_probe.py:16-19 counts an OSError as blocked.
- The host today has two `default via 192.168.178.254` routes, so the current runs are correct.
SCOPE: line 69 and its check at line 70. Fix: `awk '$2=="via"{print $3}'` and fail discovery if any entry is not an IPv4 literal.

UNIT: F3 pipeline status discarded in getent and ip route discovery
VERDICT: NOTE (Low, SUSPECTED as a real-world trigger)
REASON: `mapfile < <(... | sort -u)` ignores the exit status of getent and ip, so only an empty result fails.
- Codex's scenario is partial output (some addresses printed, then a timeout). getent prints a single NSS answer at once, so that is unlikely in practice.
- Empty or failed output is already caught at lines 66 and 70.
EVIDENCE: l14_probes.sh:65-66 and :69-70.
SCOPE: optional. Capture the output into a variable with `|| fail`, as lines 30-32 already do, then mapfile from the variable.

UNIT: F4 before-mode header undercounts api block targets
VERDICT: FIX (Low, evidence accuracy)
REASON: In `--before` the four U3 expects go to args as `--block` (lines 99-103) but are not added to BLOCK. The header at :107 therefore prints ${#BLOCK[@]} = 424, while the run probed 428 block lines.
EVIDENCE:
- l14_before.txt:2 says "424 blocked targets".
- Codex counted 428 `blocked` api lines.
SCOPE: line 107 (count the --block args) or add a "+4 U3 expects probed as blocked" note. Optionally amend the header line in the saved evidence.

## Verified clean
- (1) After mode, missing targets:
  - Uplink discovery runs once per forwarder (4). A failed `docker inspect` or an empty address gives FAIL (discovery) (lines 57-62).
  - The Go template `with index .NetworkSettings.Networks "<name>"` gives an empty string for a missing network, which is caught.
  - Empty getent output and an empty LAN_GW fail discovery.
  - The U3_FWD port-set lines and the HTTPS_HOSTS lines are fixed literals, so none can drop.
  - A non-zero `docker exec` or a timeout (124) on either TCP batch fails the run.
  - No api expect string also appears in BLOCK. In after mode the expects are hostnames (api.x.ai:443 and so on) and the BLOCK entries for those hosts are :80, IP literals, or the forwarder IPs minus their listen port. So the "expect wins" rule in egress_probe never masks a block line.
- Spec cells all present:
  - api: 4 expects; https hosts on :80; named port set minus the listen port on .26/.34/.42/.50; 192.168.178.70:4000.
  - ingestor: 3 hosts on :443, litellm-gateway:4000, 192.168.178.70:4000, each forwarder IP on its listen port.
  - both: uplink address on its listen port, :22 and :80; real IPv4 addresses on :443; 192.168.178.70 on :22 and :80; gateway on :80 and :443.
  - Gating: verified TLS with SNI and the default context, no request bytes; GET /health/liveliness must return 200.
  - PORTSET equals the spec list.
- (2) Before-mode pass condition is exactly what the spec asks:
  - U3 expects are probed as blocked.
  - Gating must give `grc = 1` and `gfail = 4` (string compare, so an empty gfail fails).
  - Every api and ingestor block line must pass.
  - The 3 existing L14 expects must stay reachable.
  - Uplink discovery is skipped and logged.
  - Extra strictness: getent and gateway discovery are required in before mode too. The spec only says they "still run".
- (3) Bash:
  - bash 5.1.16, so empty arrays under set -u are safe (UPLINK_IPS is empty in before mode).
  - `read -r a b c d <<<` splits the fixed records correctly with the default IFS.
  - Arrays are built in the parent shell; mapfile runs from process substitution.
  - The quoted heredoc inside $( ) parses and keeps the exit status. The before run produced gating output.
  - The `| grep -v` pipeline on the declared probes is non-gating by design.

## Remaining risk (not a diff defect)
- The spec allows a per-forwarder rollback (for example LiteLLM only). In that state the after mode cannot pass: its uplink discovery, expect and gating are all hard-wired to four forwarders. Neither mode describes a partial topology.
- Real-IP probes cover only the addresses getent returns on the host at run time. CDN rotation can leave other addresses unprobed. The spec accepts this.

## Tests touched
None. The script was not run, and the review made no container or Docker calls.

## Verdict
APPROVE WITH CHANGES. F1 (require gfail=0 in after mode) and F2 (require `via` and an IPv4 literal) are small, fail-open fixes. F4 is evidence accuracy. F3 is optional.

## Applied (lead, 2026-12-02)

F1 (after mode requires gating failures 0 and four success lines), F2 (gateway only from `via` routes, IPv4 check), F3 (getent and ip route exit status checked) and F4 (header counts the --block args) applied; `--before` re-run PASS (`l14_before.txt`, 428 api block targets).
