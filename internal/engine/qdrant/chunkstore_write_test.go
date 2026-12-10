package qdrant

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"reflect"
	"slices"
	"testing"

	"ragflow/internal/engine/types"
)

const (
	u7Base = "ragflow_t1"
	u7DS   = "ds1"
	u7Coll = "chunks_ragflow_t1_ds1"
)

var bg = context.Background()

func vec4(a, b, c, d float64) []float64 { return []float64{a, b, c, d} }

// jsonChunk gives a chunk the value types a decoded request body has.
func jsonChunk(t *testing.T, m map[string]any) map[string]any {
	t.Helper()
	raw, err := json.Marshal(m)
	if err != nil {
		t.Fatal(err)
	}
	var out map[string]any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func storedPoint(t *testing.T, f *fakeQdrant, coll, chunkID string) *fakePoint {
	t.Helper()
	c := f.collections[coll]
	if c == nil {
		t.Fatalf("collection %s missing", coll)
	}
	id, _ := StorageID(chunkID)
	return c.points[fmt.Sprint(id)]
}

func mustInsert(t *testing.T, s *ChunkStore, chunks ...map[string]any) {
	t.Helper()
	if _, err := s.InsertChunks(bg, chunks, u7Base, u7DS, ""); err != nil {
		t.Fatalf("insert: %v", err)
	}
}

// C1p: ChunkStore called directly with an empty dataset id or a non-dataset
// base name refuses by name before any request.
func TestChunkStoreRefusesNonDatasetScope(t *testing.T) {
	s, f := newFakeStore(t)
	for _, scope := range []struct{ base, ds string }{
		{u7Base, ""}, {u7Base, "  "}, {"memory_m1", u7DS}, {"skill_t1", u7DS}, {"ragflow_doc_meta_t1", u7DS}, {"ragflow_t1_ds1_vision", u7DS}, {"chunks_ragflow_t1_ds1", u7DS},
	} {
		calls := map[string]error{}
		calls["create"] = s.CreateChunkStore(bg, scope.base, scope.ds, 4, "", "")
		_, calls["insert"] = s.InsertChunks(bg, []map[string]any{{"id": "c", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)}}, scope.base, scope.ds, "")
		calls["update"] = s.UpdateChunks(bg, map[string]any{"doc_id": "d"}, map[string]any{"available_int": 0}, scope.base, scope.ds)
		_, calls["delete"] = s.DeleteChunks(bg, map[string]any{"doc_id": "d"}, scope.base, scope.ds)
		calls["drop"] = s.DropChunkStore(bg, scope.base, scope.ds)
		_, calls["exists"] = s.ChunkStoreExists(bg, scope.base, scope.ds)
		_, calls["get"] = s.GetChunk(bg, scope.base, "c", []string{scope.ds})
		for method, err := range calls {
			if !errors.Is(err, ErrUnsupported) && !errors.Is(err, ErrScope) {
				t.Errorf("%s(%q, %q) = %v, want a named refusal", method, scope.base, scope.ds, err)
			}
		}
	}
	if len(f.calls) != 0 {
		t.Fatalf("refused calls sent requests: %v", f.routes())
	}
}

// C1a, C1d, C1q: the first insert with a vector creates the collection at
// that size, with the lexical sparse vector and the three payload indexes,
// and stores the point with kb_id, available_int 1, lex_terms and lexical.
func TestChunkStoreInsertCreatesAndStamps(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "c1", "doc_id": "d1", "kb_id": "other", "content_ltks": "alpha beta alpha", "q_4_vec": vec4(1, 0, 0, 0)})
	c := f.collections[u7Coll]
	if c == nil || c.denseName != "q_4_vec" || c.denseSize != 4 || c.sparse[lexicalVector] != "idf" {
		t.Fatalf("collection = %+v", c)
	}
	creates := f.callsTo("/collections/" + u7Coll)
	if len(creates) == 0 || creates[1].Body["on_disk_payload"] != true {
		t.Fatalf("create body: %+v", creates)
	}
	// C1q: the indexes are part of the layout; a result pin cannot see them.
	if want := map[string]string{"doc_id": "keyword", lexTermsField: "keyword", "available_int": "integer"}; !reflect.DeepEqual(c.indexes, want) {
		t.Fatalf("payload indexes = %v, want %v", c.indexes, want)
	}
	p := storedPoint(t, f, u7Coll, "c1")
	// The stamp is compared to the literal, so the version constant is pinned
	// at v2: leaving it at an earlier value fails here. A later spec change
	// must bump the constant and this literal together.
	if p.payload["kb_id"] != u7DS || p.payload["available_int"] != 1.0 || p.payload["id"] != "c1" || p.payload[lexSpecField] != "u7-lexical-2-fnv1a32" {
		t.Fatalf("payload = %v", p.payload)
	}
	if _, ok := p.payload["q_4_vec"]; ok {
		t.Fatalf("vector stored in payload: %v", p.payload)
	}
	if !reflect.DeepEqual(p.payload[lexTermsField], []any{"alpha", "beta"}) {
		t.Fatalf("lex_terms = %v", p.payload[lexTermsField])
	}
	if !reflect.DeepEqual(p.vectors["q_4_vec"], vec4(1, 0, 0, 0)) || p.vectors[lexicalVector] == nil {
		t.Fatalf("vectors = %v", p.vectors)
	}
}

// C1b: a chunk without id or doc_id is skipped; the others are written.
func TestChunkStoreInsertSkipsChunkWithoutIDs(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s,
		map[string]any{"doc_id": "d1", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "c2", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "c3", "doc_id": "d1", "q_4_vec": vec4(0, 1, 0, 0)},
	)
	if n := len(f.collections[u7Coll].points); n != 1 || storedPoint(t, f, u7Coll, "c3") == nil {
		t.Fatalf("stored %d points, want c3 only", n)
	}
}

// C1c, U5b: after a dense insert, chunks without a vector are stored without
// one: the four vectorless compile rows of C0 §3.5.
func vectorlessCompileRows() map[string]map[string]any {
	return map[string]map[string]any{
		"wiki contribution state": {"id": "wcs", "doc_id": "wiki_contribution:d1", "compile_kwd": "wiki", "type_kwd": "wiki_contribution_state", "scope_kwd": "doc", "source_doc_ids": []string{"d1"}, "content_with_weight": "{}", "available_int": 0},
		"kg_build_meta":           {"id": "kgm", "doc_id": "d1", "knowledge_graph_kwd": "kg_build_meta", "content_with_weight": "{}"},
		"merged product":          {"id": "mp", "doc_id": "d1", "compile_kwd": "graph", "content_with_weight": "x", "content_ltks": "x"},
		"wiki product":            {"id": "wp", "doc_id": "d1", "compile_kwd": "wiki", "type_kwd": "wiki_page", "title_tks": "page title"},
	}
}

func TestChunkStoreVectorlessRowsAfterDenseInsert(t *testing.T) {
	for name, row := range vectorlessCompileRows() {
		t.Run(name, func(t *testing.T) {
			s, f := newFakeStore(t)
			mustInsert(t, s, map[string]any{"id": "c1", "doc_id": "d1", "q_4_vec": vec4(1, 0, 0, 0)})
			mustInsert(t, s, row)
			p := storedPoint(t, f, u7Coll, row["id"].(string))
			if p == nil {
				t.Fatal("row not stored")
			}
			if _, ok := p.vectors["q_4_vec"]; ok {
				t.Fatalf("row got a dense vector: %v", p.vectors)
			}
		})
	}
}

// F7a, U5a (connector half): a batch without any vector into a missing
// collection is refused by name and creates nothing.
func TestChunkStoreVectorlessFirstWriteRefused(t *testing.T) {
	for name, row := range vectorlessCompileRows() {
		t.Run(name, func(t *testing.T) {
			s, f := newFakeStore(t)
			_, err := s.InsertChunks(bg, []map[string]any{row}, u7Base, u7DS, "")
			if !errors.Is(err, ErrStoreMissing) {
				t.Fatalf("err = %v, want ErrStoreMissing", err)
			}
			if len(f.collections) != 0 || len(f.callsTo("/points")) != 0 {
				t.Fatalf("requests: %v", f.routes())
			}
		})
	}
}

// C1e: a vector of another size into a collection with points is refused;
// into an empty one the collection is recreated at the new size.
func TestChunkStoreInsertOtherSize(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "c1", "doc_id": "d1", "q_4_vec": vec4(1, 0, 0, 0)})
	_, err := s.InsertChunks(bg, []map[string]any{{"id": "c2", "doc_id": "d1", "q_2_vec": []float64{1, 0}}}, u7Base, u7DS, "")
	if !errors.Is(err, ErrStoreSize) {
		t.Fatalf("err = %v, want ErrStoreSize", err)
	}
	if f.collections[u7Coll].denseSize != 4 || len(f.collections[u7Coll].points) != 1 {
		t.Fatal("collection with points was changed")
	}
	if err := s.CreateChunkStore(bg, u7Base, u7DS, 2, "", ""); !errors.Is(err, ErrStoreSize) {
		t.Fatalf("create at another size = %v", err)
	}
	if _, err := s.DeleteChunks(bg, map[string]any{"doc_id": "d1"}, u7Base, u7DS); err != nil {
		t.Fatal(err)
	}
	mustInsert(t, s, map[string]any{"id": "c2", "doc_id": "d1", "q_2_vec": []float64{1, 0}})
	if c := f.collections[u7Coll]; c.denseName != "q_2_vec" || len(c.points) != 1 {
		t.Fatalf("empty collection not recreated: %+v", c)
	}
}

// CreateChunkStore is idempotent at its size and accepts a concurrent create
// that won at the same size.
func TestChunkStoreCreateIdempotent(t *testing.T) {
	s, f := newFakeStore(t)
	for i := 0; i < 2; i++ {
		if err := s.CreateChunkStore(bg, u7Base, u7DS, 4, "naive", "English"); err != nil {
			t.Fatal(err)
		}
	}
	if n := len(f.callsTo("PUT /collections/" + u7Coll)); n != 1 {
		t.Fatalf("collection PUT %d times", n)
	}
	// Concurrent create: inspect says missing, the PUT answers 409.
	s2, f2 := newFakeStore(t)
	f2.collections[u7Coll] = nil
	delete(f2.collections, u7Coll)
	other := &fakeCollection{denseName: "q_4_vec", denseSize: 4, sparse: map[string]string{lexicalVector: "idf"}, indexes: map[string]string{}, points: map[string]*fakePoint{}}
	s2.AdmitCreate = func(context.Context, string, string) error {
		f2.collections[u7Coll] = other // the other writer wins between inspect and PUT
		return nil
	}
	if err := s2.CreateChunkStore(bg, u7Base, u7DS, 4, "", ""); err != nil {
		t.Fatalf("concurrent create at the same size: %v", err)
	}
	other.denseSize, other.denseName = 8, "q_8_vec"
	delete(f2.collections, u7Coll)
	if err := s2.CreateChunkStore(bg, u7Base, u7DS, 4, "", ""); !errors.Is(err, ErrStoreSize) {
		t.Fatalf("concurrent create at another size = %v", err)
	}
}

// R13 support: AdmitCreate runs before every creating request; its refusal
// creates nothing. An insert into an existing collection does not consult it.
func TestChunkStoreAdmitCreate(t *testing.T) {
	refusal := errors.New("no knowledgebase row")
	s, f := newFakeStore(t)
	s.AdmitCreate = func(_ context.Context, base, ds string) error {
		if base != u7Base || ds != u7DS {
			t.Errorf("admit(%s, %s)", base, ds)
		}
		return refusal
	}
	if err := s.CreateChunkStore(bg, u7Base, u7DS, 4, "", ""); !errors.Is(err, refusal) {
		t.Fatalf("create = %v", err)
	}
	if _, err := s.InsertChunks(bg, []map[string]any{{"id": "c", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)}}, u7Base, u7DS, ""); !errors.Is(err, refusal) {
		t.Fatalf("insert = %v", err)
	}
	if len(f.collections) != 0 || len(f.callsTo("PUT /collections/"+u7Coll)) != 0 {
		t.Fatalf("created despite refusal: %v", f.routes())
	}
	s.AdmitCreate = nil
	mustInsert(t, s, map[string]any{"id": "c", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)})
	s.AdmitCreate = func(context.Context, string, string) error { return refusal }
	mustInsert(t, s, map[string]any{"id": "c2", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)})
}

func deleteFixture(t *testing.T) (*ChunkStore, *fakeQdrant) {
	s, f := newFakeStore(t)
	mustInsert(t, s,
		map[string]any{"id": "a1", "doc_id": "dA", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "a2", "doc_id": "dA", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "b1", "doc_id": "dB", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "c1", "doc_id": "dC", "q_4_vec": vec4(1, 0, 0, 0)},
	)
	return s, f
}

func remainingIDs(f *fakeQdrant) []string {
	var ids []string
	for _, p := range f.collections[u7Coll].points {
		ids = append(ids, p.payload["id"].(string))
	}
	slices.Sort(ids)
	return ids
}

// C1f: each delete shape removes exactly its points and returns the count.
func TestChunkStoreDeleteShapes(t *testing.T) {
	for _, tc := range []struct {
		name      string
		condition map[string]any
		want      int64
		left      []string
	}{
		{"doc_id", map[string]any{"doc_id": "dA"}, 2, []string{"b1", "c1"}},
		{"doc_id list", map[string]any{"doc_id": []string{"dA", "dB"}}, 3, []string{"c1"}},
		{"id list", map[string]any{"id": []any{"a1", "c1"}, "kb_id": u7DS}, 2, []string{"a2", "b1"}},
		{"id list and doc_id", map[string]any{"id": []string{"a1", "b1"}, "doc_id": "dA"}, 1, []string{"a2", "b1", "c1"}},
		{"kb_id", map[string]any{"kb_id": u7DS}, 4, nil},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s, f := deleteFixture(t)
			n, err := s.DeleteChunks(bg, tc.condition, u7Base, u7DS)
			if err != nil || n != tc.want {
				t.Fatalf("delete = %d, %v; want %d", n, err, tc.want)
			}
			if got := remainingIDs(f); !slices.Equal(got, tc.left) {
				t.Fatalf("left %v, want %v", got, tc.left)
			}
			if c := f.callsTo("/points/count"); len(c) != 1 || c[0].Body["exact"] != true {
				t.Fatalf("count calls: %v", c)
			}
		})
	}
}

// C1g: an empty or null id list is an error and deletes nothing.
func TestChunkStoreDeleteEmptyIDList(t *testing.T) {
	for _, value := range []any{[]string{}, []any{}, nil, ""} {
		s, f := deleteFixture(t)
		f.reset()
		if _, err := s.DeleteChunks(bg, map[string]any{"id": value, "kb_id": u7DS}, u7Base, u7DS); err == nil {
			t.Fatalf("id=%#v deleted without error", value)
		}
		if len(f.calls) != 0 || len(remainingIDs(f)) != 4 {
			t.Fatalf("id=%#v: requests %v", value, f.routes())
		}
	}
}

func TestChunkStoreDeleteMissingCollection(t *testing.T) {
	s, f := newFakeStore(t)
	if n, err := s.DeleteChunks(bg, map[string]any{"doc_id": "d"}, u7Base, u7DS); n != 0 || err != nil {
		t.Fatalf("delete = %d, %v", n, err)
	}
	if len(f.callsTo("/points/delete")) != 0 {
		t.Fatal("delete sent to a missing collection")
	}
}

// An unknown condition value shape is refused by name, never dropped.
func TestChunkStoreUnknownConditionShape(t *testing.T) {
	s, f := deleteFixture(t)
	f.reset()
	for _, cond := range []map[string]any{{"doc_id": true}, {"doc_id": map[string]any{"x": 1}}, {"must_not": "x"}, {"exists": 3}, {"available_int": "1"}, {"doc_id": []any{1.5}}} {
		if _, err := s.DeleteChunks(bg, cond, u7Base, u7DS); !errors.Is(err, ErrUnsupported) {
			t.Errorf("%v: err = %v, want ErrUnsupported", cond, err)
		}
	}
	if len(f.calls) != 0 || len(remainingIDs(f)) != 4 {
		t.Fatalf("requests: %v", f.routes())
	}
}

// C1h, C1h2: availability by id[] and by doc_id is one payload write; the
// repeated id in the chunk API's new value changes neither point id nor
// payload.id.
func TestChunkStoreAvailabilityIsPayloadOnly(t *testing.T) {
	for _, tc := range []struct {
		name      string
		condition map[string]any
		newValue  map[string]any
		changed   []string
	}{
		{"id list", map[string]any{"id": []string{"a1", "b1"}}, map[string]any{"available_int": 0}, []string{"a1", "b1"}},
		{"doc_id", map[string]any{"doc_id": "dA"}, map[string]any{"available_int": 0}, []string{"a1", "a2"}},
		{"id, doc_id with repeated id", map[string]any{"id": "a2", "doc_id": "dA"}, map[string]any{"id": "a2", "available_int": 0}, []string{"a2"}},
		{"id in the new value never written", map[string]any{"id": "a2", "doc_id": "dA"}, map[string]any{"id": "other", "available_int": 0}, []string{"a2"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s, f := deleteFixture(t)
			before := map[string]any{}
			for id, p := range f.collections[u7Coll].points {
				before[id] = p.vectors
			}
			f.reset()
			if err := s.UpdateChunks(bg, tc.condition, tc.newValue, u7Base, u7DS); err != nil {
				t.Fatal(err)
			}
			if got := f.routes(); !slices.Equal(got, []string{"GET /collections/" + u7Coll, "POST /collections/" + u7Coll + "/points/payload"}) {
				t.Fatalf("requests = %v", got)
			}
			for id, p := range f.collections[u7Coll].points {
				want := 1.0
				if slices.Contains(tc.changed, p.payload["id"].(string)) {
					want = 0
				}
				if p.payload["available_int"] != want {
					t.Errorf("%v available_int = %v", p.payload["id"], p.payload["available_int"])
				}
				if sid, _ := StorageID(p.payload["id"].(string)); fmt.Sprint(sid) != id || !reflect.DeepEqual(before[id], p.vectors) {
					t.Errorf("point %s identity or vectors changed", id)
				}
			}
		})
	}
}

// C1i: a rename by doc_id rewrites the title fields and recomputes lex_terms
// and lexical from the merged payload.
func TestChunkStoreRenameRecomputesLexical(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s,
		map[string]any{"id": "a1", "doc_id": "dA", "title_tks": "old name", "content_ltks": "body", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "b1", "doc_id": "dB", "title_tks": "old name", "q_4_vec": vec4(1, 0, 0, 0)},
	)
	if err := s.UpdateChunks(bg, map[string]any{"doc_id": "dA"}, map[string]any{"docnm_kwd": "new.pdf", "title_tks": "new name", "title_sm_tks": "new name"}, u7Base, u7DS); err != nil {
		t.Fatal(err)
	}
	a := storedPoint(t, f, u7Coll, "a1")
	if a.payload["docnm_kwd"] != "new.pdf" || !reflect.DeepEqual(a.payload[lexTermsField], []any{"body", "name", "new"}) {
		t.Fatalf("a1 payload = %v", a.payload)
	}
	_, want, _ := lexicalOf(map[string]any{"title_tks": "new name", "title_sm_tks": "new name", "content_ltks": "body"})
	if !reflect.DeepEqual(a.vectors[lexicalVector], sparseMap(want)) {
		t.Fatalf("a1 lexical = %v, want %v", a.vectors[lexicalVector], sparseMap(want))
	}
	if !reflect.DeepEqual(a.vectors["q_4_vec"], vec4(1, 0, 0, 0)) {
		t.Fatal("dense vector lost")
	}
	if b := storedPoint(t, f, u7Coll, "b1"); !reflect.DeepEqual(b.payload[lexTermsField], []any{"name", "old"}) {
		t.Fatalf("b1 changed: %v", b.payload)
	}
}

// Review r1 finding 1: a lexical update (a rename) writes only the keys it
// changes. An availability switch (SwitchChunks' {available_int: 0}) that
// lands between the rename's read and its write survives; a removed key is
// deleted, not rewritten.
func TestChunkStoreLexicalUpdateKeepsAConcurrentWrite(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "a1", "doc_id": "dA", "title_tks": "old name", "content_ltks": "body",
		"pagerank_fea": 3, "q_4_vec": vec4(1, 0, 0, 0)})
	switched := false
	f.before = func(route string) {
		if route == "POST /collections/"+u7Coll+"/points/batch" && !switched {
			switched = true
			for _, p := range f.collections[u7Coll].points {
				p.payload["available_int"] = 0
			}
		}
	}
	if err := s.UpdateChunks(bg, map[string]any{"doc_id": "dA"}, map[string]any{"docnm_kwd": "new.pdf", "title_tks": "new name", "remove": "pagerank_fea"}, u7Base, u7DS); err != nil {
		t.Fatal(err)
	}
	a := storedPoint(t, f, u7Coll, "a1")
	if !switched || fmt.Sprint(a.payload["available_int"]) != "0" {
		t.Fatalf("available_int = %v (switched %v); want the concurrent 0 kept", a.payload["available_int"], switched)
	}
	if a.payload["docnm_kwd"] != "new.pdf" || a.payload["title_tks"] != "new name" || !reflect.DeepEqual(a.payload[lexTermsField], []any{"body", "name", "new"}) {
		t.Fatalf("rename not written: %v", a.payload)
	}
	if _, ok := a.payload["pagerank_fea"]; ok {
		t.Fatalf("removed key kept: %v", a.payload)
	}
}

func sparseMap(s Sparse) map[uint32]float64 {
	m := map[uint32]float64{}
	for i, idx := range s.Indices {
		m[idx] = s.Values[i]
	}
	return m
}

// C1j: a chunk edit by id with a new vector rewrites payload, dense and lexical.
func TestChunkStoreChunkEditRewritesVectors(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "a1", "doc_id": "dA", "content_ltks": "old text", "q_4_vec": vec4(1, 0, 0, 0)})
	if err := s.UpdateChunks(bg, map[string]any{"id": "a1"}, map[string]any{"content_with_weight": "New text", "content_ltks": "new text", "important_kwd": []any{"key phrase"}, "q_4_vec": []any{0.0, 1.0, 0.0, 0.0}}, u7Base, u7DS); err != nil {
		t.Fatal(err)
	}
	a := storedPoint(t, f, u7Coll, "a1")
	if a.payload["content_with_weight"] != "New text" || !reflect.DeepEqual(a.vectors["q_4_vec"], vec4(0, 1, 0, 0)) {
		t.Fatalf("payload %v vectors %v", a.payload, a.vectors)
	}
	if !reflect.DeepEqual(a.payload[lexTermsField], []any{"key phrase", "new", "text"}) {
		t.Fatalf("lex_terms = %v", a.payload[lexTermsField])
	}
	if _, ok := a.payload["q_4_vec"]; ok {
		t.Fatal("vector written into the payload")
	}
}

// C1k: {kb_id} -> pagerank_fea sets it on every point; {exists} -> {remove}
// removes the key (not null).
func TestChunkStorePagerankSetAndRemove(t *testing.T) {
	s, f := deleteFixture(t)
	if err := s.UpdateChunks(bg, map[string]any{"kb_id": u7DS}, map[string]any{"pagerank_fea": 7}, u7Base, u7DS); err != nil {
		t.Fatal(err)
	}
	for _, p := range f.collections[u7Coll].points {
		if p.payload["pagerank_fea"] != 7.0 {
			t.Fatalf("%v pagerank = %v", p.payload["id"], p.payload["pagerank_fea"])
		}
	}
	if err := s.UpdateChunks(bg, map[string]any{"exists": "pagerank_fea"}, map[string]any{"remove": "pagerank_fea"}, u7Base, u7DS); err != nil {
		t.Fatal(err)
	}
	for _, p := range f.collections[u7Coll].points {
		if _, ok := p.payload["pagerank_fea"]; ok {
			t.Fatalf("%v still has pagerank_fea = %v", p.payload["id"], p.payload["pagerank_fea"])
		}
	}
}

// C1l: an update with no clause is refused before any request.
func TestChunkStoreUpdateWithoutClause(t *testing.T) {
	s, f := deleteFixture(t)
	f.reset()
	for _, cond := range []map[string]any{nil, {}} {
		if err := s.UpdateChunks(bg, cond, map[string]any{"available_int": 0}, u7Base, u7DS); !errors.Is(err, ErrUnsupported) {
			t.Fatalf("%v: err = %v", cond, err)
		}
	}
	if len(f.calls) != 0 {
		t.Fatalf("requests: %v", f.routes())
	}
}

// C1m: when the vector write fails after the payload write, the error is
// returned; the same update re-run converges.
func TestChunkStoreUpdateSecondWriteFails(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "a1", "doc_id": "dA", "title_tks": "old", "q_4_vec": vec4(1, 0, 0, 0)})
	f.fail["PUT /collections/"+u7Coll+"/points/vectors"] = 1
	update := map[string]any{"title_tks": "new"}
	if err := s.UpdateChunks(bg, map[string]any{"doc_id": "dA"}, update, u7Base, u7DS); err == nil {
		t.Fatal("vector write failure swallowed")
	}
	_, stale, _ := lexicalOf(map[string]any{"title_tks": "old"})
	if a := storedPoint(t, f, u7Coll, "a1"); a.payload["title_tks"] != "new" || !reflect.DeepEqual(a.vectors[lexicalVector], sparseMap(stale)) {
		t.Fatalf("expected payload ahead of lexical: %v %v", a.payload, a.vectors)
	}
	if err := s.UpdateChunks(bg, map[string]any{"doc_id": "dA"}, update, u7Base, u7DS); err != nil {
		t.Fatal(err)
	}
	_, fresh, _ := lexicalOf(map[string]any{"title_tks": "new"})
	if a := storedPoint(t, f, u7Coll, "a1"); !reflect.DeepEqual(a.vectors[lexicalVector], sparseMap(fresh)) {
		t.Fatalf("re-run did not converge: %v", a.vectors)
	}
}

// F6: rename, availability and pagerank on a dataset without a collection
// are nil no-ops that write nothing.
func TestChunkStoreUpdateMissingCollectionIsNoop(t *testing.T) {
	s, f := newFakeStore(t)
	for _, tc := range []struct{ cond, value map[string]any }{
		{map[string]any{"doc_id": "d"}, map[string]any{"docnm_kwd": "x", "title_tks": "x"}},
		{map[string]any{"id": []string{"c"}}, map[string]any{"available_int": 0}},
		{map[string]any{"kb_id": u7DS}, map[string]any{"pagerank_fea": 3}},
	} {
		if err := s.UpdateChunks(bg, tc.cond, tc.value, u7Base, u7DS); err != nil {
			t.Fatalf("%v: %v", tc.value, err)
		}
	}
	for _, c := range f.calls {
		if c.Route != "GET /collections/"+u7Coll {
			t.Fatalf("write on a missing collection: %v", f.routes())
		}
	}
	if len(f.collections) != 0 {
		t.Fatal("collection created")
	}
}

// Identity and internal fields are never written as payload.
func TestChunkStoreUpdateRefusesIdentityFields(t *testing.T) {
	s, f := deleteFixture(t)
	f.reset()
	for _, v := range []map[string]any{{"kb_id": "x"}, {"doc_id": "x"}, {lexTermsField: []any{"x"}}, {"remove": "id"}, {"remove": 3}} {
		if err := s.UpdateChunks(bg, map[string]any{"doc_id": "dA"}, v, u7Base, u7DS); err == nil {
			t.Errorf("%v accepted", v)
		}
	}
	if len(f.calls) != 0 {
		t.Fatalf("requests: %v", f.routes())
	}
}

// remove {field: value} and add {field: value} edit an array per point.
func TestChunkStoreUpdateArrayEdits(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "a1", "doc_id": "dA", "source_doc_ids": []any{"x", "y"}, "important_kwd": []any{"k1", "k2"}, "q_4_vec": vec4(1, 0, 0, 0)})
	if err := s.UpdateChunks(bg, map[string]any{"id": "a1"}, map[string]any{"remove": map[string]any{"important_kwd": "k1"}, "add": map[string]any{"source_doc_ids": " z "}}, u7Base, u7DS); err != nil {
		t.Fatal(err)
	}
	a := storedPoint(t, f, u7Coll, "a1")
	if !reflect.DeepEqual(a.payload["important_kwd"], []any{"k2"}) || !reflect.DeepEqual(a.payload["source_doc_ids"], []any{"x", "y", "z"}) || !reflect.DeepEqual(a.payload[lexTermsField], []any{"k2"}) {
		t.Fatalf("payload = %v", a.payload)
	}
}

// C1n: drop, exists and get are scoped to the named dataset's collection.
func TestChunkStoreDatasetIsolation(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "a1", "doc_id": "dA", "content_ltks": "x", "q_4_vec": vec4(1, 0, 0, 0)})
	if _, err := s.InsertChunks(bg, []map[string]any{{"id": "z1", "doc_id": "dZ", "q_4_vec": vec4(0, 1, 0, 0)}}, u7Base, "ds2", ""); err != nil {
		t.Fatal(err)
	}
	if got, err := s.GetChunk(bg, u7Base, "a1", []string{"ds2"}); got != nil || err != nil {
		t.Fatalf("a1 read through ds2: %v %v", got, err)
	}
	got, err := s.GetChunk(bg, u7Base, "a1", []string{"ds2", u7DS})
	chunk, _ := got.(map[string]any)
	if err != nil || chunk["id"] != "a1" || chunk["kb_id"] != u7DS || !reflect.DeepEqual(chunk["q_4_vec"], []any{1.0, 0.0, 0.0, 0.0}) {
		t.Fatalf("get = %v, %v", got, err)
	}
	if _, leaked := chunk[lexTermsField]; leaked {
		t.Fatalf("internal field returned: %v", chunk)
	}
	if got, err := s.GetChunk(bg, u7Base, "a1", []string{"ds3"}); got != nil || err != nil {
		t.Fatalf("missing collection read: %v %v", got, err)
	}
	if ok, err := s.ChunkStoreExists(bg, u7Base, "ds2"); !ok || err != nil {
		t.Fatal("ds2 missing")
	}
	if err := s.DropChunkStore(bg, u7Base, "ds2"); err != nil {
		t.Fatal(err)
	}
	if ok, _ := s.ChunkStoreExists(bg, u7Base, "ds2"); ok {
		t.Fatal("ds2 not dropped")
	}
	if _, ok := f.collections[u7Coll]; !ok {
		t.Fatal("ds1 dropped with ds2")
	}
	if err := s.DropChunkStore(bg, u7Base, "ds2"); err != nil {
		t.Fatalf("drop of a missing collection: %v", err)
	}
}

// C1o: the lexical spec over a fixture chunk is fixed: fields, boosts,
// tf-parts, the keyword rule and the hash.
func TestLexicalSpecFixture(t *testing.T) {
	chunk := map[string]any{
		"title_tks":       "guide guide",
		"title_sm_tks":    "guide",
		"important_kwd":   []any{"key phrase", "guide"},
		"important_tks":   "key",
		"question_tks":    "how",
		"content_ltks":    "guide body body",
		"content_sm_ltks": "body",
		"docnm_kwd":       "ignored.pdf",
	}
	terms, sparse, err := lexicalOf(chunk)
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(terms, []string{"body", "guide", "how", "key", "key phrase"}) {
		t.Fatalf("terms = %v", terms)
	}
	want := map[string]float64{
		"guide":      2*1 + 2*1 + 30*1 + 2*(1/2.2),
		"body":       2*(2/3.2) + 1*(1/2.2),
		"key phrase": 30,
		"key":        20,
		"how":        20,
	}
	got := sparseMap(sparse)
	if len(got) != len(want) {
		t.Fatalf("sparse = %v", got)
	}
	for term, w := range want {
		if d := got[lexicalTermIndex(term)] - w; d > 1e-12 || d < -1e-12 {
			t.Errorf("%s weight = %v, want %v", term, got[lexicalTermIndex(term)], w)
		}
	}
	if lexicalTermIndex("guide") != fnv32aOf("guide") {
		t.Fatal("hash is not FNV-1a 32")
	}
}

func fnv32aOf(s string) uint32 {
	h := uint32(2166136261)
	for i := 0; i < len(s); i++ {
		h ^= uint32(s[i])
		h *= 16777619
	}
	return h
}

// F3c: a two-word keyword value is one term; its words alone are not terms.
func TestLexicalKeywordValueIsOneTerm(t *testing.T) {
	terms, _, err := lexicalOf(map[string]any{"important_kwd": []any{"red apple"}})
	if err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(terms, []string{"red apple"}) {
		t.Fatalf("terms = %v", terms)
	}
}

// A lexical source field that is not text is refused by name.
func TestLexicalRefusesNonText(t *testing.T) {
	if _, _, err := lexicalOf(map[string]any{"content_ltks": 3.0}); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("err = %v", err)
	}
}

// The filter translation does not drop a CompilationFilter shape: reads by
// compile_kwd and type_kwd (wiki roles) reach rows of both stored
// generations, as the Elasticsearch reference evaluator says.
func TestDatasetFilterMatchesReferenceOnCompilationShapes(t *testing.T) {
	rows := []map[string]any{
		{"id": "w1", "doc_id": "d", "compile_kwd": "wiki", "type_kwd": "wiki_page"},
		{"id": "w2", "doc_id": "d", "compile_kwd": "wiki_page"},
		{"id": "g1", "doc_id": "d", "compile_kwd": "graph"},
		{"id": "g2", "doc_id": "d", "compile_kwd": "knowledge_graph", "compilation_template_kind_kwd": ""},
		{"id": "n1", "doc_id": "d", "type_kwd": "nav_doc"},
		{"id": "p1", "doc_id": "d", "page_type_kwd": "entity"},
		{"id": "p2", "doc_id": "d", "compile_kwd": "wiki", "entity_type_kwd": "entity"},
		{"id": "x1", "doc_id": "d", "knowledge_graph_kwd": "entity"},
		{"id": "x2", "doc_id": "d", "type_kwd": "entity"},
		{"id": "u1", "doc_id": "d", "available_int": 0},
		{"id": "u2", "doc_id": "e"},
	}
	conditions := []map[string]any{
		{"type_kwd": "wiki_page"},
		{"compile_kwd": "wiki_page"},
		{"compile_kwd": []string{"graph"}},
		{"compile_kwd": "dataset_nav"},
		{"page_type_kwd": "entity"},
		{"knowledge_graph_kwd": []any{"entity"}},
		{"must_not": map[string]any{"exists": "compile_kwd"}},
		{"or": []map[string]any{{"must_not": map[string]any{"exists": "compile_kwd"}}, {"type_kwd": "nav_doc"}}},
		{"and": []any{map[string]any{"doc_id": "d"}, map[string]any{"available_int": 0}}},
		{"available_int": 1, "doc_id": []any{"d", "e"}},
		{"doc_id": []string{}},
		{"doc_id": "", "id": nil},
		{"id": []string{"w1", "u2"}},
		{"and": []any{}, "doc_id": "e"},
		{"or": []map[string]any{}},
	}
	s, f := newFakeStore(t)
	for _, r := range rows {
		r["q_4_vec"] = vec4(1, 0, 0, 0)
	}
	mustInsert(t, s, rows...)
	for _, cond := range conditions {
		filter, err := datasetFilter(cond, u7DS)
		if err != nil {
			t.Fatalf("%v: %v", cond, err)
		}
		var got, want []string
		for _, p := range f.collections[u7Coll].matching(jsonChunk(t, filter)) {
			got = append(got, p.payload["id"].(string))
		}
		for _, r := range rows {
			stored := jsonChunk(t, storedPoint(t, f, u7Coll, r["id"].(string)).payload)
			if esMatches(cond, stored) {
				want = append(want, r["id"].(string))
			}
		}
		slices.Sort(got)
		slices.Sort(want)
		if !slices.Equal(got, want) {
			t.Errorf("%v: qdrant %v, reference %v", cond, got, want)
		}
	}
	// Deviation, stricter than Elasticsearch: an empty id list in a search
	// filter matches nothing; Elasticsearch renders no id clause at all and
	// so reads every chunk of the scope.
	filter, err := datasetFilter(map[string]any{"id": []string{}}, u7DS)
	if err != nil {
		t.Fatal(err)
	}
	if got := f.collections[u7Coll].matching(jsonChunk(t, filter)); len(got) != 0 {
		t.Fatalf("empty id list matched %d points", len(got))
	}
}

// More than one batch: 600 chunks of one document cross the insert batch,
// the scroll cursor and the update grouping (256 each).
func TestChunkStoreLargeDocument(t *testing.T) {
	s, f := newFakeStore(t)
	var rows []map[string]any
	for i := 0; i < 600; i++ {
		rows = append(rows, map[string]any{"id": fmt.Sprintf("c%03d", i), "doc_id": "dA", "title_tks": "old", "q_4_vec": vec4(1, 0, 0, 0)})
	}
	mustInsert(t, s, rows...)
	if n := len(f.callsTo("PUT /collections/" + u7Coll + "/points")); n != 3 {
		t.Fatalf("insert batches = %d, want 3", n)
	}
	if n := len(f.collections[u7Coll].points); n != 600 {
		t.Fatalf("stored %d", n)
	}
	res, err := s.Search(bg, &types.SearchRequest{IndexNames: []string{u7Base}, KbIDs: []string{u7DS}, Filter: map[string]any{"doc_id": "dA"}, Offset: 300, Limit: 20})
	if err != nil || res.Total != 600 || len(res.Chunks) != 20 {
		t.Fatalf("listing at 300: %v total %d", err, res.Total)
	}
	all := f.collections[u7Coll].matching(nil)
	if res.Chunks[0]["id"] != all[300].payload["id"] {
		t.Fatalf("row 300 = %v, want %v", res.Chunks[0]["id"], all[300].payload["id"])
	}
	f.reset()
	if err := s.UpdateChunks(bg, map[string]any{"doc_id": "dA"}, map[string]any{"title_tks": "new"}, u7Base, u7DS); err != nil {
		t.Fatal(err)
	}
	if b, v := len(f.callsTo("/points/batch")), len(f.callsTo("/points/vectors")); b != 3 || v != 3 {
		t.Fatalf("update groups: %d payload, %d vector writes", b, v)
	}
	for _, p := range f.collections[u7Coll].points {
		if p.payload["title_tks"] != "new" || !reflect.DeepEqual(p.payload[lexTermsField], []any{"new"}) {
			t.Fatalf("%v not renamed", p.payload["id"])
		}
	}
	if n, err := s.DeleteChunks(bg, map[string]any{"doc_id": "dA"}, u7Base, u7DS); n != 600 || err != nil {
		t.Fatalf("delete = %d, %v", n, err)
	}
}

// A later insert into an existing collection reads its layout once and
// creates only a missing payload index (the repair of a failed create).
func TestChunkStoreInsertRepairsMissingIndex(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "a", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)})
	delete(f.collections[u7Coll].indexes, lexTermsField)
	f.reset()
	mustInsert(t, s, map[string]any{"id": "b", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)})
	idx := f.callsTo("/index")
	if len(idx) != 1 || idx[0].Body["field_name"] != lexTermsField {
		t.Fatalf("index requests = %v", idx)
	}
	f.reset()
	mustInsert(t, s, map[string]any{"id": "c", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)})
	if got := f.routes(); !slices.Equal(got, []string{"GET /collections/" + u7Coll, "PUT /collections/" + u7Coll + "/points"}) {
		t.Fatalf("steady-state insert requests = %v", got)
	}
}
