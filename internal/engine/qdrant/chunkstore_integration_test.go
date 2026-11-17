//go:build integration

package qdrant

import (
	"context"
	"fmt"
	"math"
	"net"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"slices"
	"strings"
	"testing"
	"time"

	"ragflow/internal/engine/types"
)

// The ChunkStore against the lab's qdrant-go (pins C2l, C2m and the real-server
// halves of C1q, C1i, C1j, C1f). Run by docker/go-lab-qdrant-it.sh, which
// resolves qdrant-go's address on the internal network
// ragflow-go-lab_qdrant-go-private and passes U7IT_QDRANT_URL and U7IT_RUN.
//
// Guards: the endpoint must be a literal private IPv4 address on port 6333
// (never localhost: localhost:6333 is production's Qdrant); every collection
// the test writes is chunks_ragflow_u7it<run>_<dataset>, the run id comes from
// the runner, the prefix is checked absent before the run, and the cleanup
// deletes exactly the collections carrying it. No other collection is written.
var u7itRun = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

func u7itStore(t *testing.T) (*ChunkStore, string, func(string) string) {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (docker/go-lab-qdrant-it.sh sets them)")
	}
	u, err := url.Parse(endpoint)
	if err != nil || u.Scheme != "http" || u.Port() != "6333" || u.Path != "" {
		t.Fatalf("refusing endpoint %q", endpoint)
	}
	ip := net.ParseIP(u.Hostname())
	if ip == nil || ip.To4() == nil || ip.IsLoopback() || !ip.IsPrivate() {
		t.Fatalf("refusing endpoint %q: not a private IPv4 container address", endpoint)
	}
	if !u7itRun.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	client, err := NewClient(endpoint, &http.Client{Timeout: 30 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	base := "ragflow_u7it" + run
	prefix := datasetCollectionPrefix + base + "_"
	names := func() []string {
		var result struct {
			Collections []struct {
				Name string `json:"name"`
			} `json:"collections"`
		}
		if err := client.send(context.Background(), "GET", "/collections", nil, &result); err != nil {
			t.Fatal(err)
		}
		var out []string
		for _, c := range result.Collections {
			out = append(out, c.Name)
		}
		return out
	}
	before := names()
	for _, n := range before {
		if strings.HasPrefix(n, prefix) {
			t.Fatalf("run prefix %s already in use: %s", prefix, n)
		}
	}
	t.Cleanup(func() {
		for _, n := range names() {
			if !strings.HasPrefix(n, prefix) {
				continue
			}
			if err := client.request(context.Background(), "DELETE", n, "", nil, nil); err != nil {
				t.Errorf("cleanup %s: %v", n, err)
			}
		}
		after := names()
		for _, n := range after {
			if strings.HasPrefix(n, prefix) {
				t.Errorf("left behind: %s", n)
			}
		}
		// Only absence is checked: other agents may create their own
		// throwaway collections meanwhile; none of ours may vanish.
		for _, n := range before {
			if !slices.Contains(after, n) {
				t.Errorf("pre-existing collection %s is gone", n)
			}
		}
	})
	return NewChunkStore(client), base, func(ds string) string { return prefix + ds }
}

func TestChunkStoreLiveGates(t *testing.T) {
	s, base, coll := u7itStore(t)
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Minute)
	defer cancel()
	ds := "ds1"
	insert := func(chunks ...map[string]any) {
		t.Helper()
		if _, err := s.InsertChunks(ctx, chunks, base, ds, ""); err != nil {
			t.Fatalf("insert: %v", err)
		}
	}
	search := func(req *types.SearchRequest) *types.SearchResult {
		t.Helper()
		req.IndexNames, req.KbIDs = []string{base}, []string{ds}
		if req.Limit == 0 {
			req.Limit = 100
		}
		res, err := s.Search(ctx, req)
		if err != nil {
			t.Fatalf("search: %v", err)
		}
		return res
	}

	// G4 refusal half (F7a): a vectorless first write creates nothing.
	if _, err := s.InsertChunks(ctx, []map[string]any{{"id": "v0", "doc_id": "d"}}, base, ds, ""); err == nil {
		t.Fatal("vectorless first write accepted")
	}
	// C1d, C1q: the first dense insert creates the collection with its layout.
	insert(
		map[string]any{"id": "g1", "doc_id": "dA", "content_ltks": "alpha beta", "q_4_vec": vec4(1, 0, 0, 0)},
		map[string]any{"id": "g2", "doc_id": "dA", "content_ltks": "alpha gamma", "q_4_vec": vec4(1, 0.2, 0, 0)},
		map[string]any{"id": "g3", "doc_id": "dA", "content_ltks": "alpha", "q_4_vec": vec4(0.6, 0.8, 0, 0)},
		map[string]any{"id": "g4", "doc_id": "dB", "content_ltks": "beta gamma", "important_kwd": []any{"red apple"}, "q_4_vec": vec4(0, 0, 1, 0)},
	)
	var info struct {
		PayloadSchema map[string]struct {
			DataType string `json:"data_type"`
		} `json:"payload_schema"`
		Config struct {
			Params struct {
				Vectors       map[string]struct{ Size int } `json:"vectors"`
				SparseVectors map[string]struct {
					Modifier string `json:"modifier"`
				} `json:"sparse_vectors"`
			} `json:"params"`
		} `json:"config"`
	}
	if err := s.client.request(ctx, "GET", coll(ds), "", nil, &info); err != nil {
		t.Fatal(err)
	}
	for field, typ := range map[string]string{"doc_id": "keyword", lexTermsField: "keyword", "available_int": "integer"} {
		if info.PayloadSchema[field].DataType != typ {
			t.Errorf("payload_schema %s = %+v, want %s", field, info.PayloadSchema[field], typ)
		}
	}
	if info.Config.Params.Vectors["q_4_vec"].Size != 4 || info.Config.Params.SparseVectors[lexicalVector].Modifier != "idf" {
		t.Fatalf("config = %+v", info.Config.Params)
	}
	// G4: a chunk without a vector is accepted into the existing collection.
	insert(map[string]any{"id": "g5", "doc_id": "dA", "content_ltks": "alpha"})
	// A second dense insert into the existing collection (every parse batch
	// after the first), and a row without any lexical token: an empty
	// lexical sparse vector on the wire.
	insert(map[string]any{"id": "g6", "doc_id": "dC", "content_ltks": "delta", "q_4_vec": vec4(0, 1, 0, 0)},
		map[string]any{"id": "g7", "doc_id": "dC"})
	if got, err := s.GetChunk(ctx, base, "g7", []string{ds}); err != nil || got == nil {
		t.Fatalf("empty-lexical row = %v, %v", got, err)
	}

	// G3 / C2k / U6: KNNScores are raw cosines; the vectorless chunk is absent.
	var cands []map[string]any
	for _, id := range []string{"g1", "g3", "g4", "g5"} {
		cands = append(cands, map[string]any{"_id": id, "_index": coll(ds)})
	}
	raw, err := s.KNNScores(ctx, cands, vec4(1, 0.2, 0, 0), 10)
	if err != nil {
		t.Fatal(err)
	}
	scores := NewDocEngine(nil, nil).GetScores(raw)
	n := math.Sqrt(1.04)
	for id, want := range map[string]float64{"g1": 1 / n, "g3": 0.76 / n} {
		if math.Abs(scores[id]-want) > 1e-5 {
			t.Errorf("KNN %s = %v, want %v", id, scores[id], want)
		}
	}
	if _, ok := scores["g5"]; ok {
		t.Error("vectorless chunk scored")
	}
	if _, ok := scores["g2"]; ok {
		t.Error("non-candidate scored")
	}
	t.Logf("KNN score of the orthogonal candidate g4 (cos 0, threshold 0): present=%v", scores["g4"] == 0 && len(scores) == 3)

	// G2c / C2c: dense threshold on raw cosine, chunk ids as _id.
	res := search(&types.SearchRequest{MatchExprs: []any{denseExpr(vec4(1, 0, 0, 0), 0.95)}})
	if got := hitIDs(res); !slices.Equal(got, []string{"g1", "g2"}) || res.Chunks[0]["_id"] != "g1" {
		t.Fatalf("dense = %v", res.Chunks)
	}
	// G1 / G2: text with minimum_should_match over three clauses and idf order.
	res = search(&types.SearchRequest{MatchExprs: []any{textExpr("alpha beta gamma", map[string]any{"minimum_should_match": 0.7})}})
	if got := hitIDs(res); res.Total != 3 || len(got) != 3 || slices.Contains(got, "g3") {
		t.Fatalf("min_should 2 of 3: %v total %d", got, res.Total)
	}
	res = search(&types.SearchRequest{MatchExprs: []any{textExpr("alpha gamma", nil)}})
	if got := hitIDs(res); len(got) < 2 || got[0] != "g2" {
		t.Fatalf("idf order = %v", got)
	}
	// C2l: hybrid union, then the phrase on a keyword value.
	res = search(&types.SearchRequest{MatchExprs: []any{textExpr("alpha", nil), denseExpr(vec4(1, 0, 0, 0), 0.9), recallFusion}})
	if got := hitIDs(res); res.Total != 4 || len(got) != 4 || !slices.Equal(got[:2], []string{"g1", "g2"}) {
		t.Fatalf("hybrid = %v total %d", got, res.Total)
	}
	if got := hitIDs(search(&types.SearchRequest{MatchExprs: []any{textExpr(`"red apple"`, nil)}})); !slices.Equal(got, []string{"g4"}) {
		t.Fatalf("keyword phrase = %v", got)
	}
	// C1i / C1j: rename and chunk edit rewrite lexical (and dense) on the server.
	if err := s.UpdateChunks(ctx, map[string]any{"doc_id": "dB"}, map[string]any{"title_tks": "zeta"}, base, ds); err != nil {
		t.Fatal(err)
	}
	if got := hitIDs(search(&types.SearchRequest{MatchExprs: []any{textExpr("zeta", nil)}})); !slices.Equal(got, []string{"g4"}) {
		t.Fatalf("after rename = %v", got)
	}
	if err := s.UpdateChunks(ctx, map[string]any{"id": "g3"}, map[string]any{"content_ltks": "omega", "q_4_vec": vec4(0, 0, 0, 1)}, base, ds); err != nil {
		t.Fatal(err)
	}
	chunk, err := s.GetChunk(ctx, base, "g3", []string{ds})
	if err != nil || fmt.Sprint(chunk.(map[string]any)["q_4_vec"]) != "[0 0 0 1]" {
		t.Fatalf("g3 = %v, %v", chunk, err)
	}
	if got := hitIDs(search(&types.SearchRequest{MatchExprs: []any{textExpr("omega", nil)}})); !slices.Equal(got, []string{"g3"}) {
		t.Fatalf("after edit = %v", got)
	}
	// Availability (payload only) and the listing truth table.
	if err := s.UpdateChunks(ctx, map[string]any{"doc_id": "dA"}, map[string]any{"available_int": 0}, base, ds); err != nil {
		t.Fatal(err)
	}
	if res := search(&types.SearchRequest{Filter: map[string]any{"available_int": 1}}); res.Total != 3 || !slices.Contains(hitIDs(res), "g4") || slices.Contains(hitIDs(res), "g1") {
		t.Fatalf("available = %v", hitIDs(res))
	}
	// C1f: delete with an exact count; then drop.
	if n, err := s.DeleteChunks(ctx, map[string]any{"doc_id": "dA"}, base, ds); err != nil || n != 4 {
		t.Fatalf("delete = %d, %v", n, err)
	}
	if err := s.DropChunkStore(ctx, base, ds); err != nil {
		t.Fatal(err)
	}
	if ok, err := s.ChunkStoreExists(ctx, base, ds); ok || err != nil {
		t.Fatalf("exists after drop = %v, %v", ok, err)
	}
}
