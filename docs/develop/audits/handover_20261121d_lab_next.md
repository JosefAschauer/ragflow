# Lab handover 2026-11-21 (d) → next lab session

Supersedes `handover_20261121c_lab_next.md`. The State section of `handover_20261121b_lab_next.md` still holds: lab
services, rollbacks, evidence tools, and the Go test and dataset notes. The lab runtime is unchanged since (c): web
`dist-7a704da19`; api, ingestor and admin on Go `81d4eca3`. This session is the only writer of the production bug
register.

## Since (c)

- Worktrees removed: `ragflow_go-rc229`, `-rc209`, `-g9`, `-u3gaps` (`-u2text` was already gone).
- **Register** (commits `6916fb30e`, `10ec449bf`, `ffc0dd307`):
  - RC-230 and RC-231 ownership, as prod's position (the operator has not ruled):
    - RC-230: prod writes the design and the lab vendors it.
    - RC-231: prod translates the 58 fork-form keys and the 13 `parserLabel.*` keys, and the lab ports them. The lab
      translates its own 25 `corpusGaps*` keys.
  - RC-232b/RC-236: the operator chose (a'). Prod's step 4 (fork `e263df250`) refuted the narrowed candidate. Next is
    the operator's choice among C6, C5 (prod recommends) and C2. The lab has nothing to port.
  - RC-237 filed (Low): stale map refusal text, wrong cause on a detection read error, and the lab R2 request-bound
    maps fetch. Parts (a) and (b) were sent to prod.
- **RC-233 design r2:** `audits/rc233_auto_view_20261121/design.md`. sol r1 and r2 both returned SHIP WITH FIXES, all
  applied (`review_r1.md`, `review_r2.md`). The review cap is reached.
  - R3 with no map means Auto, and the newest-of-any branch is deleted.
  - The lab's R3 reads `SymbolMapsCache.Cached()` and starts a detached, single-flight `RefreshAsync()`. It never
    calls the probe.
  - Web: the label comes from the Auto read; one poller per key; refetch on switching back to Auto.
  - Sent to prod (contract + `accessible` check on prod's GET); **waiting for prod's answer**.

## Next units

1. **RC-233 implementation**, on hold: prod has passed the contract to the operator for a ruling (prod message
   2026-11-21). Start only after prod confirms.
   - create a worktree `/home/jo/rf/ragflow_go-rc233` and run `codegraph init` in it;
   - load `production-change`;
   - pins G1-G11 and W1-W8, each mutation-tested;
   - review: sol on the diff, plus one narrow astra pass on `RefreshAsync` (single-flight, lifetime);
   - deploy: Go (api) and web; then the live smoke in the design.
2. RC-231: port prod's zh values when prod messages; translate the 25 `corpusGaps*` keys in the lab.
3. RC-230: review prod's design when sent, then vendor it.
4. RC-232b/RC-236: wait for the operator.
