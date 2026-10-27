//go:build s3b_classify

package forkquery

// S3b audit scratch (handover_s3b_answer_shapes.md step 1): classifies every
// recorded answer-mode Qdrant request with the gateway's own request checks,
// in serveQdrant's order. Overlaid read-only into internal/forkquery by
// BUILDER_EXTRA; never committed into the package. Inputs: S3B_STORE (the
// recording stand-in's store log, JSON lines) and S3B_SCOPE (JSON: tenant ids,
// datasets, vision, visual_graph). Output: S3B_OUT, one JSON line per request.

import (
	"bufio"
	"encoding/json"
	"net/http"
	"os"
	"strings"
	"testing"
	"time"

	"ragflow/internal/ingestion/forkindex"
)

type s3bScope struct {
	TenantIDs   []string  `json:"tenant_ids"`
	Datasets    []Dataset `json:"datasets"`
	Vision      bool      `json:"vision"`
	VisualGraph bool      `json:"visual_graph"`
}

func s3bVerdict(e *delegation, method, path, query, body string) (kind, shape, refusal string, continuation bool) {
	m := collectionPath.FindStringSubmatch(strings.TrimPrefix(path, "/qdrant"))
	if m == nil {
		return "", "", RefusalRoute, false
	}
	route := method + " " + m[2]
	switch route {
	case "GET /exists", "GET ", "PUT /index", "POST /points/query", "POST /points/scroll", "POST /points":
	default:
		return "", "", RefusalRoute, false
	}
	k, ok := e.collections[m[1]]
	if !ok {
		return "", "", RefusalCollection, false
	}
	kind = kindName(k)
	if k == docMetaCollection {
		switch route {
		case "GET /exists", "POST /points", "POST /points/scroll":
		default:
			return kind, "", RefusalRoute, false
		}
	}
	if route == "PUT /index" {
		if query != indexWaitQuery {
			return kind, "", RefusalQueryString, false
		}
		if k != textCollection {
			return kind, "", RefusalRoute, false
		}
		return kind, "S1", "", false
	}
	if query != "" {
		return kind, "", RefusalQueryString, false
	}
	if method == http.MethodGet {
		if body != "" {
			return kind, "", RefusalBody, false
		}
		if m[2] == "/exists" {
			return kind, "exists", "", false
		}
		return kind, "info", "", false
	}
	parsed, err := forkindex.StrictJSON([]byte(body))
	if err != nil {
		return kind, "", RefusalBody, false
	}
	switch route {
	case "POST /points/query":
		shape, err := e.checkQuery(k, parsed)
		if err != nil {
			return kind, shape, refusalCode(err), false
		}
		return kind, shape, "", false
	case "POST /points/scroll":
		request, ok := parsed.(map[string]any)
		if !ok {
			return kind, "", RefusalBody, false
		}
		first := map[string]any{}
		for key, value := range request {
			if key == "offset" {
				continuation = true
				continue
			}
			first[key] = value
		}
		shape, err := e.checkScroll(k, first)
		if err != nil {
			return kind, shape, refusalCode(err), continuation
		}
		return kind, shape, "", continuation
	default: // POST /points
		if k == visionCollection {
			lateVectors, err := checkNeighbourFetch(parsed)
			if err != nil {
				return kind, "", refusalCode(err), false
			}
			if lateVectors {
				// A4, patch grounding's late-vector read (counted as vision_late_vectors).
				return kind, "vision_late_vectors", "", false
			}
			return kind, shapeNeighbourFetch, "", false
		}
		if err := checkRetrieve(parsed); err != nil {
			return kind, "", refusalCode(err), false
		}
		if k == docMetaCollection {
			return kind, shapeDocMeta, "", false
		}
		return kind, shapeRetrieve, "", false
	}
}

func TestS3bClassify(t *testing.T) {
	storePath, scopePath, outPath := os.Getenv("S3B_STORE"), os.Getenv("S3B_SCOPE"), os.Getenv("S3B_OUT")
	if storePath == "" {
		t.Skip("S3B_STORE not set")
	}
	raw, err := os.ReadFile(scopePath)
	if err != nil {
		t.Fatal(err)
	}
	var scope s3bScope
	if err := json.Unmarshal(raw, &scope); err != nil {
		t.Fatal(err)
	}
	reg := NewRegistry(nil)
	e, err := reg.build(Delegation{UserID: "s3b", TenantIDs: scope.TenantIDs, Datasets: scope.Datasets,
		Vision: scope.Vision, VisualGraph: scope.VisualGraph, Documents: nil, Deadline: time.Now().Add(time.Hour)})
	if err != nil {
		t.Fatal(err)
	}
	in, err := os.Open(storePath)
	if err != nil {
		t.Fatal(err)
	}
	defer in.Close()
	out, err := os.Create(outPath)
	if err != nil {
		t.Fatal(err)
	}
	defer out.Close()
	enc := json.NewEncoder(out)
	scanner := bufio.NewScanner(in)
	scanner.Buffer(make([]byte, 64<<20), 64<<20)
	n := 0
	for scanner.Scan() {
		var r struct {
			Route  string  `json:"route"`
			Method string  `json:"method"`
			Path   string  `json:"path"`
			Query  string  `json:"query"`
			Body   *string `json:"body"`
			Seq    int     `json:"seq"`
			Label  string  `json:"label"`
		}
		if err := json.Unmarshal(scanner.Bytes(), &r); err != nil {
			t.Fatal(err)
		}
		if r.Route != "qdrant" {
			continue
		}
		if r.Body == nil {
			t.Fatalf("seq %d: no body recorded", r.Seq)
		}
		kind, shape, refusal, cont := s3bVerdict(e, r.Method, r.Path, r.Query, *r.Body)
		if err := enc.Encode(map[string]any{"seq": r.Seq, "label": r.Label, "kind": kind, "shape": shape,
			"refusal": refusal, "continuation": cont}); err != nil {
			t.Fatal(err)
		}
		n++
	}
	if err := scanner.Err(); err != nil {
		t.Fatal(err)
	}
	t.Logf("classified %d requests", n)
}
