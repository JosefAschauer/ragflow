# Gate Q1 — slice Q1-e2 plan v2.2: fixes from review round 3 (2026-10-12)

This amends `q1e2_plan_v2.md` + `q1e2_plan_v2_1.md`, following review `review_q1e2_plan_v2_1.md` (REWORK, targeted:
blockers B1–B4, rules M1–M7). Each item replaces the text it names. Operator decisions, 2026-10-12:
- Option A: fix B1–B4 in the plan, then a narrow re-check.
- M2: "prod is idle".

## B1 — `q1e-lab-proxy` service (replaces v2.1 "`q1e-lab-proxy` service")
The service is checked against `q1e_qdrant_proxy.py:107-120` (subcommand `serve`; `--listen`, `--upstream`,
`--control <int>`, `--stores`, `--initial`, `--slow-ms`) and modelled on the `q1e-model` block
(`docker/compose.go-egress.yml:195-227`).
- Profile `q1e`. Image `ragflow-go-lab-app:local`, `pull_policy: never`, `restart: "no"`.
- Hardening: `read_only`, `user "1000:1000"`, `cap_drop [ALL]`, `no-new-privileges`, a `/tmp` tmpfs, and
  `mem_limit`/`cpus`/`pids_limit` like q1e-model.
- Entrypoint: `["/usr/bin/python3", "-B", "/q1e/q1e_qdrant_proxy.py", "serve", "--listen", "0.0.0.0:6333",
  "--upstream", "http://qdrant-go:6333", "--control", "18299", "--stores", "/stores"]`. Every class starts `off`
  (the default without `--initial`).
- Read-only bind mounts: `q1e_qdrant_proxy.py`, `q1e_common.py` and `egress_probe.py` under `/q1e/`. The store root
  `/home/jo/rf/ragflow_go/.runtime/q1e/stores` is mounted read-write at `/stores`.
- Network: the external `ragflow-go-lab_qdrant-go-private`, alias `q1e-lab-proxy`.
- Control is reached with `docker exec <container> /usr/bin/python3 -B /q1e/q1e_qdrant_proxy.py ctl --control 18299
  <verb> [arg]`. The control listener is bound to 127.0.0.1 inside the container.

## B2 — `leave` (replaces the `leave` ordering in v2 and v2.1)
- **The numbered list in v2.1 "`leave` order" is the only order.** In v2.1 "State file and journal", the sentence
  "`leave` undoes, in reverse order, exactly the steps whose `started` is set" becomes: "the `started` markers decide
  **which** numbered `leave` steps apply. A step whose `enter` counterpart never started is skipped. The order is
  always the numbered list."
- Mapping from `enter` step to the `leave` steps it needs:
  - DB changes → leave 1;
  - conf change → leave 2, and then leave 3 (recreate) even if the api recreate in `enter` never started;
  - api recreate → leave 3;
  - profile start → leaves 4 and 5;
  - ingestor stop → leave 6.

  Leaves 7–10 (topology assertion, probes, D, smoke) always run.
- `leave` writes its own `{step, started, done}` entries to the same log in `state.json`, and skips steps already
  done.
- Before removing anything, `leave` checks that it exists: steps 4 and 5 inspect the services and networks first,
  and treat "already gone" as done.

## B3 — probe lists (replaces the q1e-lab-proxy item in v2.1 "L14 probes `up`")
From q1e-lab-proxy, `ragflow-api:9380` and `:9381` are **expected**: the api is a peer on `qdrant-go-private` (alias
`ragflow-api`), and admin shares its namespace. Also expected are its other `qdrant-go-private` peers: qdrant-go,
mysql-go, kvrocks, minio and nats.

Blocked: the q1e-model and forwarder names and addresses, the jina-egress gateway, production hosts and the
internet.

M4 also applies: the api list also expects `model-egress:18080`. Every lab address is read with `docker inspect` at
run time rather than hard-coded, and the up-phase ingestor probe is the stand-in.

## B4 — conf backup and conf change (replaces v2 `enter` step 5 as a single step)
Four journaled steps:
1. **`conf_backup`:** copy the conf to `service_conf.go-lab.yaml.bak-<run>-q1e`, fsync it, and check that its sha256
   equals `state.json`'s original. Mark it done only after that check passes.
2. **`conf_change`:** marked started only after `conf_backup` is done. Write the window conf in place.
3. On restore (leave 2): check the backup's sha256 against `state.json` again **before** truncating the target.
   Write in place, then assert the sha256, mode 0640 and owner jo:jo.
4. A `leave` that finds `conf_backup` started but not done deletes the partial backup and leaves the conf untouched.
   `conf_change` cannot have started.

## M1 — smoke evidence (replaces v2.1 "Smoke")
The smoke runs in a window on every server: q1e-model and q1e-lab-proxy `record` into throwaway stores
`SMOKE.<run>` and `SMOKEM.<run>`, case `smoke`. Its pass criteria:
- the API answers code 0 with chunks;
- both `end(smoke)` summaries have `failures == []` and no counter deltas;
- the occurrence records show at least one `/embed` and one `/pooling` with 2xx status on q1e-model, and at least
  one `points/query` with 2xx status on q1e-lab-proxy.

The throwaway stores are listed in the run record. Process counters alone are not evidence: an upstream 4xx/5xx
counts as `forwarded`.

## M2 — production idle (amends v2.1 "Shared runtimes and production idle")
The operator states that production is idle, including interactive use (2026-10-12). Two checks are run and
recorded before every phase:
- the production-wide `task` predicate, with the age cut removed: no row with `progress >= 0 AND progress < 1`
  regardless of `update_time`;
- a count of rows with NULL `update_time`, also recorded.

The heartbeat read from Redis is not added. Any non-terminal row stops the run and is reported.

## M3 — D before the ingestor restarts (amends v2.1 `leave` order)
Lab digest `D_after` is taken right after leave 5, before the ingestor starts (leave 6). The order becomes 1-5, D,
6, topology, probes, smoke, remove `state.json`.

## M5 — end retries (amends v2 "Driver")
The driver never re-sends `end(k)` after a control timeout, which fails the run (contract rule 4, amended). On a
500 `control_error`, the driver aborts the run and leaves the window open for `leave`. It does not retry, which is
stricter than the contract allows. The report records this.

## M6 — rerank in P4 (amends v2.1 "Driver")
In P4, rerank is `replay` from `M.<run>` on both sides: q1e-model (lab) and q1e-model-host (production). This is
gated per `q1e_plan_v2_1.md` "Gate (a) and phases".

## M7 — lab model columns (amends v2.1 "Reranker rows and the pre-P1 check")
- The lab `tenant_model` has `model_name`, `provider_id`, `instance_id`, `model_type`, `status` and `extra`
  (`internal/entity/tenant_model.go:20-27`).
- The reranker row is stored with `model_name` `jinaai/jina-reranker-m0___VLLM`.
- The served `max_tokens` comes from `extra.max_tokens`, else the catalog default (`route/models.go:161-189`).
  `needs_key` comes from the instance key (`route.go:534`).
- The pre-P1 check compares the served values with the fork config built from row 98.
- The new `tenant_model_provider` row (`VLLM`; unique per `tenant_id` + `provider_name`) is journaled with the
  instance and model rows.

## Addendum after the narrow check (`review_q1e2_plan_v2_2.md`: B1, B3, B4, M3, M5, M6 and M7 resolved; B2 partial through NEW-1)
The fix for NEW-1 is written here without a further review round, because the slice's code review checks it.

**Final `leave` list (replaces every earlier numbering; NEW-1, NEW-4).** Each step is journaled `{step, started, done}`.

| # | step | runs when | skipped when | if it fails |
|---|---|---|---|---|
| L1 | Restore the DB from the journal | `db_change` started | otherwise | — |
| L2 | Restore the conf in place (sha256 of the backup checked first) | `conf_change` started | otherwise; a partial backup from `conf_backup` alone is deleted | — |
| L3 | Recreate `api admin` without the override | `conf_change` or `api_recreate` started | otherwise | — |
| L4 | `rm -sf` the four named q1e services | `profile_start` started | already gone (counts as done) | — |
| L5 | `network rm` both q1e networks | `profile_start` started | already gone (counts as done) | — |
| L6 | Take `D_after` and compare it with `D_before` | the `D_before` step is done | otherwise ("no D_before", recorded) | recorded as failed; does not stop L7 |
| L7 | Start the ingestor | `ingestor_stop` started | otherwise | — |
| L8 | Topology assertion; probes `down` | always | — | — |
| L9 | Lab smoke on all three datasets | always | — | — |
| L10 | Remove `state.json` | every applicable step is done and L6 passed | otherwise | — |

Probe targets that need the former q1e-lab-proxy and q1e-model addresses run only if those addresses were recorded
at `profile_start`.

**Smoke (NEW-2, NEW-3).** q1e-lab-proxy writes `SMOKEL.<run>` and q1e-model writes `SMOKEM.<run>`. **Every**
occurrence in both smoke windows must be 2xx; a canned 200 counts. Each window must also contain at least one
`/embed`, one `/pooling` and one `points/query`.

**Provider row (NEW-5).** `enter` first reads whether tenant `18ae692a…` already has a `VLLM`
`tenant_model_provider` row. If it does, the row is reused and journaled as a before-row, never inserted twice.

**Compose (implementer note from B1).** `compose.go-egress.yml` gains a top-level external network entry for
`ragflow-go-lab_qdrant-go-private`, which is `internal: true` (`compose.go-lab.yml:37-39`).

**P4 (M6 note).** A production-side replay `unknown` is reported as a gate (d) mismatch for that case.
