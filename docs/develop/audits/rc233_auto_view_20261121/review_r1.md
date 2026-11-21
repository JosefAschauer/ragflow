# RC-233 design review r1 (sol, gpt-6.2-sol; checked by the reviewer agent and by the main session)

Codex verdict REWORK. After checking against the code: **SHIP WITH FIXES**, with no architecture change.

| # | Sev | Finding | Handling in design r1 |
|---|---|---|---|
| 1 | Medium | R3's `Maps.Get` is a probe call on a cache miss (`probe_cache.go:38-61`), retried for up to 30 s while a job holds the one worker. A failure would flip the Auto poll to `status:none` and stop polling (`refetchOnWindowFocus` off). | R3 gets a 2 s maps deadline. Not ready answers `auto_ready:false`, and the web keeps polling on it. Pins G5, G6, W4. |
| 2 | Medium | A shared query key does not mean one poll: each observer has its own timer. The always-mounted Auto hook would poll while a named map is shown. | `poll`/`enabled` options, one polling observer per key. Pins W5, W6. Cost text corrected. |
| 3 | Medium | G2 and G7 resolved `astro`, which the fake maps (`[tcm, music]`) do not offer. Cells were missing: no group, named read with Maps nil or failing, R2 no-map with a Maps error, the moved `error:"boom"` check, G7's positive read. | Pin table rebuilt: G1-G11. |
| 4 | Medium (Codex: High) | Prod GET has no `KnowledgebaseService.accessible` check (`coverage_api.py:263-266`). The resolver would reveal another tenant's dataset domain. | Prod port note: add the check before resolving, plus a denial pin. |
| 5 | Low | A Detect `parser_config` error falls through to the document-meta fallback (`symbols.go:58-61`), so the design's "not resolved" claim was wrong. Select's text mentions a removed dataset-name rule (`symbols.go:142`). | Text corrected; both recorded as out of scope, pre-existing, for the register. |
| 6 | Low | Stale contract text: `fork_eval.go:279-280`, the hook doc comment, `wp9_design.md:473` R-d, u3 smoke checks. No deliberate two-tab gate. | Comments rewritten in the change. Recorded docs stay historical. W1 and the live gate cover the two-tab case. |
| 7 | Low | The start `onSuccess` fires on an HTTP-200 refusal. | Recorded, pre-existing, harmless. |

Refuted:
- "A pending GET survives invalidation": `invalidateQueries` cancels a pending refetch by default.
- "A `parser_config` error cannot resolve": Detect falls back to document meta (see 5).

Impact checked: GetCoverage and StartCoverage each have a single route (router.go:371-372). `Maps.Get` has two
readers, R2 and `Runner.gate`. `getCorpusCoverage` is called only by `use-corpus-coverage.ts` and its tests. No other
live no-map R3 client.
