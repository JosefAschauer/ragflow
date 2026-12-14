package wiki

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"testing"

	"ragflow/internal/ingestion/component/knowledge_compiler/common"
)

// RC-650 X6 P6.11c: the active state the compile returns carries the hash of
// the payload it read under its key, taken before the compile changed it.
func TestRC650X6P11c_ActiveStateReportsTheHashOfThePayloadItRead(t *testing.T) {
	newPipeline := func(store *claimGuidanceCacheStore) *wikiPipeline {
		return &wikiPipeline{
			ctx: t.Context(), deps: common.Deps{Chat: &claimRequestChat{}, WikiMapVersions: store},
			param: common.Param{TemplateID: "tpl-x6", Language: "English", TemplateConfig: map[string]any{}},
			inputs: common.Inputs{
				Chunks:          []common.Chunk{{ID: "c1", Text: "Alpha exists."}},
				VariantSpecific: map[string]any{"parser_config": map[string]any{}},
			},
			docID: "doc-1", tenantID: "tenant-1", datasetID: "kb-1", llmID: "llm-1",
		}
	}
	run := func(store *claimGuidanceCacheStore) (*wikiPipeline, *common.WikiMapActiveState) {
		t.Helper()
		p := newPipeline(store)
		if err := p.runMap(); err != nil {
			t.Fatal(err)
		}
		state, err := p.buildActiveMapState(nil)
		if err != nil || state == nil {
			t.Fatalf("buildActiveMapState: %v, %v", state, err)
		}
		return p, state
	}
	t.Run("stored payload", func(t *testing.T) {
		// The key is the same for every run of this scope: learn it first.
		probe, _ := run(&claimGuidanceCacheStore{activeStates: map[string][]byte{}})
		// A stored state with a chunk entry that is not in the inputs: the state
		// this run produces differs from it, so a hash of the produced state
		// cannot equal the hash of the stored bytes.
		stored, err := json.Marshal(wikiMapActiveSnapshot{Chunks: map[string]wikiMapActiveChunk{"c-not-in-inputs": {Key: "k9"}}})
		if err != nil {
			t.Fatal(err)
		}
		store := &claimGuidanceCacheStore{activeStates: map[string][]byte{probe.activeStateKey: stored}}
		_, state := run(store)
		sum := sha256.Sum256(stored)
		if want := hex.EncodeToString(sum[:]); state.BaseSHA256 != want {
			t.Fatalf("BaseSHA256 = %q, want %q", state.BaseSHA256, want)
		}
		produced, err := json.Marshal(state.Payload)
		if err != nil {
			t.Fatal(err)
		}
		if string(state.Payload) == string(stored) || len(produced) == 0 {
			t.Fatal("the fixture's stored state equals the produced one")
		}
	})
	t.Run("no stored state", func(t *testing.T) {
		_, state := run(&claimGuidanceCacheStore{activeStates: map[string][]byte{}})
		if state.BaseSHA256 != "" {
			t.Fatalf("BaseSHA256 = %q, want empty", state.BaseSHA256)
		}
	})
}
