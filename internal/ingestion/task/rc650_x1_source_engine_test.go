package task

import (
	"context"
	"strings"
	"testing"

	"ragflow/internal/engine"
	enginetypes "ragflow/internal/engine/types"
	"ragflow/internal/ingestion/knowledge_compile"
)

// recordingSearchEngine answers every Search with one source row and counts the searches.
type recordingSearchEngine struct {
	engine.DocEngine
	label    string
	searches int
}

func (e *recordingSearchEngine) Search(context.Context, *enginetypes.SearchRequest) (*enginetypes.SearchResult, error) {
	e.searches++
	return &enginetypes.SearchResult{
		Total:  1,
		Chunks: []map[string]interface{}{{"id": e.label, "doc_id": "document", "content_with_weight": "body of " + e.label}},
	}, nil
}

// RC-650 X1 P4: the dirty compile reads its sources from the source engine (the router), never from the compile
// store handle, which on the lab's router would address another collection.
func TestRC650X1P4_DirtyCompileReadsTheSourceEngine(t *testing.T) {
	previous := kcWiringDeps
	t.Cleanup(func() { kcWiringDeps = previous })
	request := knowledge_compile.WikiDirtyRequest{TenantID: "tenant", DatasetID: "dataset", DocumentID: "document"}

	t.Run("searches the source engine only", func(t *testing.T) {
		source := &recordingSearchEngine{label: "source"}
		compile := &recordingSearchEngine{label: "compile"}
		kcWiringDeps.SourceEngine, kcWiringDeps.Engine = source, compile
		rows, err := loadActiveSourceChunks(t.Context(), request)
		if err != nil {
			t.Fatal(err)
		}
		if len(rows) != 1 || rows[0]["id"] != "source" || rows[0]["text"] != "body of source" {
			t.Errorf("rows %v; want the source engine's row", rows)
		}
		if source.searches != 1 || compile.searches != 0 {
			t.Errorf("searches: source %d, compile %d; want 1, 0", source.searches, compile.searches)
		}
	})

	t.Run("a nil source engine is unavailable even with a compile engine", func(t *testing.T) {
		compile := &recordingSearchEngine{label: "compile"}
		kcWiringDeps.SourceEngine, kcWiringDeps.Engine = nil, compile
		_, err := loadActiveSourceChunks(t.Context(), request)
		if err == nil || !strings.Contains(err.Error(), "document engine is unavailable") {
			t.Errorf("err = %v; want the engine-unavailable error", err)
		}
		if compile.searches != 0 {
			t.Errorf("compile engine searched %d times", compile.searches)
		}
	})

	t.Run("init binds one non-router engine to both handles", func(t *testing.T) {
		e := &recordingSearchEngine{label: "e"}
		kcWiringDeps.SourceEngine, kcWiringDeps.Engine = nil, nil
		InitKnowledgeCompilerDeps(nil, e)
		if kcWiringDeps.SourceEngine != engine.DocEngine(e) || kcWiringDeps.Engine != engine.DocEngine(e) {
			t.Errorf("SourceEngine %v, Engine %v; want both %v", kcWiringDeps.SourceEngine, kcWiringDeps.Engine, e)
		}
	})
}
