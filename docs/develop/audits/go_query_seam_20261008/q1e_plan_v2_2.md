# Gate Q1 — slice Q1-e plan v2.2: fixes from review round 3 (2026-10-11)

On top of `q1e_plan_v2.md` + `q1e_plan_v2_1.md`; review `review_q1e_plan_v2_1.md` (SHIP WITH FIXES: V1–V5, R1). Each item
replaces the text it names. Q1-e may start on this text.

## R1 — the production side's model server (measured; replaces v2's "publishes one port on 127.0.0.1")
Measured 2026-10-11 on Docker 29.1.3 with a throwaway container `-p 127.0.0.1:18999:8000`:
- on an `--internal` network only: the container runs and answers 200 inside, but `docker port` is empty and the host
  connection fails;
- on a normal bridge: published, and the host gets 200.

Both probe networks and containers were removed afterwards.

So `q1e-model` (internal networks only) is not reachable from the host. A non-internal bridge would give `q1e-model`
outbound internet access, so none is added. Instead:
- The production harness talks to a **second instance of the same program as a host process**, `q1e-model-host`,
  bound to `127.0.0.1:<port>`. It reads and writes the same on-disk stores (M, R) as the container: a host directory
  bind-mounted into `q1e-model`, with one writer at a time (the phases are sequential).
- `q1e-model-host` serves embeddings and the visual encode in `replay` only (P2 and P4; no embedding upstream). In
  P2 it serves rerank in `record-on-miss` against production's published reranker port on the host loopback. That is a
  read of a production service, approved under Q3, and the port must be measured in Q1-e1 (reviewer: 8002).
- The harness's socket allowlist is unchanged (8002 denied for the harness). The upstream belongs to
  `q1e-model-host`, a separate process whose only upstream is that port.
- Q1-e1 acceptance: `q1e-model-host` answers on `127.0.0.1`; `q1e-model` is unreachable from the host (as measured);
  the L14 probes as in v2.1.

## V2 — case windows (extends v2.1 "P4 replay on the production side")
Every matrix case has an id k. In P1, P2 and P4 the driver runs each case as:
1. `begin(k)` to each proxy and model server of the phase, waiting for every ack;
2. one retrieval request, waiting for the response;
3. `end(k)`.

Traffic outside a window fails the run. Stores are persisted per case (`L/k`, `P/k`, `M/k`, `R/k`), and P4 replays
case k from its own `L/k`, `M/k`. Ordering inside a case holds because there is one worker and one sequential driver,
and the worker finishes its gateway calls before its result frame. The production harness's start-up requests fall
in a `begin(startup)` window recorded once.

## V3 — the 10 s timeout rule (replaces v2.1 "Deviation row (N10)")
- Each case gets a flag from its P1/P2 attempt records: any Qdrant call above 10 s, any client timeout, any retry
  (per-call latency and attempt count are logged by both proxies).
- The flag qualifies that case's (a) result and its drift numbers. Production may have retried or swallowed a leg
  there.
- (d) keeps the case, unless its replay fails.
- If any case is flagged, the report brings the timeout question to the operator; L30 is not changed in Q1-e.

## V1 — `rerank_candidates_count` (replaces the v2.1 row)
| dialog | endpoint | note |
|---|---|---|
| `dialog.rerank_candidates_count` (column, default 64; `db_models.py:1496`, read at `dialog_service.py:1266,1526`) | `rerank_candidates_count` | verbatim; any page × size adjustment is recorded as an override |

## V4 — MySQL digests (replaces v2.1's `CONCAT_WS` form)
Per table: `SELECT COUNT(*), BIT_XOR(CRC32(JSON_ARRAY(<all columns>)))`. `JSON_ARRAY` keeps NULLs as `null` and
quotes strings, and BIT_XOR is order-independent. A second digest is taken over the same `JSON_ARRAY` rows in primary-key
order, via `SHA2(GROUP_CONCAT(... ORDER BY <pk> SEPARATOR '\n'), 256)`, with `group_concat_max_len` raised in the
session. Large tables (`document`, `file`, `task`) may use the first form only; this is recorded.

## V5 — usage citations (corrects v2.1)
`score_multimodal` writes at `llm_service.py:313`, `score_visual_query_images` at `332`.
