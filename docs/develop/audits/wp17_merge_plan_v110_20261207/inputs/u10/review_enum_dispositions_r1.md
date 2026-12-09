# U10 enumeration, sol r1 dispositions (2026-12-09, lead)

Review: `../../review_u10enum_sol_r1.md`. Codex gpt-6.2-sol 0.175.0, read-only, verdict **REVISE**. The md5 of
`.serena/project.yml` is unchanged in both trees.

| # | Verdict | Disposition |
|---|---|---|
| F1 | BLOCKER | **Accepted.** The lead verified `StatusError.Error()` prints the Qdrant body verbatim (`connector.go:47-48`, wp17). It also verified that the retained Qdrant v1.19.0 local-shard source imports `fs_err` (`audits/vision_critical_path_20261018/artifact_enrichment/p5/qdrant_src_v1.19.0/lib_collection_src_shards_local_shard_mod.rs:42-43`); `fs_err` errors name the file path. The WAL-to-REST-body step rests on the reviewer's reading. It is not fault-injected and is marked PLAUSIBLE, accepted. Consequence: C1 is a lab class that can carry a **filesystem path** (Qdrant-container paths) to S1, S3 and S4. **The PLAN §7 U10 fail state is hit: D6 goes back to review. No U10 code.** |
| F2 | BLOCKER | **Accepted (lead error).** R1 keeps `urlErr.Err`, so `*net.OpError` still prints `dial tcp <ip>:<port>` and `*net.DNSError` prints the host. The body-read error (`connector.go:113-116`) is unmapped, and the `StatusError` body is untouched. R1 is withdrawn. The redesign belongs to the D6 re-review (see below). |
| F3 | CHANGE | Accepted: S20 `CreateAgentSession` → `handler/agent.go:877-879`, upstream producers only. |
| F4 | CHANGE | Accepted: the S14 `ListDatasets` wrap carries the lab permission DB error (C2). S14 is not upstream-only. |
| F5 | CHANGE | Accepted: S1 and S3 add the router's `fork profile classification: <GORM>` (`fork_qdrant_router.go:221-239`, `:257-271`), and S3 adds `fork profile of dataset %s: %w` (`forkrun/purge.go:353-356`). The S4 class adds the C1 body. |
| F6 | CHANGE | Accepted: `PrecheckAddChunk` → `respondCodedError` moves from §4 to §1 as S21 (C2, the lab fork guard). The pre-merge tree masked it as "Failed to add chunk". |

## Register (2026-12-09)
- RC-611: C1, class B, rides along in U10 after the D6 re-review.
- RC-612: the fork `server_error_response` `repr(e)`, prod live, mirrored by X4; class C; relayed to prod.
- RC-613: X1/X2 storage bucket/key and document names; class C.
- X3, the agent retrieval tool: its content is C1, so RC-611 covers it.

## Input for the D6 re-review (lead proposal, not ruled)

Source-side shape: one lab site (the Qdrant client) instead of per-sink edits.
- **Wrapper type.** `send` wraps every failure (the `Do` error, the body read, a non-2xx reply, a bad envelope) in
  one error type. Its `Error()` prints `qdrant <method> <path>: <class>`. The class is `transport`, `timeout`,
  `HTTP <status>` or `invalid response`, and there is no host, address or body text. `Unwrap()` returns the original
  error, so `errors.Is`/`As` and `net.Error` callers keep working.
- **Logging.** The full detail is logged once, server-side, at the client.
- **Callers that branch on the text.** Grep for callers that match on Qdrant text (e.g. "not found" / "doesn't
  exist" in `StatusError.Body`) and give them a typed accessor before the text is dropped.
- **Pins.** Closed port, DNS failure, body-read cut, 500 with a body that contains a path. Each body pin's mutant
  re-adds the field to `Error()`.

The other option is per-sink redaction of S1, S3, S4 (and S14, S21 for C2). It touches upstream handler lines that
085 owns, which goes against D6's adopt-upstream ruling. The C2 class (DB driver text through lab permission and
fork-guard code) is the same class upstream exposes everywhere under D6. The lead proposes no redaction for C2.
