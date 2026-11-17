package qdrant

import (
	"errors"
	"fmt"
	"math"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/engine/types"
)

func searchReq(filter map[string]any, exprs ...any) *types.SearchRequest {
	return &types.SearchRequest{IndexNames: []string{u7Base}, KbIDs: []string{u7DS}, Filter: filter, MatchExprs: exprs, Limit: 100}
}

func hitIDs(res *types.SearchResult) []string {
	ids := make([]string, 0, len(res.Chunks))
	for _, c := range res.Chunks {
		ids = append(ids, c["id"].(string))
	}
	return ids
}

func mustSearch(t *testing.T, s *ChunkStore, req *types.SearchRequest) *types.SearchResult {
	t.Helper()
	res, err := s.Search(bg, req)
	if err != nil {
		t.Fatalf("search: %v", err)
	}
	return res
}

func textExpr(query string, extra map[string]any) *types.MatchTextExpr {
	return &types.MatchTextExpr{Fields: []string{"title_tks^10", "title_sm_tks^5", "important_kwd^30", "important_tks^20", "question_tks^20", "content_ltks^2", "content_sm_ltks"}, MatchingText: query, TopN: 100, ExtraOptions: extra}
}

func denseExpr(v []float64, similarity float64) *types.MatchDenseExpr {
	return &types.MatchDenseExpr{VectorColumnName: fmt.Sprintf("q_%d_vec", len(v)), EmbeddingData: v, DistanceType: "cosine", TopN: 1024, ExtraOptions: map[string]any{"similarity": similarity}}
}

var recallFusion = &types.FusionExpr{Method: "weighted_sum", TopN: 1024, FusionParams: map[string]any{"weights": "0.001,1"}}

// C2a: a listing by doc_id in the chunk list's four-key order, windowed,
// with the exact total.
func TestChunkStoreListingOrderAndWindow(t *testing.T) {
	s, _ := newFakeStore(t)
	rows := []map[string]any{
		{"id": "r1", "chunk_order_int": 2, "page_num_int": []any{1}, "top_int": []any{5}, "create_timestamp_flt": 1.0},
		{"id": "r2", "chunk_order_int": 1, "page_num_int": []any{3}, "top_int": []any{1}, "create_timestamp_flt": 1.0},
		{"id": "r3", "chunk_order_int": 1, "page_num_int": []any{2, 4}, "top_int": []any{9}, "create_timestamp_flt": 1.0},
		{"id": "r4", "chunk_order_int": 1, "page_num_int": []any{3}, "top_int": []any{1}, "create_timestamp_flt": 2.0},
		{"id": "r5", "page_num_int": []any{1}, "top_int": []any{1}, "create_timestamp_flt": 1.0},
		{"id": "r6", "chunk_order_int": 1, "page_num_int": []any{3}, "top_int": []any{0}, "create_timestamp_flt": 1.0},
	}
	for _, r := range rows {
		r["doc_id"], r["q_4_vec"] = "dA", vec4(1, 0, 0, 0)
	}
	mustInsert(t, s, append(rows, map[string]any{"id": "other", "doc_id": "dB", "chunk_order_int": 0, "q_4_vec": vec4(1, 0, 0, 0)})...)
	order := (&types.OrderByExpr{}).Asc("chunk_order_int").Asc("page_num_int").Asc("top_int").Desc("create_timestamp_flt")
	// r3 averages page 3 like r2/r4/r6; top 0 < 1 < 9; r4 newer than r2; r5 has no chunk_order_int: last.
	want := []string{"r6", "r4", "r2", "r3", "r1", "r5"}
	req := searchReq(map[string]any{"doc_id": "dA"})
	req.OrderBy = order
	if got := hitIDs(mustSearch(t, s, req)); !slices.Equal(got, want) {
		t.Fatalf("order = %v, want %v", got, want)
	}
	req.Offset, req.Limit = 2, 3
	res := mustSearch(t, s, req)
	if got := hitIDs(res); !slices.Equal(got, want[2:5]) || res.Total != 6 {
		t.Fatalf("window = %v total %d", got, res.Total)
	}
}

// C2b: listing filters follow Elasticsearch's truth table (reference
// evaluator), with no default available_int filter.
func TestChunkStoreListingTruthTable(t *testing.T) {
	s, f := newFakeStore(t)
	rows := []map[string]any{
		{"id": "a", "doc_id": "d", "available_int": 1},
		{"id": "b", "doc_id": "d", "available_int": 0},
		{"id": "c", "doc_id": "d"},
		{"id": "e", "doc_id": "d", "compile_kwd": "wiki"},
		{"id": "g", "doc_id": "d", "compile_kwd": "graph", "available_int": 0},
	}
	for _, r := range rows {
		r["q_4_vec"] = vec4(1, 0, 0, 0)
	}
	mustInsert(t, s, rows...)
	for _, cond := range []map[string]any{
		{"available_int": 0},
		{"available_int": 1},
		{"must_not": map[string]any{"exists": "compile_kwd"}},
		{"must_not": map[string]any{"exists": "compile_kwd"}, "available_int": 1},
		{"id": []string{"a", "b", "e"}},
		{"id": []any{"b", "g"}, "available_int": 0},
		{},
	} {
		res := mustSearch(t, s, searchReq(cond))
		got := hitIDs(res)
		var want []string
		for _, r := range rows {
			if esMatches(cond, jsonChunk(t, storedPoint(t, f, u7Coll, r["id"].(string)).payload)) {
				want = append(want, r["id"].(string))
			}
		}
		slices.Sort(got)
		if !slices.Equal(got, want) || res.Total != int64(len(want)) {
			t.Errorf("%v: got %v total %d, reference %v", cond, got, res.Total, want)
		}
	}
}

// G3/G2c fixture: storage ids differ from chunk ids.
func denseFixture(t *testing.T) *ChunkStore {
	s, _ := newFakeStore(t)
	mustInsert(t, s,
		map[string]any{"id": "p1", "doc_id": "d", "content_ltks": "alpha", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "p2", "doc_id": "d", "content_ltks": "alpha", "q_4_vec": vec4(0.99, 0.11, 0, 0)},
		map[string]any{"id": "p3", "doc_id": "d", "content_ltks": "beta", "q_4_vec": vec4(0.92, math.Sqrt(1-0.92*0.92), 0, 0)},
		map[string]any{"id": "p6", "doc_id": "d", "content_ltks": "gamma", "q_4_vec": vec4(0.5, math.Sqrt(0.75), 0, 0)},
		map[string]any{"id": "p5", "doc_id": "d", "content_ltks": "alpha"},
	)
	return s
}

// C2c, U6b: dense only with similarity 0.95 returns the raw cosines >= 0.95,
// _id and id are the chunk id, _index the collection.
func TestChunkStoreDenseThresholdRawCosine(t *testing.T) {
	s := denseFixture(t)
	res := mustSearch(t, s, searchReq(nil, denseExpr(vec4(1, 0, 0, 0), 0.95)))
	if got := hitIDs(res); !slices.Equal(got, []string{"p1", "p2"}) || res.Total != 2 {
		t.Fatalf("hits = %v total %d", got, res.Total)
	}
	want := 0.99 / math.Sqrt(0.99*0.99+0.11*0.11)
	h := res.Chunks[1]
	if h["_id"] != "p2" || h["_index"] != u7Coll || math.Abs(h["_score"].(float64)-want) > 1e-12 {
		t.Fatalf("hit = %v, want _score %v", h, want)
	}
}

// U6 (connector half), C2k: KNNScores answers each candidate's raw cosine by
// chunk id; a chunk without a dense vector is absent.
func TestChunkStoreKNNScoresRawCosine(t *testing.T) {
	s, _ := newFakeStore(t)
	mustInsert(t, s,
		map[string]any{"id": "g1", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "g2", "doc_id": "d", "q_4_vec": vec4(1, 0.2, 0, 0)},
		map[string]any{"id": "g3", "doc_id": "d", "q_4_vec": vec4(0.6, 0.8, 0, 0)},
		map[string]any{"id": "g4", "doc_id": "d", "q_4_vec": vec4(0, 0, 1, 0)},
		map[string]any{"id": "g5", "doc_id": "d", "content_ltks": "x"},
	)
	var candidates []map[string]any
	for _, id := range []string{"g1", "g3", "g4", "g5"} {
		candidates = append(candidates, map[string]any{"_id": id, "_index": u7Coll, "_score": 0.5})
	}
	raw, err := s.KNNScores(bg, candidates, vec4(1, 0.2, 0, 0), 10)
	if err != nil {
		t.Fatal(err)
	}
	scores := NewDocEngine(nil, nil).GetScores(raw)
	n := math.Sqrt(1.04)
	want := map[string]float64{"g1": 1 / n, "g3": 0.76 / n, "g4": 0}
	if len(scores) != len(want) {
		t.Fatalf("scores = %v, want %v", scores, want)
	}
	for id, w := range want {
		if math.Abs(scores[id]-w) > 1e-12 {
			t.Errorf("%s = %v, want %v", id, scores[id], w)
		}
	}
	if _, err := s.KNNScores(bg, []map[string]any{{"_id": "x", "_index": "ragflow_t1"}}, vec4(1, 0, 0, 0), 1); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("fork collection candidate: %v", err)
	}
}

// lexicalFixture: 20 one-term clauses t1..t20; m6 holds six, m2 two, m1 one.
func msmFixture(t *testing.T) *ChunkStore {
	s, _ := newFakeStore(t)
	mustInsert(t, s,
		map[string]any{"id": "m6", "doc_id": "d", "content_ltks": "t1 t2 t3 t4 t5 t6", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "m2", "doc_id": "d", "content_ltks": "t7 t8", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "m1", "doc_id": "d", "content_ltks": "t9 zz", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "m0", "doc_id": "d", "content_ltks": "zz", "q_4_vec": vec4(1, 0, 0, 0)},
	)
	return s
}

func twentyTerms() string {
	var terms []string
	for i := 1; i <= 20; i++ {
		terms = append(terms, fmt.Sprintf("t%d", i))
	}
	return strings.Join(terms, " ")
}

// C2d: hybrid with the recall weights: the candidates are the chunks that
// satisfy minimum_should_match over the top-level clauses (20 clauses: 0.3
// needs 6, 0.1 needs 2, 0 needs 1); the dense order leads.
func TestChunkStoreHybridMinimumShouldMatch(t *testing.T) {
	s := msmFixture(t)
	for _, tc := range []struct {
		msm  float64
		want []string
	}{{0.3, []string{"m6"}}, {0.1, []string{"m2", "m6"}}, {0, []string{"m1", "m2", "m6"}}} {
		for _, query := range []string{twentyTerms(), "(" + twentyTerms() + ")"} {
			res := mustSearch(t, s, searchReq(nil, textExpr(query, map[string]any{"minimum_should_match": tc.msm}), denseExpr(vec4(1, 0, 0, 0), 0.1), recallFusion))
			got := hitIDs(res)
			slices.Sort(got)
			if !slices.Equal(got, tc.want) || res.Total != int64(len(tc.want)) {
				t.Errorf("msm %v %q: %v total %d, want %v", tc.msm, query[:4], got, res.Total, tc.want)
			}
		}
	}
	// A boosted single group is one clause: Lucene applies msm to nothing below it.
	res := mustSearch(t, s, searchReq(nil, textExpr("("+twentyTerms()+")^2", map[string]any{"minimum_should_match": 0.3}), denseExpr(vec4(1, 0, 0, 0), 0.1), recallFusion))
	if res.Total != 3 {
		t.Fatalf("boosted group: total %d, want 3", res.Total)
	}
}

// C2d2, U8: 30 lexical matches of which 5 pass the dense threshold, limit 10:
// the 5 dense hits first, then 5 lexical-only matches; Total 30.
func TestChunkStoreHybridUnionAndTotal(t *testing.T) {
	s, _ := newFakeStore(t)
	var rows []map[string]any
	for i := 0; i < 30; i++ {
		v := vec4(0, 1, 0, 0)
		if i%6 == 0 {
			v = vec4(1, 0, 0, 0)
		}
		rows = append(rows, map[string]any{"id": fmt.Sprintf("h%02d", i), "doc_id": "d", "content_ltks": strings.Repeat("foo ", 1+i%3), "q_4_vec": v})
	}
	rows = append(rows, map[string]any{"id": "nomatch", "doc_id": "d", "content_ltks": "bar", "q_4_vec": vec4(1, 0, 0, 0)})
	mustInsert(t, s, rows...)
	req := searchReq(nil, textExpr("(foo^1.0000 )", nil), denseExpr(vec4(1, 0, 0, 0), 0.5), recallFusion)
	req.Limit = 10
	res := mustSearch(t, s, req)
	got := hitIDs(res)
	if res.Total != 30 || len(got) != 10 {
		t.Fatalf("total %d hits %v", res.Total, got)
	}
	dense := got[:5]
	slices.Sort(dense)
	if !slices.Equal(dense, []string{"h00", "h06", "h12", "h18", "h24"}) {
		t.Fatalf("dense part = %v", got[:5])
	}
	for i, c := range res.Chunks[5:] {
		if c["_score"] != 0.0 || slices.Contains(dense, got[5+i]) || got[5+i] == "nomatch" {
			t.Fatalf("tail %d = %v", i, c)
		}
	}
	// Page 2 continues the same union.
	req.Offset = 10
	if page := hitIDs(mustSearch(t, s, req)); len(page) != 10 || slices.ContainsFunc(page, func(id string) bool { return slices.Contains(got, id) }) {
		t.Fatalf("page 2 = %v", page)
	}
}

// C2g, F3a: text only is a sparse query on lexical under the lexical filter,
// hits in descending score; the indexed field set in any order and an empty
// Fields list are served.
func TestChunkStoreTextOnly(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s,
		map[string]any{"id": "x1", "doc_id": "d", "content_ltks": "apple", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "x2", "doc_id": "d", "title_tks": "apple", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "x3", "doc_id": "d", "content_ltks": "pear", "q_4_vec": vec4(1, 0, 0, 0)},
	)
	shuffled := textExpr("apple", nil)
	slices.Reverse(shuffled.Fields)
	for _, expr := range []*types.MatchTextExpr{textExpr("apple", nil), shuffled, {MatchingText: "apple"}} {
		f.reset()
		res := mustSearch(t, s, searchReq(nil, expr))
		if got := hitIDs(res); !slices.Equal(got, []string{"x2", "x1"}) || res.Total != 2 {
			t.Fatalf("hits %v total %d", got, res.Total)
		}
		if res.Chunks[0]["_score"].(float64) <= res.Chunks[1]["_score"].(float64) {
			t.Fatalf("scores not descending: %v", res.Chunks)
		}
		q := f.callsTo("/points/query")
		if len(q) != 1 || q[0].Body["using"] != lexicalVector || q[0].Body["filter"].(map[string]any)["min_should"] == nil {
			t.Fatalf("query = %v", q)
		}
	}
}

// F2: text-only chunk list paging: Total is the exact lexical count, not
// capped by TopN; page 6 of 20 returns matches 101-120.
func TestChunkStoreTextTotalAndDeepPage(t *testing.T) {
	s, _ := newFakeStore(t)
	var rows []map[string]any
	for i := 0; i < 250; i++ {
		rows = append(rows, map[string]any{"id": fmt.Sprintf("k%03d", i), "doc_id": "d", "content_ltks": strings.Repeat("kw ", 1+i%7), "q_4_vec": vec4(1, 0, 0, 0)})
	}
	rows = append(rows, map[string]any{"id": "none", "doc_id": "d", "content_ltks": "other", "q_4_vec": vec4(1, 0, 0, 0)})
	mustInsert(t, s, rows...)
	full := searchReq(map[string]any{"doc_id": "d"}, textExpr("kw", nil))
	full.Limit = 300
	all := hitIDs(mustSearch(t, s, full))
	for _, page := range []int{1, 6} {
		req := searchReq(map[string]any{"doc_id": "d"}, textExpr("kw", nil))
		req.Offset, req.Limit = (page-1)*20, 20
		res := mustSearch(t, s, req)
		if res.Total != 250 || !slices.Equal(hitIDs(res), all[(page-1)*20:page*20]) {
			t.Fatalf("page %d: total %d hits %v", page, res.Total, hitIDs(res))
		}
	}
}

// C2e: each QueryBuilder shape parses into the expected clauses.
func renderNodes(nodes []queryNode) string {
	parts := make([]string, len(nodes))
	for i, n := range nodes {
		var s string
		switch {
		case n.children != nil:
			s = "(" + renderNodes(n.children) + ")"
		case n.words != nil:
			s = `"` + strings.Join(n.words, "|") + `"`
		default:
			s = n.term
		}
		if n.boost != 1 {
			s += fmt.Sprintf("^%g", n.boost)
		}
		parts[i] = s
	}
	return strings.Join(parts, " ")
}

func TestQueryStringBuilderShapes(t *testing.T) {
	for _, tc := range []struct{ name, query, want string }{
		{"1 english term, no synonyms", "(alpha^0.5000 ) (beta^0.2500 )", "(alpha^0.5) (beta^0.25)"},
		{"2 english term with synonyms", `(alpha^0.5000 "beta"^0.1250 "gamma delta"^0.1250) (x^0.1000 )`, `(alpha^0.5 "beta"^0.125 "gamma|delta"^0.125) (x^0.1)`},
		{"3 english adjacent phrase", `(alpha^0.5000 ) (beta^0.5000 ) "alpha beta"^1.0000`, `(alpha^0.5) (beta^0.5) "alpha|beta"`},
		{"4 english fallback text", "Alpha beta-gamma c#", "alpha beta-gamma c#"},
		{"5 chinese weighted term, escaped", `(词)^0.3 (a\-b)^0.7`, "(词)^0.3 (a-b)^0.7"},
		{"6 chinese quoted term", `("a b")^0.3 (c)^0.7`, `("a|b")^0.3 (c)^0.7`},
		{"7 chinese synonyms", `(词 OR (同义 "多 词")^0.2)^0.3 (c)^0.7`, `(词 (同义 "多|词")^0.2)^0.3 (c)^0.7`},
		{"8 chinese fine-grained", `(词语 OR "词 语" OR ("词 语"~2)^0.5)^0.3 (c)^0.7`, `(词语 "词|语" ("词|语")^0.5)^0.3 (c)^0.7`},
		{"9 chinese segments", `(((a)^0.5 (b)^0.5 ("a b"~2)^1.5)^5 OR ("syn")^0.7) OR ((c)^1)`, `(((a)^0.5 (b)^0.5 ("a|b")^1.5)^5 ("syn")^0.7) ((c))`},
		{"exponent boosts (QueryBuilder's %v weights)", `(alpha)^9e-05 (beta)^1E+2 (gamma)^2.5e-1`, `(alpha)^9e-05 (beta)^100 (gamma)^0.25`},
		{"single unboosted group unwraps", `((a)^0.3 (b)^0.4 ("a b"~2)^1.5)`, `(a)^0.3 (b)^0.4 ("a|b")^1.5`},
	} {
		got, err := parseQueryString(tc.query)
		if err != nil {
			t.Errorf("%s: %v", tc.name, err)
			continue
		}
		if r := renderNodes(got); r != tc.want {
			t.Errorf("%s: %s, want %s", tc.name, r, tc.want)
		}
	}
}

// C2f: a string outside the subset is an error naming the position; the
// search sends no request (no dense fallback).
func TestQueryStringRefusals(t *testing.T) {
	for _, q := range []string{"a AND b", "NOT a", "title:x", "a*", "-a", "+a", "(a b", "a)", `"a b`, "a^1e", "a^1e-", "a^e5", "a^1.e2", "a~2", "OR a", "a OR", "()", `""`, "", "a [b TO c]", "/re/"} {
		_, err := parseQueryString(q)
		if !errors.Is(err, ErrUnsupported) || !strings.Contains(err.Error(), "position") {
			t.Errorf("%q: err = %v", q, err)
		}
	}
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "x", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)})
	f.reset()
	if _, err := s.Search(bg, searchReq(nil, textExpr("a AND b", nil), denseExpr(vec4(1, 0, 0, 0), 0), recallFusion)); !errors.Is(err, ErrUnsupported) {
		t.Fatalf("err = %v", err)
	}
	if len(f.calls) != 0 {
		t.Fatalf("requests: %v", f.routes())
	}
}

// The sparse query carries every term the lexical filter matches on.
func TestQuerySparseCoversFilterTerms(t *testing.T) {
	clauses, err := parseQueryString(`(a^2 "b c"^0.5) "d e"`)
	if err != nil {
		t.Fatal(err)
	}
	got := sparseMap(querySparse(clauses))
	want := map[string]float64{"a": 2, "b": 0.5, "c": 0.5, "b c": 0.5, "d": 1, "e": 1, "d e": 1}
	if len(got) != len(want) {
		t.Fatalf("sparse = %v", got)
	}
	for term, w := range want {
		if got[lexicalTermIndex(term)] != w {
			t.Errorf("%s = %v, want %v", term, got[lexicalTermIndex(term)], w)
		}
	}
}

// Refusals by name, before any request: C2h (other fusion weights), C2n
// (scored match with OrderBy), F3b (other field sets), U7 (unknown option),
// R10 (no KbIDs) and unsupported expression lists.
func TestChunkStoreSearchRefusals(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "x", "doc_id": "d", "q_4_vec": vec4(1, 0, 0, 0)})
	f.reset()
	text, dense := textExpr("x", nil), denseExpr(vec4(1, 0, 0, 0), 0)
	changedBoost := textExpr("x", nil)
	changedBoost.Fields[0] = "title_tks^9"
	ordered := func(r *types.SearchRequest) *types.SearchRequest {
		r.OrderBy = (&types.OrderByExpr{}).Desc("weight_flt")
		return r
	}
	unknown := denseExpr(vec4(1, 0, 0, 0), 0)
	unknown.ExtraOptions["filter"] = "x"
	noKB := searchReq(nil)
	noKB.KbIDs = nil
	for name, req := range map[string]*types.SearchRequest{
		"graph fusion":         searchReq(nil, text, dense, &types.FusionExpr{Method: "weighted_sum", FusionParams: map[string]any{"weights": "0.3,0.7"}}),
		"text with order":      ordered(searchReq(nil, text)),
		"dense with order":     ordered(searchReq(nil, dense)),
		"wiki field set":       searchReq(nil, &types.MatchTextExpr{Fields: []string{"content_with_weight^2", "title_tks^5", "content_ltks"}, MatchingText: "x"}),
		"changed boost":        searchReq(nil, changedBoost),
		"unknown dense option": searchReq(nil, unknown),
		"text without fusion":  searchReq(nil, text, dense),
		"no KbIDs":             noKB,
	} {
		if _, err := s.Search(bg, req); !errors.Is(err, ErrUnsupported) {
			t.Errorf("%s: err = %v", name, err)
		}
	}
	if len(f.calls) != 0 {
		t.Fatalf("requests: %v", f.routes())
	}
}

// U7: min_score and num_candidates are served and ignored.
func TestChunkStoreDenseOptionsServed(t *testing.T) {
	s := denseFixture(t)
	for _, key := range []string{"min_score", "num_candidates"} {
		e := denseExpr(vec4(1, 0, 0, 0), 0.95)
		e.ExtraOptions[key] = 0.99
		if got := hitIDs(mustSearch(t, s, searchReq(nil, e))); !slices.Equal(got, []string{"p1", "p2"}) {
			t.Errorf("%s: %v", key, got)
		}
	}
}

// C2i: two datasets, one without a collection: hits merged, the missing one
// skipped; the merge orders by score across collections.
func TestChunkStoreMultiDataset(t *testing.T) {
	s, f := newFakeStore(t)
	mustInsert(t, s, map[string]any{"id": "a", "doc_id": "d", "content_ltks": "w", "q_4_vec": vec4(1, 0.5, 0, 0)})
	if _, err := s.InsertChunks(bg, []map[string]any{{"id": "b", "doc_id": "d", "content_ltks": "w", "q_4_vec": vec4(1, 0, 0, 0)}}, u7Base, "ds2", ""); err != nil {
		t.Fatal(err)
	}
	req := searchReq(nil, denseExpr(vec4(1, 0, 0, 0), 0))
	req.KbIDs = []string{u7DS, "ds2", "ds3"}
	f.reset()
	res := mustSearch(t, s, req)
	if got := hitIDs(res); !slices.Equal(got, []string{"b", "a"}) || res.Chunks[0]["_index"] != "chunks_ragflow_t1_ds2" {
		t.Fatalf("hits = %v", res.Chunks)
	}
	if n := len(f.callsTo("GET /collections")); n != 1 {
		t.Fatalf("collection listings: %d", n)
	}
	req.MatchExprs = nil
	if res := mustSearch(t, s, req); res.Total != 2 || len(res.Chunks) != 2 {
		t.Fatalf("listing = %v", res)
	}
}

// C2j: a vector hydrate returns the vector under its selected key.
func TestChunkStoreVectorHydrate(t *testing.T) {
	s := denseFixture(t)
	req := searchReq(map[string]any{"id": []string{"p1", "p5"}})
	req.SelectFields = []string{"id", "q_4_vec"}
	res := mustSearch(t, s, req)
	if len(res.Chunks) != 2 {
		t.Fatalf("hits = %v", res.Chunks)
	}
	for _, c := range res.Chunks {
		_, has := c["q_4_vec"]
		if c["id"] == "p1" && !slices.Equal(c["q_4_vec"].([]any), []any{1.0, 0.0, 0.0, 0.0}) {
			t.Fatalf("p1 = %v", c)
		}
		if c["id"] == "p5" && has {
			t.Fatalf("p5 has a vector: %v", c)
		}
		if _, leaked := c["content_ltks"]; leaked {
			t.Fatalf("unselected field returned: %v", c)
		}
	}
}

// Review r1 finding 4: the knowledge compiler selects the embedding with the
// wildcard q_*_vec (knowledge_compile/reader.go wikiSelectFields, after
// compiledSelectFields). The store resolves it to the collection's dense
// vector, so the doc products carry their vector; the wildcard is never a
// payload field, and a chunk without a vector has none.
func TestChunkStoreDenseVectorWildcardResolves(t *testing.T) {
	s := denseFixture(t)
	req := searchReq(map[string]any{"id": []string{"p1", "p5"}})
	req.SelectFields = []string{"id", "doc_id", "compile_kwd", "available_int", "content_with_weight",
		"source_chunk_ids", "source_doc_ids", "slug_kwd", "page_type_kwd", "title_kwd", "q_*_vec"}
	res := mustSearch(t, s, req)
	if len(res.Chunks) != 2 {
		t.Fatalf("hits = %v", res.Chunks)
	}
	for _, c := range res.Chunks {
		if _, literal := c["q_*_vec"]; literal {
			t.Fatalf("wildcard returned as a field: %v", c)
		}
		_, has := c["q_4_vec"]
		if c["id"] == "p1" && (!has || !slices.Equal(c["q_4_vec"].([]any), []any{1.0, 0.0, 0.0, 0.0})) {
			t.Fatalf("p1 = %v; want q_4_vec resolved from the wildcard", c)
		}
		if c["id"] == "p5" && has {
			t.Fatalf("p5 has a vector: %v", c)
		}
	}
}

// A query phrase matches a keyword value that equals the whole phrase, as
// Elasticsearch's keyword analyzer does, and the words through token fields.
func TestChunkStorePhraseMatchesKeywordValue(t *testing.T) {
	s, _ := newFakeStore(t)
	mustInsert(t, s,
		map[string]any{"id": "kw", "doc_id": "d", "important_kwd": []any{"red apple"}, "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "tk", "doc_id": "d", "content_ltks": "apple red", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "one", "doc_id": "d", "content_ltks": "red", "q_4_vec": vec4(1, 0, 0, 0)},
	)
	got := hitIDs(mustSearch(t, s, searchReq(nil, textExpr(`"red apple"^2.0000`, nil))))
	slices.Sort(got)
	if !slices.Equal(got, []string{"kw", "tk"}) {
		t.Fatalf("hits = %v", got)
	}
}

// A projection without kb_id still serves scored searches (the chunk list
// with keywords selects id, content_with_weight, ...): kb_id travels on the
// wire for the scope check and is not returned.
func TestChunkStoreScoredSearchWithProjection(t *testing.T) {
	s := denseFixture(t)
	for name, exprs := range map[string][]any{
		"text":   {textExpr("alpha", nil)},
		"dense":  {denseExpr(vec4(1, 0, 0, 0), 0.95)},
		"hybrid": {textExpr("alpha", nil), denseExpr(vec4(1, 0, 0, 0), 0.95), recallFusion},
	} {
		req := searchReq(nil, exprs...)
		req.SelectFields = []string{"id", "content_ltks", "available_int"}
		res, err := s.Search(bg, req)
		if err != nil || len(res.Chunks) == 0 {
			t.Fatalf("%s: %v %v", name, res, err)
		}
		for _, c := range res.Chunks {
			if _, leaked := c["kb_id"]; leaked || c["content_ltks"] == nil || c["_id"] == nil {
				t.Fatalf("%s: row %v", name, c)
			}
		}
	}
}

// Retrieval's select list carries Infinity's row_id(); Qdrant refuses it as a
// with_payload path (HTTP 400, measured on qdrant 1.19), so the payload
// selector leaves engine functions out and keeps the payload keys.
func TestChunkStorePayloadSelectorSkipsEngineFunctions(t *testing.T) {
	p, err := planSearch(&types.SearchRequest{SelectFields: []string{"content_with_weight", "row_id()", "_score", "q_4_vec"}})
	if err != nil {
		t.Fatal(err)
	}
	got, ok := p.payloadSelector().([]string)
	if !ok {
		t.Fatalf("selector %v", p.payloadSelector())
	}
	if slices.Contains(got, "row_id()") {
		t.Fatalf("row_id() reached with_payload: %v", got)
	}
	for _, want := range []string{"id", "content_with_weight", "kb_id"} {
		if !slices.Contains(got, want) {
			t.Fatalf("%s missing from %v", want, got)
		}
	}
	if p.vectorField != "q_4_vec" {
		t.Fatalf("vector field %q", p.vectorField)
	}
}
