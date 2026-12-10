package agentic_rag

import (
	"context"
	"errors"
	"fmt"
	"reflect"
	"sort"
	"testing"

	"ragflow/internal/agent/runtime"
	"ragflow/internal/engine"
	enginetypes "ragflow/internal/engine/types"
)

// listingEngine is an engine without SearchByRegexp (qdrant's upstream
// store behind the router): Search applies the doc filter, the reading
// order, Offset and Limit, and reports the full Total. deliverAtMost, when
// set, caps the rows it ever returns while Total stays the full count.
type listingEngine struct {
	engine.DocEngine
	chunks        []map[string]interface{}
	deliverAtMost int
	requests      []*enginetypes.SearchRequest
}

func (e *listingEngine) GetType() string { return "qdrant" }

func (e *listingEngine) Search(_ context.Context, req *enginetypes.SearchRequest) (*enginetypes.SearchResult, error) {
	e.requests = append(e.requests, req)
	rows := keepByFilterKeys(e.chunks, req.Filter)
	sorted := append([]map[string]interface{}(nil), rows...)
	sort.SliceStable(sorted, func(i, j int) bool {
		return runtime.IntFromMap(sorted[i], "chunk_order_int") < runtime.IntFromMap(sorted[j], "chunk_order_int")
	})
	visible := len(sorted)
	if e.deliverAtMost > 0 && visible > e.deliverAtMost {
		visible = e.deliverAtMost
	}
	start := min(req.Offset, visible)
	end := min(start+req.Limit, visible)
	return &enginetypes.SearchResult{Chunks: sorted[start:end], Total: int64(len(sorted))}, nil
}

func documentChunks(n int) []map[string]interface{} {
	out := make([]map[string]interface{}, n)
	for i := range out {
		// Stored out of reading order.
		order := n - i
		out[i] = map[string]interface{}{"id": fmt.Sprintf("c%d", order), "content_with_weight": fmt.Sprintf("text %d", order),
			"doc_id": "d1", "docnm_kwd": "doc", "kb_id": "kb1", "chunk_order_int": order}
	}
	return out
}

func deepRead(t *testing.T, e engine.DocEngine) ([]runtime.RetrievalChunk, []runtime.RetrievalChunk, error) {
	t.Helper()
	adapter := NewGrepAdapter(e)
	ctx := kb1InTenantT(t)
	req := runtime.GrepRequest{DatasetIDs: []string{"kb1"}, DocScope: []string{"d1"}}
	index, err := adapter.ListDocumentChunkIndex(ctx, req)
	if err != nil {
		return nil, nil, err
	}
	ids := make([]string, len(index))
	for i, c := range index {
		ids[i] = c.ID
	}
	req.ChunkScope = ids
	full, err := adapter.FetchChunksByID(ctx, req)
	return index, full, err
}

// kb1InTenantT is the test context whose run resolves dataset kb1 to tenant t.
func kb1InTenantT(t *testing.T) context.Context {
	return WithDatasetTenants(t.Context(), map[string]string{"kb1": "t"})
}

func wantReadingOrder(t *testing.T, chunks []runtime.RetrievalChunk, n int) {
	t.Helper()
	if len(chunks) != n {
		t.Fatalf("read %d chunks; want %d", len(chunks), n)
	}
	for i, c := range chunks {
		if c.ID != fmt.Sprintf("c%d", i+1) {
			t.Fatalf("chunk %d = %s; want c%d in reading order", i, c.ID, i+1)
		}
	}
}

// U4: list_chunks on an engine without SearchByRegexp reads every chunk of a
// document within one window through Search, in reading order.
func TestDeepReadListsThroughSearchWithoutRegexp(t *testing.T) {
	e := &listingEngine{chunks: documentChunks(3)}
	index, full, err := deepRead(t, e)
	if err != nil {
		t.Fatal(err)
	}
	wantReadingOrder(t, index, 3)
	wantReadingOrder(t, full, 3)
	if len(e.requests) != 2 {
		t.Errorf("searches %d; want one per pass", len(e.requests))
	}
}

// U4c: a document with more chunks than one window is read across pages,
// nothing lost.
func TestDeepReadPagesPastOneWindow(t *testing.T) {
	n := deepReadFetchLimit + 5
	e := &listingEngine{chunks: documentChunks(n)}
	index, err := NewGrepAdapter(e).ListDocumentChunkIndex(kb1InTenantT(t),
		runtime.GrepRequest{DatasetIDs: []string{"kb1"}, DocScope: []string{"d1"}})
	if err != nil {
		t.Fatal(err)
	}
	wantReadingOrder(t, index, n)
	last := e.requests[len(e.requests)-1]
	if last.Offset != deepReadFetchLimit {
		t.Errorf("last page offset %d; want %d", last.Offset, deepReadFetchLimit)
	}
}

// U4d: an engine that reports a Total it does not deliver is an error, not
// a short list.
func TestDeepReadShortEngineIsAnError(t *testing.T) {
	e := &listingEngine{chunks: documentChunks(5), deliverAtMost: 3}
	if _, _, err := deepRead(t, e); err == nil {
		t.Fatal("short read passed as a short document")
	}
}

// U4b: grep with a real pattern on the engine without regexp stays
// ErrRegexpNotSupported and never lists.
func TestGrepWithoutRegexpStaysRefused(t *testing.T) {
	e := &listingEngine{chunks: documentChunks(3)}
	_, err := NewGrepAdapter(e).Grep(kb1InTenantT(t), runtime.GrepRequest{DatasetIDs: []string{"kb1"}, Pattern: "text 1"})
	if !errors.Is(err, runtime.ErrRegexpNotSupported) || len(e.requests) != 0 {
		t.Fatalf("grep = %v, searches %d; want ErrRegexpNotSupported and none", err, len(e.requests))
	}
}

// U3: the navigate_structure snippet pass names its datasets, so a router
// routes it like every id listing and snippets come back.
func TestStructureNodeLoaderScopesItsDatasets(t *testing.T) {
	e := &listingEngine{chunks: documentChunks(2)}
	got := structureNodeLoader(kb1InTenantT(t), e, []string{"kb1"}, []string{"c1", "c2"})
	if len(e.requests) != 1 || !reflect.DeepEqual(e.requests[0].KbIDs, []string{"kb1"}) {
		t.Fatalf("requests %v; want one naming kb1", e.requests)
	}
	if len(got) != 2 {
		t.Fatalf("snippets %v; want 2", got)
	}
}
