# C2l live mutant: datasetPoint without lex_terms

`chunkstore.go.mutant` is `internal/engine/qdrant/chunkstore.go` at its integration-branch state (sha256 prefix
`f6e12d8ff37f9e35`) with one change: `datasetPoint` writes no `lex_terms` payload. It is overlaid read-only over the
real file inside the test container; the checkout is never edited. If `chunkstore.go` changes, regenerate the copy
from it with that single line changed, and update the hash here.

Expected: the baseline passes; under the mutant `TestChunkStoreLive*` fails at the C2l hybrid step (the lexical
filter on `lex_terms` matches nothing, so the hybrid search returns no lexical match).

Baseline:

```
GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision \
  timeout 2400 bash docker/go-lab-qdrant-it.sh -count=1 -v
```

Mutant:

```
BUILDER_EXTRA="--mount type=bind,src=/home/jo/rf/ragflow_go-u7/docs/develop/audits/unit7_create_form_20261117/c2l_live_mutant/chunkstore.go.mutant,dst=/src/internal/engine/qdrant/chunkstore.go,readonly" \
GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision \
  timeout 2400 bash docker/go-lab-qdrant-it.sh -count=1 -v
```

Both run from `/home/jo/rf/ragflow_go-u7`.
