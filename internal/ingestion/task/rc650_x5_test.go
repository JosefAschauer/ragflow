package task

import (
	"context"
	"os"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/engine"
	enginetypes "ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion"
)

// RC-650 X5: the post-run compile of a bound fork document.

// x5RowEngine answers Search with fixed rows and records every DeleteChunks
// condition; every other DocEngine method panics on the nil embedded interface.
type x5RowEngine struct {
	engine.DocEngine
	rows    []map[string]any
	deletes []map[string]any
}

func (e *x5RowEngine) Search(_ context.Context, req *enginetypes.SearchRequest) (*enginetypes.SearchResult, error) {
	end := min(req.Offset+req.Limit, len(e.rows))
	return &enginetypes.SearchResult{Chunks: e.rows[min(req.Offset, end):end], Total: int64(len(e.rows))}, nil
}

func (e *x5RowEngine) DeleteChunks(_ context.Context, condition map[string]any, _, _ string) (int64, error) {
	e.deletes = append(e.deletes, condition)
	return 0, nil
}

func x5Compiled(id string) map[string]any {
	return map[string]any{"id": id, "compile_kwd": "wiki", "type_kwd": "wiki_page"}
}

// TestRC650X5P514_StaleSetAndReconcile pins K6: the free staleCompiledIDs is the
// reconcile's former stale set, and the pipeline reconcile still deletes it.
func TestRC650X5P514_StaleSetAndReconcile(t *testing.T) {
	cases := []struct {
		name   string
		old    []string
		chunks []map[string]any
		want   []string
	}{
		{"all kept", []string{"a", "b"}, []map[string]any{x5Compiled("a"), x5Compiled("b")}, []string{}},
		{"some stale, old order kept", []string{"c", "a", "b"}, []map[string]any{x5Compiled("b")}, []string{"c", "a"}},
		{"none old", nil, []map[string]any{x5Compiled("a")}, []string{}},
		{"every old stale", []string{"a", "b"}, nil, []string{"a", "b"}},
		{"a source row with the same id does not keep it", []string{"a"}, []map[string]any{{"id": "a"}}, []string{"a"}},
		{"padded ids compare trimmed", []string{"a"}, []map[string]any{x5Compiled(" a ")}, []string{}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := staleCompiledIDs(tc.old, tc.chunks); !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("stale = %v, want %v", got, tc.want)
			}
		})
	}

	t.Run("the pipeline reconcile deletes the same set by id and kb", func(t *testing.T) {
		eng := &x5RowEngine{}
		name := "doc"
		exec := &PipelineExecutor{
			taskCtx: &TaskContext{Tenant: entity.Tenant{ID: "t1"}, Doc: entity.Document{ID: "d1", KbID: "kb1", Name: &name}},
			deps:    &ingestion.Deps{Engine: eng},
		}
		old := []string{"c", "a", "b"}
		chunks := []map[string]any{x5Compiled("b")}
		if err := exec.reconcileDocumentCompiledProducts(t.Context(), old, chunks); err != nil {
			t.Fatal(err)
		}
		want := []map[string]any{{"id": staleCompiledIDs(old, chunks), "kb_id": "kb1"}}
		if !reflect.DeepEqual(eng.deletes, want) || !reflect.DeepEqual(staleCompiledIDs(old, chunks), []string{"c", "a"}) {
			t.Fatalf("deletes = %v, want %v", eng.deletes, want)
		}
	})

	t.Run("the reconcile still appends tombstones for what it deletes", func(t *testing.T) {
		// The community tree's chunkversion.AppendTombstones records nothing, so the
		// call itself is what the pin can see.
		body, err := os.ReadFile("pipeline_executor.go")
		if err != nil {
			t.Fatal(err)
		}
		src := string(body)
		start := strings.Index(src, "func (s *PipelineExecutor) reconcileDocumentCompiledProducts(")
		end := strings.Index(src[start:], "\n}\n")
		fn := src[start : start+end]
		if !strings.Contains(fn, "staleCompiledIDs(oldIDs, chunks)") || !strings.Contains(fn, "chunkversion.AppendTombstones(ctx, s.deps.DB, s.taskCtx.Doc.KbID, s.taskCtx.Doc.ID, version, staleIDs[start:end]") {
			t.Fatalf("the reconcile no longer takes its set from staleCompiledIDs or no longer tombstones it:\n%s", fn)
		}
	})

	t.Run("loadCompiledState lists compile rows and skips navigation rows", func(t *testing.T) {
		eng := &x5RowEngine{rows: []map[string]any{
			x5Compiled("a"),
			{"id": "src"},
			{"id": "nav", "compile_kwd": "dataset_nav"},
			{"id": "t", "compile_kwd": "structure", "compilation_template_kind_kwd": "structure"},
		}}
		ids, variants, _, err := loadCompiledState(t.Context(), eng, "t1", "kb1", "d1")
		if err != nil {
			t.Fatal(err)
		}
		if !reflect.DeepEqual(ids, []string{"a", "t"}) || !reflect.DeepEqual(variants, []string{"structure", "wiki"}) {
			t.Fatalf("ids %v variants %v", ids, variants)
		}
	})
}
