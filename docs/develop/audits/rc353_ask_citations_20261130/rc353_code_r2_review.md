Reviewer: codex gpt-6.2-sol (profile: default; binary 0.172.0)
Scope: /home/jo/rf/ragflow_go-rc353, `git diff 20ead6bf0..71b6ad5f1` (fix 4671452c3, tests/evidence 71b6ad5f1). Round 2 of 2 (final).
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/15c62b21-a001-4645-a388-d5646d720fd2/scratchpad/codex_rc353_r2.out
Tree after Codex: no tracked change (only the untracked .codegraph/ and .serena/ already noted in r1).

## Verdict
SHIP. Codex said DO NOT SHIP. I overrode it for this reason:
- The one MAJOR it raised is the SereneDB refill decoder. That gap exists in code this branch does not touch. Before RC-353, chat on SereneDB already ran this refill and lost the vector the same way.
- The F2 regression, the engine skip, is gone.
- Nothing introduced by this round is above MINOR.

The remaining gaps below should be registered, not fixed in another round.

## Impact checked
Codex ran `codegraph callers|impact|node`. I re-checked the reach by reading the call sites.

| Symbol | Reach |
|---|---|
| `NewAskEmbeddingResolver` | Built once in api startServer (server.go:323), then injected into AskService. AskService.run calls it before RetrievalTest. Both `/searchbots/ask` and `/searches/:id/completion` reach it. |
| `HydrateChunkVectors` | Callers: AskService.hydrateChunkVectors (ask_service.go:380) and chat decorateAnswer (chat_pipeline.go:~3123). It writes the vectors into the in-memory chunk maps. |
| `stripMarkup`, `pyUnescape`, `pyDroppedCharRef` | Reached through citationTextForChunk, from both the Ask and chat citation paths. |
| `errAskRetrievalFailed` | Ask resolver refusal, and AskService.run's generic retrieval-failure text. The wire text is unchanged ("retrieval failed"). |

## Round-1 status

| r1 # | Status | Evidence |
|---|---|---|
| 1 Access before binding | RESOLVED | ask_embedding.go:148-157 runs `CheckResource(OperationUse)` per dataset before `GetByIDs`. Identity is the same ctx RetrievalTest checks with: `UserIDFromContext`; the handler only overrides the model tenant. Every unusable dataset (missing, inactive, foreign) gets the same "retrieval failed". Pin TestSearchBotAskRefusesADatasetTheCallerCannotUse bites: kb-foreign has no model, so a read before the check would answer "Embedding model not found". |
| 2 Engine skip | RESOLVED, as a regression fix | Skip deleted (chat_pipeline.go). The new pin covers all four engine types and asserts that only signal-less chunks are read. The SereneDB decoder gap is separate and pre-existing; see finding A. |
| 4 Unescape parity | PARTIAL | Dropped code points, the `_charref` scan, `&#;`, `&#x;`, trailing `&`, `&amp` without `;`, surrogates and `&#99999999999;` all match CPython. Three classes still differ; see finding B. |
| 5 Pins | RESOLVED | TestAskCitesByTheHydratedVector: identical texts tie on tokens, and only the hydrated vector (q_2_vec, model width) gives `[ID:1]`. Chat pin asserts one attempted read. |
| 6 Mutation evidence | RESOLVED, minor caveat | Tally: 58 KILLED/test and 1 KILLED/panic, 0 BUILD, 0 SURVIVED. M52 and M53 are defined. Caveat: the classifier counts any `panic:` in the log as a kill, and does not check the exit status. Neither changes this run's outcome, because no SURVIVED or BUILD rows exist. |

## Findings

**A**
- UNIT: SereneDB vector refill
- VERDICT: MINOR (Codex said MAJOR)
- Status: pre-existing, VERIFIED by tracing
- REASON: on SereneDB the stored vector never reaches citation scoring, so Ask and chat there score on tokens only.
  - SereneDB stores `q_N_vec` as `FLOAT[n]` (serenedb/chunk.go:48).
  - `decodeValue` splits only the columns listed in `arraySet` (serenedb/common.go:188, 313-316). The vector column is not one of them, so it arrives as the literal "{1,0}".
  - `FetchChunkVectors` parses strings as tab-separated (nlp/retrieval.go:1435-1444), gets nothing, and the vector stays zero.
- Why pre-existing: the gap is in code this branch does not touch.
- Severity: MINOR because the lab runs Qdrant. It is a parity gap for upstream engines.
- SCOPE: the SereneDB decode of `q_*_vec`, or FetchChunkVectors accepting a PG array literal. Register it; not part of RC-353.

**B**
- UNIT: pyUnescape delegation
- VERDICT: MINOR
- Status: introduced by RC-353 (the new stripMarkup); not a regression against pre-branch behaviour, which had no markup stripping. VERIFIED: I ran a copy of pyUnescape against CPython.
- REASON: three reference classes still decode differently from CPython:
  - Go's numeric decoder wraps at int32: `&#4294967361;` gives "A" and `&#x110000000b;` gives "\v"; CPython gives "�" for both.
  - A one-digit decimal ref without `;` stays literal: `a&#9b` stays as written; CPython gives a tab.
  - Named refs missing from Go's table stay literal: `&nGt;` stays as written; CPython gives "≫⃒".
- Effect: only on chunk text that contains such references, and only on the token side of citation scoring.
- SCOPE: decode numeric refs in pyUnescape itself. Parse the number arbitrarily wide. Order the checks as CPython does: `_invalid_charrefs`, then surrogate or > 0x10FFFF → U+FFFD, then the dropped code points, then `chr`. The named-ref gap needs the html5 table, which is acceptable to leave registered.

**C**
- UNIT: Ask refusal text for a deleted or inactive KB
- VERDICT: MINOR
- Status: no change against pre-branch (before RC-353, RetrievalTest's use check gave "retrieval failed"); a fork-parity gap. VERIFIED.
- REASON: the use check now runs before the binding, so "The selected KB is not valid" is reachable only for an ID that passes `OperationUse` but is not `status=valid`. The fork answers "The selected KB is not valid" after its own `_accessible_kbs`. That is the price of closing the oracle.
- SCOPE: record the gap in the design or register; no code change needed.

**D**
- UNIT: permission query cost
- VERDICT: MINOR
- Status: new in this round. VERIFIED from source; latency not measured.
- REASON: the resolver repeats the per-dataset `CheckResource` that RetrievalTest (chunk/chunk.go:192) runs, and that search completion already ran before it (search.go:321). That adds about 2 SQL reads per dataset per Ask.
- SCOPE: optional. Pass the checked set through, or accept the cost.

## Remaining risk

| Risk | Type | Note |
|---|---|---|
| SereneDB citation vectors are lost (A) | pre-existing | Not lab runtime; register it |
| Unescape parity gaps (B) | introduced by RC-353, edge inputs only | Register, or fix the numeric half cheaply |
| Fork refusal text for an invalid KB (C) | fork-parity gap, no change against pre-branch | Record |
| Duplicate permission reads (D) | new cost | Not a correctness issue |
| Live behaviour not verified | — | Not verified in this read-only review: the upstream-kind acceptance, the real-DB permission path, and a historical mutation replay |

No tests or builds were run (read-only). The only thing executed was a throwaway copy of pyUnescape, compared against CPython in the scratchpad.
