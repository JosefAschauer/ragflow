# P4: A2 cloud on a throwaway (runbook, 2026-11-04)

Plan step P4 of `tcm_grouping_plan.md`. **Operator OK 2026-11-04 for at most 10 paid calls.** Lab only; the cloud
host is reachable only from the ingestor and only during `raise`..`revert`.

## Hard facts (verified 2026-11-04, main `5c63cdb83`, deployed binary `e5b865d8…`)

- The VLM `2c389cc2…` (`qwen/qwen3-vl-235b-a22b-instruct`, type 9) belongs to provider `OpenAI-API-Compatible`,
  instance `1f41ff0e…` with `base_url https://openrouter.ai/api/v1`: the sidecar builds `OpenAI_APICV` (GptV4) and
  calls `openrouter.ai:443`. Cloud mode reads the key from `/run/secrets/chat-model-api-key` (`forkrun/runner.go`
  `ChatKeyPath`, `requireChatKey`); the host file `config_go/secrets/chat-model-api-key` (the api's live chat key,
  production's stored string) is mounted only into the api today.
- Procedure `chat-cloud-egress` (`docker/compose.go-egress.yml` profile `cloud-chat`, L28): forwarder at
  172.31.250.2 on the internal network `ragflow-go-lab_cloud-chat`, uplink `ragflow-go-lab_cloud-chat-uplink`; not
  running, neither network exists. The api's own path (`answer-chat-egress` at 172.31.250.10) stays as it is.
- The ingestor gets the network, `extra_hosts openrouter.ai:172.31.250.2` and the key through a temporary override
  (`p4_a2/compose.ingestor-cloud.yml`; `docker compose config` merges it to 4 networks, 1 host mapping, 1 extra bind)
  and is recreated from `compose.go-app.yml` alone at revert (config hash `067d05ae…` today).
- No config watcher (`viper.WatchConfig` absent): the api keeps the config it loaded at start and is **not**
  recreated; only the ingestor reads `chat_model: cloud`. The live config is written in place (single-file bind
  mount).
- A done row does not persist the lane's stats (`forkrun/enrich.go` writes the fork's message on done; the sidecar's
  stderr is captured, not logged). On a fresh document with no decision row in the lab, every real call ends as a
  stored decision (errors fail the lane; one field per candidate, upserted; `no_crop` costs nothing and is not stored),
  so **counted calls = decisions stored ≤ N ≤ 10**. A counted call can hide more than one HTTP attempt (AsyncOpenAI
  `max_retries` 2 on 408/409/429/5xx and timeouts; the fork's in-body retry loop, `LLM_MAX_RETRIES` 5, on HTTP-200
  errors); most are unbilled errors, and the provider's activity page gives the billed count. Tokens per call are not
  observable on this path (gap).
- The ingestor sweeps once **at startup** and then every 30 s (`fork_document.go` `startForkPurgeSweep`): a recreate
  with a cap above the row's cap 0 starts the paid run at once. Hence `arm` (cloud, cap 0: `cappedBelow` 0 < 0 is
  false, nothing runs) gates the path, and `raise` only adds the cap.
- A retryable terminal (backend, sidecar or unexpected outcome) is re-queued by the next tick with a fresh cap, up to
  3 retries: run1 turns the cloud path off by itself on anything but done.
- L14 baseline on the default topology (`p4_a2/probe_baseline.txt`, 699 targets with ports derived from `docker
  ps`): only TCP 22 on the docker gateways is reachable (host sshd, T-c-3, pre-existing); the probe skips 22 on
  gateways only.
- P3 (same input) counted N = 3 candidates.

## Steps (`p4_a2/p4_a2_cloud.sh setup|run0|arm|raise|run1|revert|cleanup`)

1. **setup:** preflight (no active ingestion, no enrichment or decision row, forwarder and network absent, ingestor
   on its default networks without the key, stub current); token; throwaway dataset as in P3.
2. **run0 (stub, cap 0):** parse; row capped with `candidates N`; 0 stub requests.
3. **arm (no call possible):** require 0 < 2N ≤ 10 (a retry in the auto-off gap re-asks every candidate at most
   once more), a quiet lab (no active ingestion, no enrichment row but D's), no
   decision row, row0 still capped at 0; backup; both config variants built and diff-checked; strict stub
   **tripwire** run; forwarder up (`CHAT_CLOUD_HOST=openrouter.ai`, project `ragflow-go-egress`, only this service);
   `chat_model: cloud` without a cap; ingestor recreated with the override; every gate is a hard stop: config,
   network, host mapping, key presence (never its content), L14 probes (`openrouter.ai:443`, `model-egress:18080`,
   `chat-stub:18090`, `mysql-go:3306` reachable; every production container IP and gateway on every derived port, the
   api's forwarders .10/.18, public IPs and names blocked); then no change to the row and no decision over 35 s (more
   than one tick interval; safety rests on cap 0, not on this observation); the armed container id is saved.
4. **raise (paid run starts):** require the saved armed container id (arm passed every gate); quiet lab again; add
   the cap line (10); recreate the ingestor with the override. A failed read-back turns the cloud path off at once;
   otherwise raise execs run1 at once, so the auto-off watches the paid run.
5. **run1:** wait for the same row. On anything but done (or a timeout): logs saved, config restored, ingestor
   recreated from the base compose, with nothing in between. On done: stamped = `expected_version`, 1 ≤ decisions ≤ N,
   tripwire 0 requests, no failed dial in the forwarder log, quiet lab.
6. **revert (the plan's checklist):** end any stub run; restore the config; recreate the ingestor from
   `compose.go-app.yml` alone; read back (stub, no cap, default networks, no host mapping, no key, config hash =
   compose's); remove the forwarder (`rm -sf`, never `down`: the project also runs the api's and jina forwarders)
   and both cloud-chat networks; check the other forwarders are untouched; L14 probes with `openrouter.ai:443`
   blocked.
7. **cleanup:** delete the throwaway; 0 points, rows, decisions, inventory; delete the token. Afterwards: the
   operator reads the billed request count on the OpenRouter activity page.

Stop rules: any check failing in raise or run1 → revert, cleanup, stop. A row ending `lane: error`,
`unresolvable_model` or `exhausted` → the same. Evidence goes to `p4_a2/`.

## Review

- r1 codex gpt-6-astra: DO NOT SHIP, 2 blockers (paid calls before the probes; no auto-off), 4 should-fix, 4 nits;
  all fixed (`p4_a2/review_r1.md`, `review_r2.md`).
- r2 (final): SHIP WITH FIXES after R2-1..R2-3 (2N ≤ cap, raise chains run1, armed-id proof), R2-4..R2-6 applied.
  Remaining risk (operator): HTTP attempts per counted call are not enforced (SDK retries 2, fork in-body loop 5;
  pre-existing vendored behaviour, mostly unbilled errors; billed count read on the OpenRouter page); the retry race
  after a non-done run1 is bounded by 2N (6 for N = 3); other lab activity during arm..revert is only snapshot-checked.
