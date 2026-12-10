package forkquery

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"reflect"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkindex"
)

// The golden generator's ids (vision_sidecar/harness/q1_fake_gateway.py), as
// in testdata/recorded_requests.json.
var (
	TA  = strings.Repeat("a1", 16)
	TB  = strings.Repeat("b2", 16)
	TC  = strings.Repeat("c3", 16)
	KB1 = strings.Repeat("c0ffee01", 4)
	KB2 = strings.Repeat("c0ffee02", 4)
	KBV = strings.Repeat("c0ffee0a", 4)
	KBX = strings.Repeat("c0ffee99", 4) // tenant C's dataset, never delegated
	D1  = strings.Repeat("d0c00001", 4)
	D2  = strings.Repeat("d0c00002", 4)
	D3  = strings.Repeat("d0c00003", 4)
	DV  = strings.Repeat("d0c0000a", 4)
	DXC = strings.Repeat("d0c000cc", 4) // tenant C's document
)

const continuationOffset = "d88d9602-9c73-5321-b114-d955c6a48d5a"

// ---------------------------------------------------------------- fake Qdrant

type forwarded struct {
	Method, Path, Query string
	Body                []byte
}

type fakeQdrant struct {
	t  *testing.T
	mu sync.Mutex
	// requests are the requests that reached Qdrant.
	requests []forwarded
	// textInfo, when set, replaces the text collection info (index tests).
	textInfo []byte
	// scrollPoints and retrievePoints are the points the next answers carry.
	scrollPoints   []any
	retrievePoints []any
	// paginate answers a first scroll page with next (continuationOffset
	// when empty).
	paginate bool
	next     string
	// failInfo answers collection info with HTTP 500.
	failInfo bool
	// notExists answers the existence probe with false.
	notExists bool
	// retrieveStatus, when set, is the status of a by-id read's answer.
	retrieveStatus int
	// delay holds every answer back this long, or until the caller gives up.
	delay time.Duration
	// holdContinuation, when set, holds scroll continuations until it is
	// closed; held counts them. continuationNext is their next_page_offset.
	holdContinuation chan struct{}
	held             int
	continuationNext string
}

func readTestdata(t *testing.T, name string) []byte {
	t.Helper()
	data, err := os.ReadFile("testdata/" + name)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func envelope(result any) []byte {
	out, _ := json.Marshal(map[string]any{"result": result, "status": "ok", "time": 0})
	return out
}

func (f *fakeQdrant) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	body, _ := io.ReadAll(r.Body)
	f.mu.Lock()
	delay := f.delay
	hold := f.holdContinuation
	if hold != nil && strings.HasSuffix(r.URL.Path, "/points/scroll") && bytes.Contains(body, []byte(`"offset"`)) {
		f.held++
	} else {
		hold = nil
	}
	f.mu.Unlock()
	if hold != nil {
		<-hold
	}
	if delay > 0 {
		select {
		case <-r.Context().Done():
			return
		case <-time.After(delay):
		}
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	f.requests = append(f.requests, forwarded{r.Method, r.URL.Path, r.URL.RawQuery, body})
	if r.Header.Get(TokenHeader) != "" {
		f.t.Errorf("the token reached Qdrant")
	}
	w.Header().Set("Content-Type", "application/json")
	path := r.URL.Path
	switch {
	case r.Method == http.MethodGet && strings.HasSuffix(path, "/exists"):
		_, _ = w.Write(envelope(map[string]any{"exists": !f.notExists}))
	case r.Method == http.MethodGet:
		if f.failInfo {
			w.WriteHeader(http.StatusInternalServerError)
			return
		}
		name := "text_collection_info.json"
		if strings.HasSuffix(path, "_vision") {
			name = "vision_collection_info.json"
		}
		info := readTestdata(f.t, name)
		if f.textInfo != nil && name == "text_collection_info.json" {
			info = f.textInfo
		}
		_, _ = w.Write(append(append([]byte(`{"result":`), info...), []byte(`,"status":"ok","time":0}`)...))
	case strings.HasSuffix(path, "/points/query"):
		_, _ = w.Write(envelope(map[string]any{"points": []any{}}))
	case strings.HasSuffix(path, "/points/scroll"):
		var request map[string]any
		_ = json.Unmarshal(body, &request)
		var next any
		_, continuation := request["offset"]
		switch {
		case f.paginate && !continuation:
			next = continuationOffset
			if f.next != "" {
				next = f.next
			}
		case continuation && f.continuationNext != "":
			next = f.continuationNext
		}
		points := f.scrollPoints
		if points == nil {
			points = []any{}
		}
		_, _ = w.Write(envelope(map[string]any{"points": points, "next_page_offset": next}))
	case strings.HasSuffix(path, "/points"):
		if f.retrieveStatus != 0 {
			w.WriteHeader(f.retrieveStatus)
			_, _ = w.Write([]byte(`{"status":{"error":"Not found: Collection doesn't exist!"},"time":0}`))
			return
		}
		points := f.retrievePoints
		if points == nil {
			points = []any{}
		}
		_, _ = w.Write(envelope(points))
	default:
		_, _ = w.Write(envelope(true))
	}
}

func (f *fakeQdrant) forwarded() []forwarded {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]forwarded(nil), f.requests...)
}

func (f *fakeQdrant) reset() {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.requests = nil
}

// ---------------------------------------------------------------- environment

type env struct {
	t       *testing.T
	db      *gorm.DB
	reg     *Registry
	qdrant  *fakeQdrant
	server  *httptest.Server
	objects map[[2]string][]byte
	now     time.Time
	// slowObjects makes object reads wait for their context.
	slowObjects bool
	// noVisualGraph registers vision delegations without the visual graph.
	noVisualGraph bool
	// objectReads counts object storage reads; inventoryQueries counts the
	// fork object inventory's queries.
	objectReads, inventoryQueries atomic.Int64
}

func newEnv(t *testing.T) *env {
	t.Helper()
	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{TranslateError: true})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.Knowledgebase{}, &entity.UserTenant{}, &entity.Tenant{}, &entity.Document{},
		&entity.ForkObjectInventory{}); err != nil {
		t.Fatal(err)
	}
	v := &env{t: t, db: db, objects: map[[2]string][]byte{}, now: time.Date(2026, 10, 8, 12, 0, 0, 0, time.UTC)}
	v.reg = NewRegistry(db)
	v.reg.now = func() time.Time { return v.now }
	v.qdrant = &fakeQdrant{t: t}
	qdrant := httptest.NewServer(v.qdrant)
	t.Cleanup(qdrant.Close)
	if err := db.Callback().Query().Before("gorm:query").Register("count_inventory", func(tx *gorm.DB) {
		if _, ok := tx.Statement.Model.(*entity.ForkObjectInventory); ok {
			v.inventoryQueries.Add(1)
		}
	}); err != nil {
		t.Fatal(err)
	}
	gateway, err := NewGateway(v.reg, qdrant.URL, qdrant.Client(), func(ctx context.Context, bucket, key string) ([]byte, error) {
		v.objectReads.Add(1)
		if v.slowObjects {
			<-ctx.Done()
			return nil, ctx.Err()
		}
		data, ok := v.objects[[2]string{bucket, key}]
		if !ok {
			return nil, io.EOF
		}
		return data, nil
	})
	if err != nil {
		t.Fatal(err)
	}
	v.server = httptest.NewServer(gateway)
	t.Cleanup(v.server.Close)
	v.seed()
	return v
}

func strPtr(s string) *string { return &s }

// seed writes the world: tenant A owns KB1 and KBV, tenant B owns the team
// dataset KB2 (A is a normal member of B), tenant C owns KBX; each tenant's
// owner membership (the tag's checker needs an active owner, L29 M6);
// documents; the fork object inventory of KBV's page images.
func (v *env) seed() {
	t, db := v.t, v.db
	valid := string(entity.StatusValid)
	for _, tenant := range []string{TA, TB, TC} {
		if err := db.Create(&entity.Tenant{ID: tenant, Status: strPtr(valid)}).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Create(&entity.UserTenant{ID: "ut-owner-" + tenant[:8], UserID: tenant, TenantID: tenant, Role: "owner",
			InvitedBy: tenant, Status: strPtr(valid)}).Error; err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Create(&entity.UserTenant{ID: "ut-a-b", UserID: TA, TenantID: TB, Role: "normal", InvitedBy: TB,
		Status: strPtr(valid)}).Error; err != nil {
		t.Fatal(err)
	}
	for _, kb := range []struct{ id, tenant, permission string }{{KB1, TA, "me"}, {KBV, TA, "me"}, {KB2, TB, "team"}, {KBX, TC, "me"}} {
		if err := db.Create(&entity.Knowledgebase{ID: kb.id, TenantID: kb.tenant, CreatedBy: kb.tenant, Name: kb.id[:8], EmbdID: "embd",
			Permission: kb.permission, Status: strPtr(valid)}).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, doc := range []struct{ id, kb string }{{D1, KB1}, {D2, KB1}, {D3, KB2}, {DV, KBV}, {DXC, KBX}} {
		if err := db.Create(&entity.Document{ID: doc.id, KbID: doc.kb, ParserID: "naive", ParserConfig: entity.JSONMap{},
			Type: "pdf", CreatedBy: TA, Name: strPtr(doc.id[:8])}).Error; err != nil {
			t.Fatal(err)
		}
	}
	for _, key := range []string{"page-1-pk.png", "page-2-pk.png", "region-1-pk.png", "region-1-lg.png"} {
		if err := db.Create(&entity.ForkObjectInventory{DocID: DV, Bucket: KBV, Key: key, KbID: KBV, TaskID: "t1"}).Error; err != nil {
			t.Fatal(err)
		}
		v.objects[[2]string{KBV, key}] = []byte("png:" + key)
	}
	if err := db.Create(&entity.ForkObjectInventory{DocID: DXC, Bucket: KBX, Key: "x.png", KbID: KBX, TaskID: "t2"}).Error; err != nil {
		t.Fatal(err)
	}
	v.objects[[2]string{KBX, "x.png"}] = []byte("foreign")
}

func datasets(ids ...string) []Dataset {
	owner := map[string]string{KB1: TA, KBV: TA, KB2: TB, KBX: TC}
	out := make([]Dataset, 0, len(ids))
	for _, id := range ids {
		out = append(out, Dataset{ID: id, TenantID: owner[id]})
	}
	return out
}

func tenantsOf(ds []Dataset) []string {
	seen := map[string]bool{}
	var out []string
	for _, tenant := range []string{TA, TB, TC} { // sorted
		for _, d := range ds {
			if d.TenantID == tenant && !seen[tenant] {
				seen[tenant] = true
				out = append(out, tenant)
			}
		}
	}
	return out
}

// register delegates the datasets to user (default tenant A's owner); a
// vision delegation has the visual graph on unless noVisualGraph is set.
func (v *env) register(user string, ds []Dataset, docs []string, vision bool) string {
	v.t.Helper()
	token, err := v.reg.Register(Delegation{UserID: user, TenantIDs: tenantsOf(ds), Datasets: ds, Vision: vision,
		VisualGraph: vision && !v.noVisualGraph, Documents: docs, Deadline: v.now.Add(10 * time.Minute)})
	if err != nil {
		v.t.Fatal(err)
	}
	return token
}

type answer struct {
	status  int
	refusal string
	body    []byte
}

func (v *env) send(token, method, target string, body []byte) answer {
	v.t.Helper()
	req, err := http.NewRequest(method, v.server.URL+target, bytes.NewReader(body))
	if err != nil {
		v.t.Fatal(err)
	}
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	if token != "" {
		req.Header.Set(TokenHeader, token)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		v.t.Fatal(err)
	}
	defer resp.Body.Close()
	out, _ := io.ReadAll(resp.Body)
	return answer{resp.StatusCode, resp.Header.Get(RefusalHeader), out}
}

// ---------------------------------------------------------------- recorded requests

type recordedRequest struct {
	Method string          `json:"method"`
	Path   string          `json:"path"`
	Body   json.RawMessage `json:"body"`
}

func recordedCases(t *testing.T) map[string][]recordedRequest {
	t.Helper()
	var file struct {
		Cases map[string][]recordedRequest `json:"cases"`
	}
	if err := json.Unmarshal(readTestdata(t, "recorded_requests.json"), &file); err != nil {
		t.Fatal(err)
	}
	return file.Cases
}

func (r recordedRequest) bytes() []byte {
	if string(r.Body) == "null" || len(r.Body) == 0 {
		return nil
	}
	return r.Body
}

// recorded returns case name's i-th request whose path contains part.
func recorded(t *testing.T, name, part string, nth int) recordedRequest {
	t.Helper()
	for _, r := range recordedCases(t)[name] {
		if strings.Contains(r.Path, part) {
			if nth == 0 {
				return r
			}
			nth--
		}
	}
	t.Fatalf("no request %q #%d in %s", part, nth, name)
	return recordedRequest{}
}

// recordedSuffix returns case name's i-th request whose path ends in suffix.
func recordedSuffix(t *testing.T, name, suffix string, nth int) recordedRequest {
	t.Helper()
	for _, r := range recordedCases(t)[name] {
		if strings.HasSuffix(r.Path, suffix) {
			if nth == 0 {
				return r
			}
			nth--
		}
	}
	t.Fatalf("no request ending in %q #%d in %s", suffix, nth, name)
	return recordedRequest{}
}

// docMetaCases returns the recorded requests of the fork's doc-meta readers
// (testdata/doc_meta_requests.json: the fork client's serialized bodies, kept
// as strings) by case name.
func docMetaCases(t *testing.T) map[string][]recordedRequest {
	t.Helper()
	var file struct {
		Cases map[string]struct {
			Requests []struct {
				Method string  `json:"method"`
				Path   string  `json:"path"`
				Body   *string `json:"body"`
			} `json:"requests"`
		} `json:"cases"`
	}
	if err := json.Unmarshal(readTestdata(t, "doc_meta_requests.json"), &file); err != nil {
		t.Fatal(err)
	}
	out := map[string][]recordedRequest{}
	for name, c := range file.Cases {
		for _, r := range c.Requests {
			req := recordedRequest{Method: r.Method, Path: r.Path}
			if r.Body != nil {
				req.Body = json.RawMessage(*r.Body)
			}
			out[name] = append(out[name], req)
		}
	}
	return out
}

// docMeta returns doc-meta case name's i-th request whose path ends in suffix.
func docMeta(t *testing.T, name, suffix string, nth int) recordedRequest {
	t.Helper()
	for _, r := range docMetaCases(t)[name] {
		if strings.HasSuffix(r.Path, suffix) {
			if nth == 0 {
				return r
			}
			nth--
		}
	}
	t.Fatalf("no doc-meta request ending in %q #%d in %s", suffix, nth, name)
	return recordedRequest{}
}

// The recorded doc-meta cases and the offset the recording's fake returned.
const (
	caseMetaGet    = "S26_get"
	caseMetaByKBs  = "S27_get_flatted_meta_by_kbs"
	caseMetaByIDs  = "SM_get_metadata_for_documents"
	caseMetaExists = "index_exist"
	recordedOffset = "22222222-2222-5222-8222-222222222222"
)

// caseScopes are the delegations the recorded cases ran with.
var caseScopes = map[string]struct {
	ds     []string
	docs   []string
	vision bool
	shapes []string
}{
	"T1":    {[]string{KB1}, nil, false, []string{"S1", shapeHybrid}},
	"T2":    {[]string{KB1, KB2}, nil, false, []string{"S1", shapeHybrid, "S1", shapeHybrid}},
	"T3":    {[]string{KB1}, []string{D1}, false, []string{"S1", shapeHybrid}},
	"T7":    {[]string{KB1}, nil, false, []string{"S1", shapeHybrid, "S1", shapeHybrid}},
	"T7d":   {[]string{KB1}, []string{D1}, false, []string{"S1", shapeHybrid, shapeDocumentScroll}},
	"P1":    {[]string{KB1}, []string{D1}, false, []string{"S1", shapeHybrid, shapeDocumentScroll, shapeDocumentScroll}},
	"T8":    {[]string{KB1}, nil, false, []string{"S1", shapeHybrid, shapeRetrieve}},
	"T9":    {[]string{KB1}, nil, false, []string{"S1", shapeHybrid, shapeGroupText}},
	"T12":   {[]string{KB1}, nil, false, []string{"S1", shapeHybrid}},
	"T13":   {[]string{KB1}, nil, false, []string{shapeDense}},
	"T13d":  {[]string{KB1}, []string{D1}, false, []string{shapeDense}},
	"SIM":   {[]string{KB1}, nil, false, []string{"S1", shapeHybrid}},
	"V1":    {[]string{KBV}, nil, true, visionShapes(shapeVision)},
	"V2":    {[]string{KBV}, nil, true, visionShapes(shapeVision)},
	"V3":    {[]string{KBV}, nil, true, splitShapes()},
	"Vdoc":  {[]string{KBV}, []string{DV}, true, visionShapes(shapeVision)},
	"Vthr":  {[]string{KBV}, nil, true, visionShapes(shapeVision)},
	"Vint8": {[]string{KBV}, nil, true, visionShapes(shapeVision)},
	"VT":    {[]string{KB1, KBV}, nil, true, visionShapes(shapeVision)},
	"Vcomp": {[]string{KBV}, nil, true, visionShapes(shapeVision)},
	"TB":    {[]string{KB1, KB2}, nil, false, []string{"S1", shapeHybrid, "S1", shapeHybrid, shapeRetrieve, shapeRetrieve}},
	// Q1-vg: the visual-graph neighbour expansion after the vision searches (two
	// relation scrolls, one by-id fetch); VGdoc ends at the fetch, which the
	// recording's fake refused (a cross-document neighbour, q1vg_plan.md).
	"VG":    {[]string{KBV}, nil, true, append(visualGraphShapes(), shapeHydration, shapeGroupText, shapeGroupVision)},
	"VGdoc": {[]string{KBV}, []string{DV}, true, visualGraphShapes()},
}

func visionShapes(maxSim string) []string {
	return []string{"S1", shapeHybrid, maxSim, maxSim, shapeVisionSparse, shapeVisionSparse, shapeHydration, shapeGroupText, shapeGroupVision}
}

// splitShapes are V3's (RC-247): stages 3, the per-dataset collection with
// vision_global (S23s), the legacy collection without it (S19).
func splitShapes() []string {
	return []string{"S1", shapeHybrid, shapeVisionSplit, shapeVision, shapeVisionSparse, shapeVisionSparse, shapeHydration, shapeGroupText, shapeGroupVision}
}

func visualGraphShapes() []string {
	return []string{"S1", shapeHybrid, shapeVision, shapeVision, shapeVisionSparse, shapeVisionSparse,
		shapeVisualGraph, shapeVisualGraph, shapeNeighbourFetch}
}

// shapeOf classifies an admitted request with the gateway's own checks.
func shapeOf(t *testing.T, e *delegation, r recordedRequest) string {
	t.Helper()
	path := strings.TrimPrefix(strings.SplitN(r.Path, "?", 2)[0], "/qdrant")
	m := collectionPath.FindStringSubmatch(path)
	if m == nil || r.Method == http.MethodGet {
		return ""
	}
	if m[2] == "/index" {
		return "S1"
	}
	parsed, err := forkindex.StrictJSON(r.bytes())
	if err != nil {
		t.Fatal(err)
	}
	kind := e.collections[m[1]]
	switch m[2] {
	case "/points/query":
		shape, err := e.checkQuery(kind, parsed)
		if err != nil {
			t.Fatalf("%s: %v", r.Path, err)
		}
		return shape
	case "/points/scroll":
		body := parsed.(map[string]any)
		delete(body, "offset")
		shape, err := e.checkScroll(kind, body)
		if err != nil {
			t.Fatalf("%s: %v", r.Path, err)
		}
		return shape
	case "/points":
		switch kind {
		case visionCollection:
			return shapeNeighbourFetch
		case docMetaCollection:
			return shapeDocMeta
		}
		return shapeRetrieve
	}
	return ""
}

// Every request the Q1-b worker sent in the recorded branches is admitted,
// forwarded byte for byte (PUT index answered, never forwarded) and classified
// as the inventory's shape.
func TestRecordedRequestsAreAdmitted(t *testing.T) {
	cases := recordedCases(t)
	if len(cases) != len(caseScopes) {
		t.Fatalf("recorded cases %d, scopes %d", len(cases), len(caseScopes))
	}
	for name, requests := range cases {
		t.Run(name, func(t *testing.T) {
			v := newEnv(t)
			scope := caseScopes[name]
			token := v.register(TA, datasets(scope.ds...), scope.docs, scope.vision)
			v.qdrant.paginate = name == "P1"
			if name == "Vdoc" {
				v.qdrant.scrollPoints = []any{map[string]any{"id": "x", "payload": map[string]any{"kb_id": KBV, "doc_id": DV}}}
			}
			if name == "T8" || name == "TB" {
				v.qdrant.retrievePoints = []any{map[string]any{"id": "p", "payload": map[string]any{"kb_id": KB1, "doc_id": D1}}}
			}
			var shapes []string
			for i, r := range requests {
				before := len(v.qdrant.forwarded())
				got := v.send(token, r.Method, r.Path, r.bytes())
				if got.status != http.StatusOK || got.refusal != "" {
					t.Fatalf("request %d %s %s: status %d refusal %q body %s", i, r.Method, r.Path, got.status, got.refusal, got.body)
				}
				after := v.qdrant.forwarded()
				switch {
				case strings.Contains(r.Path, "/index"):
					if len(after) == before || after[len(after)-1].Method == http.MethodPut {
						t.Fatalf("PUT index forwarded, or the live schema not read: %+v", after[before:])
					}
				case strings.HasPrefix(r.Path, "/qdrant/"):
					last := after[len(after)-1]
					if len(after) != before+1 || last.Method != r.Method || "/qdrant"+last.Path != strings.SplitN(r.Path, "?", 2)[0] ||
						!bytes.Equal(last.Body, r.bytes()) {
						t.Fatalf("request %d not forwarded verbatim: %+v", i, last)
					}
				}
				if shape := shapeOf(t, v.reg.entries[token], r); shape != "" {
					shapes = append(shapes, shape)
				}
			}
			if !reflect.DeepEqual(shapes, scope.shapes) {
				t.Fatalf("shapes %v, want %v", shapes, scope.shapes)
			}
			if refused := v.reg.Refused(token); refused != nil {
				t.Fatalf("refusals %v", refused)
			}
		})
	}
}

// ---------------------------------------------------------------- refusals

// mutate parses a recorded body, applies change and re-encodes it.
func mutate(t *testing.T, r recordedRequest, change func(body map[string]any)) []byte {
	t.Helper()
	parsed, err := forkindex.StrictJSON(r.bytes())
	if err != nil {
		t.Fatal(err)
	}
	body := parsed.(map[string]any)
	change(body)
	out, err := json.Marshal(body)
	if err != nil {
		t.Fatal(err)
	}
	return out
}

func prefetchFilter(body map[string]any, i int) map[string]any {
	return body["prefetch"].([]any)[i].(map[string]any)["filter"].(map[string]any)
}

func bothFilters(body map[string]any, change func(filter map[string]any)) {
	change(prefetchFilter(body, 0))
	change(prefetchFilter(body, 1))
}

func dropMust(filter map[string]any, keep func(clause map[string]any) bool) {
	var out []any
	for _, clause := range filter["must"].([]any) {
		if keep(clause.(map[string]any)) {
			out = append(out, clause)
		}
	}
	filter["must"] = out
}

func clauseKey(clause map[string]any) string {
	if key, ok := clause["key"].(string); ok {
		return key
	}
	if empty, ok := clause["is_empty"].(map[string]any); ok {
		return "is_empty:" + empty["key"].(string)
	}
	return ""
}

func setAny(filter map[string]any, key string, values ...any) {
	for _, clause := range filter["must"].([]any) {
		c := clause.(map[string]any)
		if c["key"] == key {
			c["match"] = map[string]any{"any": values}
			return
		}
	}
	filter["must"] = append(filter["must"].([]any), map[string]any{"key": key, "match": map[string]any{"any": values}})
}

// retiredUnembeddedClause is the PB-3 query-time clause (F-Q-21) the worker
// sent before remedy B moved the rule to index time; the gateway refuses it.
func retiredUnembeddedClause() map[string]any {
	var v map[string]any
	if err := json.Unmarshal([]byte(`{"must":[{"key":"content_with_weight","match":{"value":""}},{"is_empty":{"key":"question_kwd"}},`+
		`{"should":[{"is_empty":{"key":"artifact_label"}},{"key":"artifact_label","match":{"value":""}}]}]}`), &v); err != nil {
		panic(err)
	}
	return v
}

// setValue sets key's match-value clause.
func setValue(filter map[string]any, key string, value any) {
	for _, clause := range filter["must"].([]any) {
		c := clause.(map[string]any)
		if c["key"] == key {
			c["match"] = map[string]any{"value": value}
			return
		}
	}
	filter["must"] = append(filter["must"].([]any), map[string]any{"key": key, "match": map[string]any{"value": value}})
}

func addMustNot(filter map[string]any, clause any) {
	list, _ := filter["must_not"].([]any)
	filter["must_not"] = append(list, clause)
}

// setLimits sets a hybrid query's limit and both prefetch limits.
func setLimits(b map[string]any, limit json.Number) {
	b["limit"] = limit
	b["prefetch"].([]any)[0].(map[string]any)["limit"] = limit
	b["prefetch"].([]any)[1].(map[string]any)["limit"] = limit
}

func TestRefusals(t *testing.T) {
	hybrid := recorded(t, "T1", "/points/query", 0)
	hybridDocs := recorded(t, "T3", "/points/query", 0)
	vision := recorded(t, "V1", "_vision/points/query", 0)
	stages3 := recorded(t, "V3", "_vision/points/query", 0)
	visionSparse := recorded(t, "V1", "_vision/points/query", 2)
	scrollDocs := recorded(t, "T7d", "/points/scroll", 0)
	group := recorded(t, "T9", "/points/scroll", 0)
	retrieve := recorded(t, "T8", "/points", 1)
	dense := recorded(t, "T13", "/points/query", 0)
	relation := recordedSuffix(t, "VG", "/points/scroll", 0)
	fetch := recordedSuffix(t, "VG", "_vision/points", 0)
	put := recorded(t, "T1", "/index", 0)
	metaGet := docMeta(t, caseMetaGet, "/points", 0)
	metaByKBs := docMeta(t, caseMetaByKBs, "/points/scroll", 0)
	metaByIDs := docMeta(t, caseMetaByIDs, "/points/scroll", 0)
	text := "/qdrant/collections/ragflow_" + TA
	visionColl := "/qdrant/collections/ragflow_" + TA + "_" + KBV + "_vision"
	meta := "/qdrant/collections/ragflow_doc_meta_" + TA
	relationFilter := func(change func(f map[string]any)) []byte {
		return mutate(t, relation, func(b map[string]any) { change(b["filter"].(map[string]any)) })
	}
	metaFilter := func(r recordedRequest, change func(f map[string]any)) []byte {
		return mutate(t, r, func(b map[string]any) { change(b["filter"].(map[string]any)) })
	}
	// The recorded S27 names KB1 and KB2; the refusal delegation holds KB1
	// only, so the recorded body itself is the undelegated-dataset cell, and
	// byKB1 is its delegated form for the other cells.
	byKB1 := func(f map[string]any) { setAny(f, "kb_id", KB1) }

	type tc struct {
		name, method, path string
		body               []byte
		docs               []string
		want               string
	}
	cases := []tc{
		// writes and unrecorded endpoints
		{"create collection", "PUT", text, []byte(`{}`), nil, RefusalRoute},
		{"upsert", "PUT", text + "/points", []byte(`{"points":[]}`), nil, RefusalRoute},
		{"delete points", "POST", text + "/points/delete", []byte(`{"points":["x"]}`), nil, RefusalRoute},
		{"patch collection", "PATCH", text, []byte(`{}`), nil, RefusalRoute},
		{"delete collection", "DELETE", text, nil, nil, RefusalRoute},
		{"count", "POST", text + "/points/count", []byte(`{}`), nil, RefusalRoute},
		{"list collections", "GET", "/qdrant/collections", nil, nil, RefusalRoute},
		{"version", "GET", "/qdrant/", nil, nil, RefusalRoute},
		{"unknown endpoint", "GET", "/state/x", nil, nil, RefusalRoute},
		{"llm cache", "POST", "/llm_cache", []byte(`{}`), nil, RefusalRoute},
		{"exists by GET", "GET", "/documents/exists", nil, nil, RefusalRoute},
		// collections outside the delegation
		{"other tenant's collection", "POST", "/qdrant/collections/ragflow_" + TC + "/points/query", hybrid.bytes(), nil, RefusalCollection},
		{"other tenant's doc-meta exists", "GET", "/qdrant/collections/ragflow_doc_meta_" + TC + "/exists", nil, nil, RefusalCollection},
		{"other tenant's doc-meta by id", "POST", "/qdrant/collections/ragflow_doc_meta_" + TC + "/points", metaGet.bytes(), nil, RefusalCollection},
		{"other tenant's doc-meta scroll", "POST", "/qdrant/collections/ragflow_doc_meta_" + TC + "/points/scroll", metaByIDs.bytes(), nil, RefusalCollection},
		{"vision collection without vision", "GET", visionColl + "/exists", nil, nil, RefusalCollection},
		{"query string on a read", "POST", text + "/points/query?timeout=5", hybrid.bytes(), nil, RefusalQueryString},
		{"body on exists", "GET", text + "/exists", []byte(`{}`), nil, RefusalBody},
		{"not strict json", "POST", text + "/points/query", []byte(`{"limit":1,"limit":2}`), nil, RefusalBody},
		// leaf filters
		{"missing kb_id on one prefetch", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			dropMust(prefetchFilter(b, 1), func(c map[string]any) bool { return clauseKey(c) != "kb_id" })
		}), nil, RefusalFilter},
		{"missing kb_id on both prefetches", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) { dropMust(f, func(c map[string]any) bool { return clauseKey(c) != "kb_id" }) })
		}), nil, RefusalFilter},
		{"foreign kb", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) { setAny(f, "kb_id", KB1, KBX) })
		}), nil, RefusalKBScope},
		{"empty kb list", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) { setAny(f, "kb_id") })
		}), nil, RefusalFilter},
		{"navigation exclusion dropped", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) {
				dropMust(f, func(c map[string]any) bool { return clauseKey(c) != "is_empty:navigation_kind_kwd" })
			})
		}), nil, RefusalFilter},
		{"group exclusion dropped", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) {
				dropMust(f, func(c map[string]any) bool { return clauseKey(c) != "is_empty:artifact_group_kind" })
			})
		}), nil, RefusalFilter},
		{"availability dropped", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) { delete(f, "must_not") })
		}), nil, RefusalFilter},
		// G1: the retired PB-3 clause is refused on the text similarity leaves
		{"retired unembedded-text clause on the hybrid leaves", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) { addMustNot(f, retiredUnembeddedClause()) })
		}), nil, RefusalFilter},
		{"retired unembedded-text clause on S14", "POST", text + "/points/query", mutate(t, dense, func(b map[string]any) {
			addMustNot(b["filter"].(map[string]any), retiredUnembeddedClause())
		}), nil, RefusalFilter},
		{"extra condition", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) { setAny(f, "tag_kwd", "x") })
		}), nil, RefusalFilter},
		{"should clause", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) { f["should"] = []any{} })
		}), nil, RefusalFilter},
		{"prefetch filters differ", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			setAny(prefetchFilter(b, 1), "doc_id", D1)
		}), nil, RefusalFilter},
		{"foreign document", "POST", text + "/points/query", mutate(t, hybridDocs, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) { setAny(f, "doc_id", D1, D2) })
		}), []string{D1}, RefusalDocScope},
		{"document restriction dropped", "POST", text + "/points/query", hybrid.bytes(), []string{D1}, RefusalDocScope},
		{"dense-only without doc_id under a restriction", "POST", text + "/points/query", dense.bytes(), []string{D1}, RefusalDocScope},
		{"vision filter without the context exclusion", "POST", visionColl + "/points/query", mutate(t, vision, func(b map[string]any) {
			f := prefetchFilter(b, 0)
			f["must_not"] = f["must_not"].([]any)[:1]
		}), nil, RefusalFilter},
		{"vision foreign kb", "POST", visionColl + "/points/query", mutate(t, vision, func(b map[string]any) {
			setAny(prefetchFilter(b, 0), "kb_id", KBX)
		}), nil, RefusalKBScope},
		{"vision without doc_id under a restriction", "POST", visionColl + "/points/query", vision.bytes(), []string{DV}, RefusalDocScope},
		{"three-stage base without kb_id", "POST", visionColl + "/points/query", mutate(t, stages3, func(b map[string]any) {
			bothSplitBases(b, func(base map[string]any) {
				dropMust(base, func(c map[string]any) bool { return clauseKey(c) != "kb_id" })
			})
		}), nil, RefusalFilter},
		{"filter moved to the outer stage", "POST", visionColl + "/points/query", mutate(t, stages3, func(b map[string]any) {
			outer := b["prefetch"].([]any)[0].(map[string]any)
			inner := outer["prefetch"].(map[string]any)
			outer["filter"] = inner["filter"]
			delete(inner, "filter")
		}), nil, RefusalBody},
		{"top-level filter on MaxSim", "POST", visionColl + "/points/query", mutate(t, vision, func(b map[string]any) {
			b["filter"] = prefetchFilter(b, 0)
		}), nil, RefusalBody},
		{"vision sparse foreign kb", "POST", visionColl + "/points/query", mutate(t, visionSparse, func(b map[string]any) {
			setAny(b["filter"].(map[string]any), "kb_id", KBV, KBX)
		}), nil, RefusalKBScope},
		// envelopes
		{"with_vector true on a query", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) { b["with_vector"] = true }), nil, RefusalWithVector},
		{"with_vector list on a query", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) { b["with_vector"] = []any{"dense"} }), nil, RefusalWithVector},
		{"with_vector on a vision query", "POST", visionColl + "/points/query", mutate(t, vision, func(b map[string]any) { b["with_vector"] = true }), nil, RefusalWithVector},
		{"with_vector on a scroll", "POST", text + "/points/scroll", mutate(t, scrollDocs, func(b map[string]any) {
			b["with_vector"] = []any{"dense", "sparse", "text_lexical"}
		}), []string{D1}, RefusalWithVector},
		{"payload off", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) { b["with_payload"] = false }), nil, RefusalBody},
		{"weighted fusion", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) { b["query"] = map[string]any{"fusion": "dbsf"} }), nil, RefusalBody},
		{"limit over Qdrant's usize", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			setLimits(b, json.Number("18446744073709551616"))
		}), nil, RefusalLimit},
		{"negative limit", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) { setLimits(b, json.Number("-1")) }), nil, RefusalLimit},
		{"zero limit", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) { setLimits(b, json.Number("0")) }), nil, RefusalLimit},
		{"prefetch limit differs", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			b["prefetch"].([]any)[0].(map[string]any)["limit"] = 5
		}), nil, RefusalLimit},
		{"scroll page size", "POST", text + "/points/scroll", mutate(t, scrollDocs, func(b map[string]any) { b["limit"] = 10000 }), []string{D1}, RefusalLimit},
		{"case variant key", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			b["With_payload"] = true
		}), nil, RefusalBody},
		{"rescore other oversampling", "POST", visionColl + "/points/query", mutate(t, vision, func(b map[string]any) {
			b["params"] = map[string]any{"quantization": map[string]any{"rescore": true, "oversampling": 8}}
		}), nil, RefusalBody},
		{"exact search params", "POST", visionColl + "/points/query", mutate(t, vision, func(b map[string]any) {
			b["params"] = map[string]any{"exact": true}
		}), nil, RefusalBody},
		{"text-lexical leg", "POST", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			b["prefetch"].([]any)[1].(map[string]any)["using"] = "text_lexical"
		}), nil, RefusalBody},
		// scrolls
		{"scroll foreign kb", "POST", text + "/points/scroll", mutate(t, scrollDocs, func(b map[string]any) {
			setAny(b["filter"].(map[string]any), "kb_id", KBX)
		}), []string{D1}, RefusalKBScope},
		{"group lookup foreign document", "POST", text + "/points/scroll", mutate(t, group, func(b map[string]any) {
			setAny(b["filter"].(map[string]any), "doc_id", D2)
		}), []string{D1}, RefusalDocScope},
		{"unfiltered scroll", "POST", text + "/points/scroll", mutate(t, scrollDocs, func(b map[string]any) { delete(b, "filter") }), []string{D1}, RefusalBody},
		{"kb-only scroll (tag/doc-meta shape)", "POST", text + "/points/scroll", mutate(t, scrollDocs, func(b map[string]any) {
			b["filter"] = map[string]any{"must": []any{map[string]any{"key": "kb_id", "match": map[string]any{"any": []any{KB1}}}}}
		}), []string{D1}, RefusalFilter},
		{"retrieve two ids", "POST", text + "/points", mutate(t, retrieve, func(b map[string]any) { b["ids"] = []any{"a", "b"} }), nil, RefusalBody},
		{"retrieve with all vectors", "POST", text + "/points", mutate(t, retrieve, func(b map[string]any) { b["with_vector"] = true }), nil, RefusalWithVector},
		{"retrieve with a filter", "POST", text + "/points", mutate(t, retrieve, func(b map[string]any) { b["filter"] = map[string]any{} }), nil, RefusalBody},
		// visual-graph relation scroll (S24, q1vg_plan.md)
		{"relation scroll without vision", "POST", text + "/points/scroll", relation.bytes(), nil, RefusalFilter},
		{"relation scroll foreign kb", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) { setAny(f, "kb_id", KBV, KBX) }), nil, RefusalKBScope},
		{"relation scroll with the availability exclusion", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) {
			f["must_not"] = []any{map[string]any{"key": "available_int", "range": map[string]any{"lt": json.Number("1.0")}}}
		}), nil, RefusalFilter},
		{"relation scroll other marker", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) { setAny(f, "visual_graph_kwd", "vg2") }), nil, RefusalFilter},
		{"relation scroll other relation kind", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) { setAny(f, "important_kwd", "adjacent") }), nil, RefusalFilter},
		{"relation scroll two relation kinds", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) {
			setAny(f, "important_kwd", "visually_similar", "adjacent")
		}), nil, RefusalFilter},
		{"relation scroll entity rows", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) { setAny(f, "knowledge_graph_kwd", "entity") }), nil, RefusalFilter},
		{"relation scroll both endpoints", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) { setAny(f, "to_entity_kwd", "fig:"+DV+":1:vp1pk") }), nil, RefusalFilter},
		{"relation scroll without an endpoint", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) {
			dropMust(f, func(c map[string]any) bool { return clauseKey(c) != "from_entity_kwd" })
		}), nil, RefusalFilter},
		{"relation scroll name not a figure", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) { setAny(f, "from_entity_kwd", "txt:"+DV+":1:c1") }), nil, RefusalFilter},
		{"relation scroll empty names", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) { setAny(f, "from_entity_kwd") }), nil, RefusalFilter},
		{"relation scroll figure of another document", "POST", text + "/points/scroll", relation.bytes(), []string{D1}, RefusalDocScope},
		{"relation scroll with an exclusion", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) {
			f["must"] = append(f["must"].([]any), map[string]any{"is_empty": map[string]any{"key": "navigation_kind_kwd"}})
		}), nil, RefusalFilter},
		{"relation scroll with a vector", "POST", text + "/points/scroll", mutate(t, relation, func(b map[string]any) { b["with_vector"] = []any{"dense"} }), nil, RefusalWithVector},
		{"GraphRAG subgraph scroll (S4)", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) {
			f["must"] = []any{map[string]any{"key": "kb_id", "match": map[string]any{"any": []any{KBV}}},
				map[string]any{"key": "knowledge_graph_kwd", "match": map[string]any{"any": []any{"subgraph"}}}}
		}), nil, RefusalFilter},
		{"GraphRAG entity scroll (S6)", "POST", text + "/points/scroll", relationFilter(func(f map[string]any) {
			f["must"] = []any{map[string]any{"key": "entities_kwd", "match": map[string]any{"any": []any{"x"}}},
				map[string]any{"key": "kb_id", "match": map[string]any{"any": []any{KBV}}},
				map[string]any{"key": "knowledge_graph_kwd", "match": map[string]any{"any": []any{"entity"}}},
				map[string]any{"key": "visual_graph_kwd", "match": map[string]any{"any": []any{"vg1"}}}}
		}), nil, RefusalFilter},
		// visual-graph neighbour fetch (S25)
		{"neighbour fetch without vision", "POST", visionColl + "/points", fetch.bytes(), nil, RefusalCollection},
		{"neighbour fetch with the dense vector (S17 body)", "POST", visionColl + "/points", retrieve.bytes(), nil, RefusalWithVector},
		{"neighbour fetch with all vectors", "POST", visionColl + "/points", mutate(t, fetch, func(b map[string]any) { b["with_vector"] = true }), nil, RefusalWithVector},
		{"neighbour fetch without payload", "POST", visionColl + "/points", mutate(t, fetch, func(b map[string]any) { b["with_payload"] = false }), nil, RefusalBody},
		{"neighbour fetch empty ids", "POST", visionColl + "/points", mutate(t, fetch, func(b map[string]any) { b["ids"] = []any{} }), nil, RefusalBody},
		{"neighbour fetch empty id", "POST", visionColl + "/points", mutate(t, fetch, func(b map[string]any) { b["ids"] = []any{""} }), nil, RefusalBody},
		{"neighbour fetch negative id", "POST", visionColl + "/points", mutate(t, fetch, func(b map[string]any) { b["ids"] = []any{json.Number("-1")} }), nil, RefusalBody},
		{"neighbour fetch with a filter", "POST", visionColl + "/points", mutate(t, fetch, func(b map[string]any) { b["filter"] = map[string]any{} }), nil, RefusalBody},
		{"neighbour fetch on the text collection", "POST", text + "/points", fetch.bytes(), nil, RefusalBody},
		// doc-meta collection (S26-S28, w2c_audit.md §4): routes
		{"doc-meta collection info", "GET", meta, nil, nil, RefusalRoute},
		{"doc-meta query", "POST", meta + "/points/query", hybrid.bytes(), nil, RefusalRoute},
		{"doc-meta index", "PUT", meta + "/index?wait=true", put.bytes(), nil, RefusalRoute},
		{"doc-meta create collection", "PUT", meta, []byte(`{"vectors":{}}`), nil, RefusalRoute},
		{"doc-meta upsert", "PUT", meta + "/points", []byte(`{"points":[]}`), nil, RefusalRoute},
		{"doc-meta delete points", "POST", meta + "/points/delete", []byte(`{"points":["x"]}`), nil, RefusalRoute},
		{"doc-meta delete collection", "DELETE", meta, nil, nil, RefusalRoute},
		// S26 envelope
		{"doc-meta by id without the vector", "POST", meta + "/points", mutate(t, metaGet, func(b map[string]any) { b["with_vector"] = false }), nil, RefusalWithVector},
		{"doc-meta by id two ids", "POST", meta + "/points", mutate(t, metaGet, func(b map[string]any) { b["ids"] = []any{D1, D2} }), nil, RefusalBody},
		{"doc-meta by id with a filter", "POST", meta + "/points", mutate(t, metaGet, func(b map[string]any) { b["filter"] = map[string]any{} }), nil, RefusalBody},
		// S27 filter and envelope
		{"doc-meta by datasets undelegated dataset", "POST", meta + "/points/scroll", metaByKBs.bytes(), nil, RefusalKBScope},
		{"doc-meta by datasets with a vector", "POST", meta + "/points/scroll", mutate(t, metaByKBs, func(b map[string]any) { b["with_vector"] = true }), nil, RefusalWithVector},
		{"doc-meta by datasets with the dense vector", "POST", meta + "/points/scroll", mutate(t, metaByKBs, func(b map[string]any) { b["with_vector"] = []any{"dense"} }), nil, RefusalWithVector},
		{"doc-meta by datasets other page size", "POST", meta + "/points/scroll", mutate(t, metaByKBs, func(b map[string]any) { b["limit"] = 1000 }), nil, RefusalLimit},
		{"doc-meta by datasets with an exclusion", "POST", meta + "/points/scroll", metaFilter(metaByKBs, func(f map[string]any) {
			byKB1(f)
			f["must_not"] = []any{map[string]any{"key": "available_int", "range": map[string]any{"lt": 1}}}
		}), nil, RefusalFilter},
		{"doc-meta by datasets with an is_empty clause", "POST", meta + "/points/scroll", metaFilter(metaByKBs, func(f map[string]any) {
			byKB1(f)
			f["must"] = append(f["must"].([]any), map[string]any{"is_empty": map[string]any{"key": "navigation_kind_kwd"}})
		}), nil, RefusalFilter},
		{"doc-meta by datasets with a second key", "POST", meta + "/points/scroll", metaFilter(metaByKBs, func(f map[string]any) {
			byKB1(f)
			setAny(f, "doc_id", D1)
		}), nil, RefusalFilter},
		{"doc-meta by datasets empty list", "POST", meta + "/points/scroll", metaFilter(metaByKBs, func(f map[string]any) { setAny(f, "kb_id", []any{}...) }), nil, RefusalFilter},
		// S28 filter
		{"doc-meta by ids undelegated dataset", "POST", meta + "/points/scroll", metaFilter(metaByIDs, func(f map[string]any) { setValue(f, "kb_id", KBX) }), nil, RefusalKBScope},
		{"doc-meta by ids dataset not a string", "POST", meta + "/points/scroll", metaFilter(metaByIDs, func(f map[string]any) { setValue(f, "kb_id", 1) }), nil, RefusalFilter},
		{"doc-meta by ids dataset as a list", "POST", meta + "/points/scroll", metaFilter(metaByIDs, func(f map[string]any) {
			f["must"] = []any{map[string]any{"key": "kb_id", "match": map[string]any{"any": []any{KB1}}}, f["must"].([]any)[1]}
		}), nil, RefusalFilter},
		{"doc-meta by ids empty ids", "POST", meta + "/points/scroll", metaFilter(metaByIDs, func(f map[string]any) { setAny(f, "id", []any{}...) }), nil, RefusalFilter},
		{"doc-meta by ids id not a string", "POST", meta + "/points/scroll", metaFilter(metaByIDs, func(f map[string]any) { setAny(f, "id", 7) }), nil, RefusalFilter},
		{"doc-meta by ids without the ids", "POST", meta + "/points/scroll", metaFilter(metaByIDs, func(f map[string]any) { f["must"] = f["must"].([]any)[:1] }), nil, RefusalFilter},
		{"doc-meta by ids with a third clause", "POST", meta + "/points/scroll", metaFilter(metaByIDs, func(f map[string]any) { setAny(f, "doc_id", D1) }), nil, RefusalFilter},
		// doc-meta shapes on other kinds, other kinds' shapes on doc-meta
		{"doc-meta by datasets on the text collection", "POST", text + "/points/scroll", metaFilter(metaByKBs, byKB1), nil, RefusalFilter},
		{"doc-meta by ids on the text collection", "POST", text + "/points/scroll", metaByIDs.bytes(), nil, RefusalFilter},
		{"doc-meta by datasets on the vision collection", "POST", visionColl + "/points/scroll", metaFilter(metaByKBs, byKB1), nil, RefusalFilter},
		{"doc-meta by ids on the vision collection", "POST", visionColl + "/points/scroll", metaByIDs.bytes(), nil, RefusalFilter},
		{"document scroll (S16) on doc-meta", "POST", meta + "/points/scroll", scrollDocs.bytes(), []string{D1}, RefusalFilter},
		{"group lookup (S18) on doc-meta", "POST", meta + "/points/scroll", group.bytes(), nil, RefusalFilter},
		{"neighbour fetch (S25, four ids) on doc-meta", "POST", meta + "/points", fetch.bytes(), nil, RefusalBody},
		{"neighbour fetch envelope (one id, no vector) on doc-meta", "POST", meta + "/points", mutate(t, fetch, func(b map[string]any) {
			b["ids"] = b["ids"].([]any)[:1]
		}), nil, RefusalWithVector},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KB1, KBV), c.docs, !strings.Contains(c.name, "without vision"))
			if c.docs != nil && c.docs[0] == DV {
				token = v.register(TA, datasets(KBV), c.docs, true)
			}
			got := v.send(token, c.method, c.path, c.body)
			if got.status != http.StatusForbidden || got.refusal != c.want {
				t.Fatalf("status %d refusal %q, want 403 %q (%s)", got.status, got.refusal, c.want, got.body)
			}
			if forwarded := v.qdrant.forwarded(); len(forwarded) != 0 {
				t.Fatalf("refused request reached Qdrant: %+v", forwarded)
			}
			if refused := v.reg.Refused(token); !reflect.DeepEqual(refused, []string{c.want}) {
				t.Fatalf("ledger %v", refused)
			}
		})
	}
}

func TestTokens(t *testing.T) {
	v := newEnv(t)
	token := v.register(TA, datasets(KB1), nil, false)
	exists := "/qdrant/collections/ragflow_" + TA + "/exists"
	if got := v.send("", "GET", exists, nil); got.status != 403 || got.refusal != RefusalTokenMissing {
		t.Fatalf("missing token: %+v", got)
	}
	if got := v.send("forged-token-0123456789", "GET", exists, nil); got.status != 403 || got.refusal != RefusalTokenUnknown {
		t.Fatalf("unknown token: %+v", got)
	}
	if got := v.send(token, "GET", exists, nil); got.status != 200 {
		t.Fatalf("live token: %+v", got)
	}
	v.now = v.now.Add(10 * time.Minute) // the deadline
	if got := v.send(token, "GET", exists, nil); got.status != 403 || got.refusal != RefusalTokenExpired {
		t.Fatalf("expired token: %+v", got)
	}
	if refused := v.reg.Refused(token); !reflect.DeepEqual(refused, []string{RefusalTokenExpired}) {
		t.Fatalf("an expired delegation keeps its ledger until Release: %v", refused)
	}
	v.reg.Release(token)
	if got := v.send(token, "GET", exists, nil); got.refusal != RefusalTokenUnknown || v.reg.Refused(token) != nil {
		t.Fatalf("released token: %+v", got)
	}
	if len(v.qdrant.forwarded()) != 1 {
		t.Fatalf("only the live request reaches Qdrant: %+v", v.qdrant.forwarded())
	}
}

// The refusal marker never carries a text the route's error mapping reads as
// not_found or as HTTP 401 (plan v2.1 R6), whatever the request named.
func TestRefusalCodesNeverMapToRouteErrors(t *testing.T) {
	for _, code := range RefusalCodes {
		lower := strings.ToLower(code)
		for _, banned := range []string{"not_found", "401", "unauthorized"} {
			if strings.Contains(lower, banned) {
				t.Fatalf("refusal code %q contains %q", code, banned)
			}
		}
	}
	v := newEnv(t)
	token := v.register(TA, datasets(KB1), nil, false)
	got := v.send(token, "GET", "/qdrant/collections/ragflow_401_unauthorized_not_found/exists", nil)
	if got.refusal != RefusalCollection || strings.Contains(string(got.body), "401") {
		t.Fatalf("request text echoed: %+v %s", got, got.body)
	}
}

func TestPutIndexIsAnsweredFromTheLiveSchema(t *testing.T) {
	put := recorded(t, "T1", "/index", 0)
	v := newEnv(t)
	token := v.register(TA, datasets(KB1, KBV), nil, true)
	got := v.send(token, "PUT", put.Path, put.bytes())
	if got.status != 200 || !bytes.Contains(got.body, []byte(`"status":"completed"`)) {
		t.Fatalf("matching index: %+v %s", got, got.body)
	}
	for _, f := range v.qdrant.forwarded() {
		if f.Method != http.MethodGet {
			t.Fatalf("PUT index forwarded: %+v", f)
		}
	}
	// The live index differs (another tokenizer) or is absent: refused.
	info := readTestdata(t, "text_collection_info.json")
	for name, live := range map[string][]byte{
		"tokenizer differs": bytes.Replace(info, []byte(`"tokenizer": "multilingual"`), []byte(`"tokenizer": "word"`), 1),
		"index absent":      bytes.Replace(info, []byte(`"content_with_weight"`), []byte(`"other_field"`), 1),
		"keyword index":     bytes.Replace(info, []byte(`"data_type": "text"`), []byte(`"data_type": "keyword"`), 1),
	} {
		v.qdrant.textInfo = live
		if got := v.send(token, "PUT", put.Path, put.bytes()); got.status != 403 || got.refusal != RefusalIndexSchema {
			t.Fatalf("%s: %+v", name, got)
		}
	}
	v.qdrant.textInfo = nil
	for name, c := range map[string]struct {
		path string
		body []byte
		want string
	}{
		"other field":       {put.Path, []byte(`{"field_name":"text_lexical_generation_kwd","field_schema":"keyword"}`), RefusalBody},
		"other schema keys": {put.Path, []byte(`{"field_name":"content_with_weight","field_schema":{"type":"text"}}`), RefusalBody},
		"without wait":      {strings.TrimSuffix(put.Path, "?wait=true"), put.bytes(), RefusalQueryString},
		"vision collection": {"/qdrant/collections/ragflow_" + TA + "_" + KBV + "_vision/index?wait=true", put.bytes(), RefusalRoute},
	} {
		if got := v.send(token, "PUT", c.path, c.body); got.status != 403 || got.refusal != c.want {
			t.Fatalf("%s: %+v", name, got)
		}
	}
	// A failing schema read is a backend failure, not a refusal.
	v.qdrant.failInfo = true
	if got := v.send(token, "PUT", put.Path, put.bytes()); got.status != http.StatusBadGateway || got.refusal != "" {
		t.Fatalf("backend failure: %+v", got)
	}
}

func TestScrollContinuation(t *testing.T) {
	first := recorded(t, "P1", "/points/scroll", 0)
	next := recorded(t, "P1", "/points/scroll", 1)
	forged := mutate(t, next, func(b map[string]any) { b["offset"] = "00000000-0000-0000-0000-000000000001" })
	otherFilter := mutate(t, next, func(b map[string]any) {
		setAny(b["filter"].(map[string]any), "doc_id", D2)
	})

	v := newEnv(t)
	v.qdrant.paginate = true
	token := v.register(TA, datasets(KB1), []string{D1, D2}, false)
	other := v.register(TA, datasets(KB1), []string{D1, D2}, false)
	check := func(token string, body []byte, want string) {
		t.Helper()
		got := v.send(token, "POST", first.Path, body)
		if got.refusal != want || (want == "" && got.status != 200) {
			t.Fatalf("got %+v, want refusal %q", got, want)
		}
	}
	check(token, next.bytes(), RefusalContinuation) // no preceding page
	check(token, first.bytes(), "")                 // the gateway returns the offset
	check(token, forged, RefusalContinuation)       // an offset the gateway never returned
	check(token, otherFilter, RefusalContinuation)  // the offset of another chain
	check(other, next.bytes(), RefusalContinuation) // another delegation's chain
	check(token, next.bytes(), "")                  // first request + offset
	check(token, next.bytes(), RefusalContinuation) // replayed
	check(token, first.bytes(), "")                 // the fork's retry restarts at page 1
	check(token, next.bytes(), "")
}

// The route and the worker admit any knn_top_k > 0, so every limit Qdrant
// parses is admitted and forwarded verbatim (review finding 1).
func TestLargeLimitsAreAdmitted(t *testing.T) {
	hybrid := recorded(t, "T1", "/points/query", 0)
	dense := recorded(t, "T13", "/points/query", 0)
	visionSparse := recorded(t, "V1", "_vision/points/query", 2)
	text := "/qdrant/collections/ragflow_" + TA + "/points/query"
	visionColl := "/qdrant/collections/ragflow_" + TA + "_" + KBV + "_vision/points/query"
	for _, limit := range []json.Number{"20000", "4294967296", "18446744073709551615"} {
		for name, c := range map[string]struct {
			path string
			body []byte
		}{
			"hybrid":        {text, mutate(t, hybrid, func(b map[string]any) { setLimits(b, limit) })},
			"dense":         {text, mutate(t, dense, func(b map[string]any) { b["limit"] = limit })},
			"vision sparse": {visionColl, mutate(t, visionSparse, func(b map[string]any) { b["limit"] = limit })},
		} {
			v := newEnv(t)
			token := v.register(TA, datasets(KB1, KBV), nil, true)
			got := v.send(token, "POST", c.path, c.body)
			forwarded := v.qdrant.forwarded()
			if got.status != http.StatusOK || got.refusal != "" || len(forwarded) != 1 || !bytes.Equal(forwarded[0].Body, c.body) {
				t.Fatalf("%s limit %s: %+v, forwarded %d", name, limit, got, len(forwarded))
			}
		}
	}
}

// pendingChains returns the delegation's scroll chains and their pending offsets.
func pendingChains(v *env, token string) map[string]int {
	v.reg.mu.Lock()
	e := v.reg.entries[token]
	v.reg.mu.Unlock()
	e.mu.Lock()
	defer e.mu.Unlock()
	out := make(map[string]int, len(e.chains))
	for chain, run := range e.chains {
		out[chain] = len(run.offsets)
	}
	return out
}

// A first page restarts its chain: only the offset of the latest run continues
// it (continuation.md rule 2, review finding 3).
func TestScrollRestartForgetsEarlierOffsets(t *testing.T) {
	first := recorded(t, "P1", "/points/scroll", 0)
	withOffset := func(offset string) []byte {
		return mutate(t, first, func(b map[string]any) { b["offset"] = offset })
	}
	const offsetA, offsetB = "00000000-0000-0000-0000-00000000000a", "00000000-0000-0000-0000-00000000000b"
	v := newEnv(t)
	v.qdrant.paginate = true
	token := v.register(TA, datasets(KB1), []string{D1}, false)
	send := func(body []byte, want string) {
		t.Helper()
		got := v.send(token, "POST", first.Path, body)
		if got.refusal != want || (want == "" && got.status != http.StatusOK) {
			t.Fatalf("got %+v, want refusal %q", got, want)
		}
	}
	v.qdrant.next = offsetA
	send(first.bytes(), "") // page 1 → A
	v.qdrant.next = offsetB
	send(first.bytes(), "") // the retry restarts at page 1 → B
	send(withOffset(offsetA), RefusalContinuation)
	send(withOffset(offsetB), "")
	if chains := pendingChains(v, token); len(chains) != 0 {
		t.Fatalf("%d chains without pending offsets are kept", len(chains))
	}
}

// An answer of an earlier run records nothing: a continuation still in flight
// when its chain restarts cannot leave its next offset admitted
// (review_q1c_fix finding 1).
func TestScrollStaleContinuationRecordsNothing(t *testing.T) {
	first := recorded(t, "P1", "/points/scroll", 0)
	withOffset := func(offset string) []byte {
		return mutate(t, first, func(b map[string]any) { b["offset"] = offset })
	}
	const offsetA, offsetRestart, offsetC = "00000000-0000-0000-0000-00000000000a",
		"00000000-0000-0000-0000-00000000000b", "00000000-0000-0000-0000-00000000000c"
	v := newEnv(t)
	v.qdrant.paginate = true
	token := v.register(TA, datasets(KB1), []string{D1}, false)
	send := func(body []byte, want string) {
		t.Helper()
		got := v.send(token, "POST", first.Path, body)
		if got.refusal != want || (want == "" && got.status != http.StatusOK) {
			t.Fatalf("got %+v, want refusal %q", got, want)
		}
	}
	v.qdrant.next = offsetA
	send(first.bytes(), "") // run 1: page 1 → A
	hold := make(chan struct{})
	v.qdrant.mu.Lock()
	v.qdrant.holdContinuation, v.qdrant.continuationNext, v.qdrant.next = hold, offsetC, offsetRestart
	v.qdrant.mu.Unlock()
	stale := make(chan answer, 1)
	go func() {
		req, _ := http.NewRequest("POST", v.server.URL+first.Path, bytes.NewReader(withOffset(offsetA)))
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set(TokenHeader, token)
		resp, err := http.DefaultClient.Do(req)
		if err != nil {
			stale <- answer{}
			return
		}
		resp.Body.Close()
		stale <- answer{status: resp.StatusCode}
	}()
	for i := 0; ; i++ {
		v.qdrant.mu.Lock()
		held := v.qdrant.held
		v.qdrant.mu.Unlock()
		if held == 1 {
			break
		}
		if i == 500 {
			t.Fatal("the continuation never reached Qdrant")
		}
		time.Sleep(10 * time.Millisecond)
	}
	send(first.bytes(), "") // run 2 restarts while run 1's continuation is in flight
	close(hold)
	if got := <-stale; got.status != http.StatusOK {
		t.Fatalf("held continuation: %+v", got)
	}
	send(withOffset(offsetC), RefusalContinuation) // run 1's next offset
	send(withOffset(offsetRestart), "")
}

// A delegation keeps at most maxChains chains waiting for a continuation, each
// under a fixed-size key whatever its first body (review finding 2).
func TestScrollChainsAreBounded(t *testing.T) {
	first := recorded(t, "P1", "/points/scroll", 0)
	page := func(docs ...any) []byte {
		return mutate(t, first, func(b map[string]any) { setAny(b["filter"].(map[string]any), "doc_id", docs...) })
	}
	v := newEnv(t)
	v.qdrant.paginate = true
	token := v.register(TA, datasets(KB1), nil, false)
	send := func(body []byte, want string) {
		t.Helper()
		got := v.send(token, "POST", first.Path, body)
		if got.refusal != want || (want == "" && got.status != http.StatusOK) {
			t.Fatalf("got %+v, want refusal %q", got, want)
		}
	}
	// One chain's first body lists 20000 documents (about 0.7 MB).
	many := make([]any, 20000)
	for i := range many {
		many[i] = fmt.Sprintf("%032x", i)
	}
	send(page(many...), "")
	for i := 1; i < maxChains; i++ {
		send(page(fmt.Sprintf("doc-%d", i)), "")
	}
	chains := pendingChains(v, token)
	if len(chains) != maxChains {
		t.Fatalf("chains %d, want %d", len(chains), maxChains)
	}
	for chain := range chains {
		if len(chain) != sha256.Size {
			t.Fatalf("chain key of %d bytes", len(chain))
		}
	}
	send(page("one-more"), RefusalContinuation)
	if refused := v.reg.Refused(token); !reflect.DeepEqual(refused, []string{RefusalContinuation}) {
		t.Fatalf("ledger %v", refused)
	}
	// Consuming a chain's last offset forgets it and frees its place.
	send(mutate(t, first, func(b map[string]any) {
		setAny(b["filter"].(map[string]any), "doc_id", "doc-1")
		b["offset"] = continuationOffset
	}), "")
	if chains := pendingChains(v, token); len(chains) != maxChains-1 {
		t.Fatalf("chains after the last page %d, want %d", len(chains), maxChains-1)
	}
	send(page("one-more"), "")
	// A restarted chain takes no further place.
	send(page("one-more"), "")
	if chains := pendingChains(v, token); len(chains) != maxChains {
		t.Fatalf("chains after a restart %d, want %d", len(chains), maxChains)
	}
}

// A slow Qdrant call ends at the delegation's deadline (review finding 5).
func TestForwardEndsAtTheDelegationDeadline(t *testing.T) {
	hybrid := recorded(t, "T1", "/points/query", 0)
	v := newEnv(t)
	v.qdrant.delay = 5 * time.Second
	token, err := v.reg.Register(Delegation{UserID: TA, TenantIDs: []string{TA}, Datasets: datasets(KB1),
		Deadline: v.now.Add(300 * time.Millisecond)})
	if err != nil {
		t.Fatal(err)
	}
	start := time.Now()
	got := v.send(token, "POST", "/qdrant/collections/ragflow_"+TA+"/points/query", hybrid.bytes())
	if elapsed := time.Since(start); got.status != http.StatusBadGateway || got.refusal != "" || elapsed > 3*time.Second {
		t.Fatalf("got %+v after %v, want a backend failure at the deadline", got, elapsed)
	}
}

// An object read ends at the delegation's deadline (review_q1c_fix item 2).
func TestObjectReadEndsAtTheDelegationDeadline(t *testing.T) {
	v := newEnv(t)
	v.slowObjects = true
	token, err := v.reg.Register(Delegation{UserID: TA, TenantIDs: []string{TA}, Datasets: datasets(KB1, KBV), Vision: true,
		Deadline: v.now.Add(300 * time.Millisecond)})
	if err != nil {
		t.Fatal(err)
	}
	start := time.Now()
	got := v.send(token, "GET", "/objects/get?bucket="+KBV+"&key=page-1-pk.png", nil)
	if elapsed := time.Since(start); got.status != http.StatusBadGateway || got.refusal != "" || elapsed > 3*time.Second {
		t.Fatalf("got %+v after %v, want a backend failure at the deadline", got, elapsed)
	}
}

func TestScrollAnswersAreScoped(t *testing.T) {
	hydration := recorded(t, "Vdoc", "/points/scroll", 0)
	v := newEnv(t)
	token := v.register(TA, datasets(KBV), []string{DV}, true)
	v.qdrant.scrollPoints = []any{map[string]any{"id": "a", "payload": map[string]any{"kb_id": KBV, "doc_id": DV}}}
	if got := v.send(token, "POST", hydration.Path, hydration.bytes()); got.status != 200 {
		t.Fatalf("in scope: %+v", got)
	}
	// S21 carries no doc_id: a source chunk of another document refuses the request.
	v.qdrant.scrollPoints = append(v.qdrant.scrollPoints, map[string]any{"id": "b", "payload": map[string]any{"kb_id": KBV, "doc_id": D2}})
	if got := v.send(token, "POST", hydration.Path, hydration.bytes()); got.status != 403 || got.refusal != RefusalScroll ||
		bytes.Contains(got.body, []byte(D2)) {
		t.Fatalf("foreign document: %+v", got)
	}
	// A refused page ends its run: it holds no place among the delegation's chains.
	if chains := pendingChains(v, token); len(chains) != 0 {
		t.Fatalf("%d chains after a refused page", len(chains))
	}
}

func TestRetrieveIsCheckedAfterTheRead(t *testing.T) {
	retrieve := recorded(t, "T8", "/points", 1)
	point := func(kb, doc string) any {
		return map[string]any{"id": "p", "payload": map[string]any{"id": "p1", "kb_id": kb, "doc_id": doc}, "vector": map[string]any{"dense": []any{0.1}}}
	}
	for name, c := range map[string]struct {
		docs   []string
		points []any
		want   string
	}{
		"in scope":                  {nil, []any{point(KB1, D1)}, ""},
		"empty":                     {nil, []any{}, ""},
		"foreign dataset":           {nil, []any{point(KBX, DXC)}, RefusalRetrieve},
		"same dataset, foreign doc": {[]string{D1}, []any{point(KB1, D2)}, RefusalRetrieve},
		"payload without kb_id":     {nil, []any{map[string]any{"id": "p", "payload": map[string]any{"doc_id": D1}}}, RefusalRetrieve},
		"no payload":                {nil, []any{map[string]any{"id": "p"}}, RefusalRetrieve},
	} {
		t.Run(name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KB1), c.docs, false)
			v.qdrant.retrievePoints = c.points
			got := v.send(token, "POST", retrieve.Path, retrieve.bytes())
			if got.refusal != c.want || (c.want == "" && got.status != 200) || (c.want != "" && bytes.Contains(got.body, []byte("payload"))) {
				t.Fatalf("got %+v %s, want %q", got, got.body, c.want)
			}
		})
	}
}

// S25 fetches neighbours by id without a filter: a point outside the
// delegation's datasets refuses the request; under a document restriction a
// point of another document is removed from the answer (the fork appends such
// neighbours across document_ids: F-Q-16, fixed in the lab, q1vg_plan.md).
func TestNeighbourFetchIsCheckedAfterTheRead(t *testing.T) {
	fetch := recordedSuffix(t, "VG", "_vision/points", 0)
	point := func(kb, doc string) any {
		return map[string]any{"id": "p", "payload": map[string]any{"id": "vn1", "kb_id": kb, "doc_id": doc, "page_num_int": []any{json.Number("4")}}}
	}
	// numbers is a kept point whose payload numbers must reach the worker as
	// Qdrant wrote them: the filtered answer is re-encoded.
	numbers := map[string]any{"id": "p", "payload": map[string]any{"id": "vn2", "kb_id": KBV, "doc_id": DV,
		"page_num_int": []any{json.Number("12345678901234567890")}, "weight": json.Number("0.1000000000000000055511151231257827")}}
	for name, c := range map[string]struct {
		docs   []string
		points []any
		want   string
		// exact are texts the answer carries byte for byte.
		exact []string
	}{
		"in scope":                           {nil, []any{point(KBV, DV)}, "", nil},
		"numbers survive the re-encoding":    {[]string{DV}, []any{numbers, point(KBV, D1)}, "", []string{"12345678901234567890", "0.1000000000000000055511151231257827"}},
		"another document, unrestricted":     {nil, []any{point(KBV, D1)}, "", nil},
		"empty":                              {nil, []any{}, "", nil},
		"foreign dataset":                    {nil, []any{point(KBX, DXC)}, RefusalNeighbour, nil},
		"same dataset, document excluded":    {[]string{DV}, []any{point(KBV, DV), point(KBV, D1)}, "", nil},
		"payload without doc_id, restricted": {[]string{DV}, []any{map[string]any{"id": "p", "payload": map[string]any{"kb_id": KBV}}}, RefusalNeighbour, nil},
		"payload without kb_id":              {nil, []any{map[string]any{"id": "p", "payload": map[string]any{"doc_id": DV}}}, RefusalNeighbour, nil},
		"no payload":                         {nil, []any{map[string]any{"id": "p"}}, RefusalNeighbour, nil},
	} {
		t.Run(name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KBV), c.docs, true)
			v.qdrant.retrievePoints = c.points
			got := v.send(token, "POST", fetch.Path, fetch.bytes())
			if got.refusal != c.want || (c.want == "" && got.status != 200) || (c.want != "" && bytes.Contains(got.body, []byte("payload"))) {
				t.Fatalf("got %+v %s, want %q", got, got.body, c.want)
			}
			if c.want == "" {
				forwarded := v.qdrant.forwarded()
				if len(forwarded) != 1 || !bytes.Equal(forwarded[0].Body, fetch.bytes()) {
					t.Fatalf("not forwarded verbatim: %+v", forwarded)
				}
				// Only points of the delegation's documents reach the worker.
				var answered struct {
					Result []struct {
						Payload map[string]any `json:"payload"`
					} `json:"result"`
				}
				if err := json.Unmarshal(got.body, &answered); err != nil {
					t.Fatal(err)
				}
				want := 0
				for _, p := range c.points {
					doc := p.(map[string]any)["payload"].(map[string]any)["doc_id"]
					if c.docs == nil || doc == c.docs[0] {
						want++
					}
				}
				if len(answered.Result) != want {
					t.Fatalf("answer holds %d points, want %d: %s", len(answered.Result), want, got.body)
				}
				for _, p := range answered.Result {
					if c.docs != nil && p.Payload["doc_id"] != c.docs[0] {
						t.Fatalf("a neighbour of another document reached the worker: %s", got.body)
					}
				}
				for _, text := range c.exact {
					if !bytes.Contains(got.body, []byte(text)) {
						t.Fatalf("answer lost %s: %s", text, got.body)
					}
				}
			} else if refused := v.reg.Refused(token); !reflect.DeepEqual(refused, []string{c.want}) {
				t.Fatalf("ledger %v", refused)
			}
		})
	}
}

// Fork invariant 208's _fetch_page_frames (vision_pipeline.py) reads canonical
// page points by id with the S25 body; their vision_frame reaches the worker
// unchanged: byte-equal to the backend answer without a document restriction
// (the fake encodes with sorted keys, so a canonical re-encoding would also
// match), and intact in the re-encoded answer under one.
func TestPageFrameReachesTheWorker(t *testing.T) {
	fetch := recordedSuffix(t, "VG", "_vision/points", 0)
	frame := map[string]any{"v": json.Number("1"), "image_id": KBV + "-pg4", "scale": json.Number("2.0"),
		"render": []any{json.Number("1224"), json.Number("1584")}, "rotate": json.Number("0"),
		"crop": []any{json.Number("10"), json.Number("12"), json.Number("1214"), json.Number("1570")},
		"pad":  []any{json.Number("0"), json.Number("0")}}
	page := func(doc string) any {
		return map[string]any{"id": "p-" + doc, "payload": map[string]any{"id": "pg4", "kb_id": KBV, "doc_id": doc,
			"img_id": KBV + "-pg4", "page_num_int": []any{json.Number("4")}, "vision_frame": frame}}
	}
	points := []any{page(DV), page(D1)}
	t.Run("unrestricted: unchanged", func(t *testing.T) {
		v := newEnv(t)
		token := v.register(TA, datasets(KBV), nil, true)
		v.qdrant.retrievePoints = points
		got := v.send(token, "POST", fetch.Path, fetch.bytes())
		if got.status != 200 || got.refusal != "" || !bytes.Equal(got.body, envelope(points)) {
			t.Fatalf("got %+v %s", got, got.body)
		}
	})
	t.Run("restricted: frame intact, other documents removed", func(t *testing.T) {
		v := newEnv(t)
		token := v.register(TA, datasets(KBV), []string{DV}, true)
		v.qdrant.retrievePoints = points
		got := v.send(token, "POST", fetch.Path, fetch.bytes())
		if got.status != 200 || got.refusal != "" {
			t.Fatalf("got %+v %s", got, got.body)
		}
		d := json.NewDecoder(bytes.NewReader(got.body))
		d.UseNumber()
		var answered struct {
			Result []struct {
				Payload map[string]any `json:"payload"`
			} `json:"result"`
		}
		if err := d.Decode(&answered); err != nil {
			t.Fatal(err)
		}
		if len(answered.Result) != 1 || answered.Result[0].Payload["doc_id"] != DV ||
			!reflect.DeepEqual(answered.Result[0].Payload["vision_frame"], frame) {
			t.Fatalf("answer %s", got.body)
		}
	})
}

// S24's relation rows carry no doc_id: their pages are checked by dataset only,
// under a document restriction too, and continue by the chain rule.
func TestRelationPagesAreScopedByDataset(t *testing.T) {
	first := recordedSuffix(t, "VG", "/points/scroll", 0)
	row := func(kb string) any {
		return map[string]any{"id": "r", "payload": map[string]any{"id": "rel1", "kb_id": kb, "knowledge_graph_kwd": "relation",
			"visual_graph_kwd": "vg1", "important_kwd": []any{"visually_similar"}, "from_entity_kwd": "fig:" + DV + ":1:vp1pk",
			"to_entity_kwd": "fig:" + DV + ":4:vn1", "weight_int": json.Number("4"), "available_int": json.Number("0")}}
	}
	v := newEnv(t)
	v.qdrant.paginate = true
	token := v.register(TA, datasets(KBV), []string{DV}, true)
	v.qdrant.scrollPoints = []any{row(KBV)}
	if got := v.send(token, "POST", first.Path, first.bytes()); got.status != 200 || got.refusal != "" {
		t.Fatalf("relation page under a document restriction: %+v %s", got, got.body)
	}
	next := mutate(t, first, func(b map[string]any) { b["offset"] = continuationOffset })
	if got := v.send(token, "POST", first.Path, next); got.status != 200 || got.refusal != "" {
		t.Fatalf("continuation: %+v %s", got, got.body)
	}
	v.qdrant.scrollPoints = []any{row(KBV), row(KBX)}
	if got := v.send(token, "POST", first.Path, first.bytes()); got.status != 403 || got.refusal != RefusalScroll || bytes.Contains(got.body, []byte(KBX)) {
		t.Fatalf("row of another dataset: %+v %s", got, got.body)
	}
}

// ---------------------------------------------------------------- doc-meta (S26-S28)

// metaPoint is a doc-meta point as the fork stores it: the payload id is the
// document, there is no doc_id.
func metaPoint(kb, doc string) any {
	return map[string]any{"id": "m-" + doc[:8], "payload": map[string]any{"id": doc, "kb_id": kb,
		"meta_fields": map[string]any{"author": "x"}}, "vector": map[string]any{"dense": []any{0.1}}}
}

// Every request the fork's DocMetadataService readers send on a tenant's
// doc-meta collection is admitted on a delegation of that tenant's datasets and
// forwarded verbatim: the existence probe (relayed, false included), S26 by
// id, S27 by datasets (the recorded body names the datasets of two delegated
// tenants on one tenant's collection) with its recorded continuation, and S28
// by dataset and ids with its continuation. The reads are dataset-scoped: the
// delegation names D1 and the answers carry D2.
func TestDocMetaRequestsAreAdmitted(t *testing.T) {
	for name, want := range map[string][]string{
		caseMetaGet:    {shapeDocMeta},
		caseMetaByKBs:  {shapeMetaByKBs, shapeMetaByKBs},
		caseMetaByIDs:  {shapeMetaByIDs, shapeMetaByIDs},
		caseMetaExists: nil,
	} {
		t.Run(name, func(t *testing.T) {
			v := newEnv(t)
			v.qdrant.paginate, v.qdrant.next = true, recordedOffset
			v.qdrant.scrollPoints = []any{metaPoint(KB1, D2), metaPoint(KB2, D3)}
			v.qdrant.retrievePoints = []any{metaPoint(KB1, D2)}
			token := v.register(TA, datasets(KB1, KB2), []string{D1}, false)
			requests := docMetaCases(t)[name]
			var shapes []string
			for i, r := range requests {
				before := len(v.qdrant.forwarded())
				got := v.send(token, r.Method, r.Path, r.bytes())
				if got.status != http.StatusOK || got.refusal != "" {
					t.Fatalf("request %d %s %s: status %d refusal %q body %s", i, r.Method, r.Path, got.status, got.refusal, got.body)
				}
				after := v.qdrant.forwarded()
				last := after[len(after)-1]
				if len(after) != before+1 || last.Method != r.Method || "/qdrant"+last.Path != r.Path || !bytes.Equal(last.Body, r.bytes()) {
					t.Fatalf("request %d not forwarded verbatim: %+v", i, last)
				}
				if !bytes.Contains(got.body, []byte(`"result"`)) {
					t.Fatalf("request %d answer not relayed: %s", i, got.body)
				}
				if shape := shapeOf(t, v.reg.entries[token], r); shape != "" {
					shapes = append(shapes, shape)
				}
			}
			if !reflect.DeepEqual(shapes, want) {
				t.Fatalf("shapes %v, want %v", shapes, want)
			}
			if name == caseMetaExists {
				v.qdrant.notExists = true
				if got := v.send(token, "GET", requests[0].Path, nil); got.status != http.StatusOK || !bytes.Contains(got.body, []byte(`"exists":false`)) {
					t.Fatalf("a missing collection is relayed: %+v %s", got, got.body)
				}
			}
			if refused := v.reg.Refused(token); refused != nil {
				t.Fatalf("refusals %v", refused)
			}
		})
	}
}

// The doc-meta scrolls continue by the chain rule: the recorded continuation
// after its first page, an unseen offset refused, a first page restarting the
// chain after it completed.
func TestDocMetaScrollsContinueByTheChainRule(t *testing.T) {
	for _, name := range []string{caseMetaByKBs, caseMetaByIDs} {
		t.Run(name, func(t *testing.T) {
			first := docMeta(t, name, "/points/scroll", 0)
			next := docMeta(t, name, "/points/scroll", 1)
			forged := mutate(t, next, func(b map[string]any) { b["offset"] = "00000000-0000-0000-0000-000000000001" })
			v := newEnv(t)
			v.qdrant.paginate, v.qdrant.next = true, recordedOffset
			token := v.register(TA, datasets(KB1, KB2), nil, false)
			check := func(body []byte, want string) {
				t.Helper()
				got := v.send(token, "POST", first.Path, body)
				if got.refusal != want || (want == "" && got.status != http.StatusOK) {
					t.Fatalf("got %+v, want refusal %q", got, want)
				}
			}
			check(next.bytes(), RefusalContinuation) // no preceding page
			check(first.bytes(), "")
			check(forged, RefusalContinuation) // an offset the gateway never returned
			check(next.bytes(), "")            // the recorded continuation
			check(next.bytes(), RefusalContinuation)
			check(first.bytes(), "") // the next outer page restarts the chain
			check(next.bytes(), "")
			if chains := pendingChains(v, token); len(chains) != 0 {
				t.Fatalf("%d chains kept after the last page", len(chains))
			}
		})
	}
}

// S26's answer is checked by dataset only: a document outside the delegation's
// documents is admitted, a point of another dataset refuses the request, an
// empty answer and a non-200 answer are relayed.
func TestDocMetaByIDIsCheckedByDataset(t *testing.T) {
	get := docMeta(t, caseMetaGet, "/points", 0)
	for name, c := range map[string]struct {
		docs   []string
		points []any
		status int
		want   string
	}{
		"in scope":                            {nil, []any{metaPoint(KB1, D1)}, 200, ""},
		"another document, restricted":        {[]string{D1}, []any{metaPoint(KB1, D2)}, 200, ""},
		"empty":                               {nil, []any{}, 200, ""},
		"missing collection":                  {nil, nil, 404, ""},
		"foreign dataset":                     {nil, []any{metaPoint(KBX, DXC)}, 200, RefusalRetrieve},
		"foreign dataset among delegated":     {nil, []any{metaPoint(KB1, D1), metaPoint(KBX, DXC)}, 200, RefusalRetrieve},
		"payload without kb_id":               {nil, []any{map[string]any{"id": "m", "payload": map[string]any{"id": D1}}}, 200, RefusalRetrieve},
		"no payload":                          {nil, []any{map[string]any{"id": "m"}}, 200, RefusalRetrieve},
		"foreign dataset, restricted request": {[]string{D1}, []any{metaPoint(KBX, D1)}, 200, RefusalRetrieve},
	} {
		t.Run(name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KB1), c.docs, false)
			v.qdrant.retrievePoints = c.points
			if c.status != 200 {
				v.qdrant.retrieveStatus = c.status
			}
			got := v.send(token, "POST", get.Path, get.bytes())
			if got.refusal != c.want || (c.want == "" && got.status != c.status) || (c.want != "" && bytes.Contains(got.body, []byte("payload"))) {
				t.Fatalf("got %+v %s, want %d %q", got, got.body, c.status, c.want)
			}
			if forwarded := v.qdrant.forwarded(); len(forwarded) != 1 || !bytes.Equal(forwarded[0].Body, get.bytes()) {
				t.Fatalf("not forwarded verbatim: %+v", forwarded)
			}
		})
	}
}

// S27 and S28 pages are checked by dataset only, under a document restriction
// too: other documents of delegated datasets are admitted (S28's requested ids
// lie outside the restriction as well), a point of another dataset refuses the
// page and ends its chain.
func TestDocMetaPagesAreScopedByDataset(t *testing.T) {
	for _, name := range []string{caseMetaByKBs, caseMetaByIDs} {
		t.Run(name, func(t *testing.T) {
			first := docMeta(t, name, "/points/scroll", 0)
			v := newEnv(t)
			v.qdrant.paginate = true
			token := v.register(TA, datasets(KB1, KB2), []string{D1}, false)
			v.qdrant.scrollPoints = []any{metaPoint(KB1, D2), metaPoint(KB2, D3)}
			if got := v.send(token, "POST", first.Path, first.bytes()); got.status != 200 || got.refusal != "" {
				t.Fatalf("other documents of delegated datasets: %+v %s", got, got.body)
			}
			v.qdrant.scrollPoints = append(v.qdrant.scrollPoints, metaPoint(KBX, DXC))
			got := v.send(token, "POST", first.Path, first.bytes())
			if got.status != 403 || got.refusal != RefusalScroll || bytes.Contains(got.body, []byte(KBX)) {
				t.Fatalf("point of another dataset: %+v %s", got, got.body)
			}
			if chains := pendingChains(v, token); len(chains) != 0 {
				t.Fatalf("%d chains after a refused page", len(chains))
			}
			if refused := v.reg.Refused(token); !reflect.DeepEqual(refused, []string{RefusalScroll}) {
				t.Fatalf("ledger %v", refused)
			}
		})
	}
}

func TestDocumentsExistAnswersPlainExistence(t *testing.T) {
	v := newEnv(t)
	token := v.register(TA, datasets(KB1), []string{D1}, false)
	// DXC belongs to tenant C, outside the delegation: it still exists (review F23).
	got := v.send(token, "POST", "/documents/exists", []byte(`{"ids":["`+D1+`","missing","`+DXC+`","`+D1+`"]}`))
	if got.status != 200 || string(got.body) != `{"exists":["`+D1+`","`+DXC+`"]}` {
		t.Fatalf("got %+v %s", got, got.body)
	}
	for name, body := range map[string]string{"not a list": `{"ids":"x"}`, "extra key": `{"ids":[],"kb":1}`, "number id": `{"ids":[1]}`} {
		if got := v.send(token, "POST", "/documents/exists", []byte(body)); got.refusal != RefusalBody {
			t.Fatalf("%s: %+v", name, got)
		}
	}
}

func TestObjectsComeFromTheDelegatedInventory(t *testing.T) {
	v := newEnv(t)
	token := v.register(TA, datasets(KB1, KBV), nil, true)
	restricted := v.register(TA, datasets(KB1, KBV), []string{D1}, true)
	get := func(token, query string) answer { return v.send(token, "GET", "/objects/get?"+query, nil) }
	if got := get(token, "bucket="+KBV+"&key=page-1-pk.png"); got.status != 200 || string(got.body) != "png:page-1-pk.png" {
		t.Fatalf("inventoried object: %+v", got)
	}
	for name, c := range map[string]struct {
		token, query, want string
	}{
		"bucket outside the delegation":      {token, "bucket=" + KBX + "&key=x.png", RefusalObject},
		"object of a non-delegated doc":      {restricted, "bucket=" + KBV + "&key=page-1-pk.png", RefusalObject},
		"extra parameter":                    {token, "bucket=" + KBV + "&key=page-1-pk.png&x=1", RefusalQueryString},
		"repeated key":                       {token, "bucket=" + KBV + "&key=a&key=b", RefusalQueryString},
		"missing key":                        {token, "bucket=" + KBV, RefusalQueryString},
		"object route of another delegation": {v.register(TB, datasets(KB2), nil, false), "bucket=" + KBV + "&key=page-1-pk.png", RefusalObject},
	} {
		if got := get(c.token, c.query); got.status != 403 || got.refusal != c.want {
			t.Fatalf("%s: %+v", name, got)
		}
	}
}

// P29-P33 (s3c_design.md §2.4): a key the requested dataset's inventory does
// not list answers 404 without a marker or a ledger entry and reads no storage
// (outside the inventory, or inventoried under another delegated dataset's
// bucket); an inventoried object of another document under a restriction stays
// object_scope, a foreign bucket is refused before the inventory is queried,
// and a storage error on an inventoried key stays a 502. object counts the
// reads that reach storage, object_missing the misses.
func TestObjectMissesAnswerNotFound(t *testing.T) {
	v := newEnv(t)
	if err := v.db.Create(&entity.ForkObjectInventory{DocID: DV, Bucket: KBV, Key: "page-3-pk.png", KbID: KBV, TaskID: "t1"}).Error; err != nil {
		t.Fatal(err)
	}
	for name, c := range map[string]struct {
		docs        []string
		query       string
		status      int
		refusal     string
		admitted    map[string]int
		reads       int64
		noInventory bool
	}{
		"P29 key outside the inventory":       {nil, "bucket=" + KBV + "&key=other.png", 404, "", map[string]int{"object_missing": 1}, 0, false},
		"P30 key of another dataset's bucket": {nil, "bucket=" + KB1 + "&key=page-1-pk.png", 404, "", map[string]int{"object_missing": 1}, 0, false},
		"P31 object of another document":      {[]string{D1}, "bucket=" + KBV + "&key=page-1-pk.png", 403, RefusalObject, map[string]int{}, 0, false},
		"P32 bucket outside the delegation":   {nil, "bucket=" + KBX + "&key=x.png", 403, RefusalObject, map[string]int{}, 0, true},
		"P33 storage error":                   {nil, "bucket=" + KBV + "&key=page-3-pk.png", 502, "", map[string]int{"object": 1}, 1, false},
	} {
		t.Run(name, func(t *testing.T) {
			token := v.register(TA, datasets(KB1, KBV), c.docs, true)
			reads, queries := v.objectReads.Load(), v.inventoryQueries.Load()
			got := v.send(token, "GET", "/objects/get?"+c.query, nil)
			if got.status != c.status || got.refusal != c.refusal {
				t.Fatalf("got %d %q %s, want %d %q", got.status, got.refusal, got.body, c.status, c.refusal)
			}
			if r := v.objectReads.Load() - reads; r != c.reads {
				t.Fatalf("%d storage reads, want %d", r, c.reads)
			}
			if q := v.inventoryQueries.Load() - queries; (q == 0) != c.noInventory {
				t.Fatalf("%d inventory queries", q)
			}
			if admitted := v.reg.Admitted(token); !reflect.DeepEqual(admitted, c.admitted) {
				t.Fatalf("admitted %v, want %v", admitted, c.admitted)
			}
			var ledger []string
			if c.refusal != "" {
				ledger = []string{c.refusal}
			}
			if refused := v.reg.Refused(token); !reflect.DeepEqual(refused, ledger) {
				t.Fatalf("ledger %v, want %v", refused, ledger)
			}
		})
	}
}

// Token A cannot read B's datasets, collections, objects or continuations.
func TestTwoUserIsolation(t *testing.T) {
	v := newEnv(t)
	tokenA := v.register(TA, datasets(KB1), nil, false)
	tokenB := v.register(TC, datasets(KBX), nil, false)
	hybrid := recorded(t, "T1", "/points/query", 0)
	toKBX := mutate(t, hybrid, func(b map[string]any) { bothFilters(b, func(f map[string]any) { setAny(f, "kb_id", KBX) }) })
	if got := v.send(tokenB, "POST", "/qdrant/collections/ragflow_"+TC+"/points/query", toKBX); got.status != 200 {
		t.Fatalf("B on its own dataset: %+v", got)
	}
	if got := v.send(tokenA, "POST", "/qdrant/collections/ragflow_"+TC+"/points/query", toKBX); got.refusal != RefusalCollection {
		t.Fatalf("A on B's collection: %+v", got)
	}
	if got := v.send(tokenA, "POST", "/qdrant/collections/ragflow_"+TA+"/points/query", toKBX); got.refusal != RefusalKBScope {
		t.Fatalf("A filtering on B's dataset: %+v", got)
	}
	if got := v.send(tokenA, "GET", "/objects/get?bucket="+KBX+"&key=x.png", nil); got.refusal != RefusalObject {
		t.Fatalf("A reading B's object: %+v", got)
	}
	if !reflect.DeepEqual(v.reg.Refused(tokenA), []string{RefusalCollection, RefusalKBScope, RefusalObject}) || v.reg.Refused(tokenB) != nil {
		t.Fatalf("ledgers A %v B %v", v.reg.Refused(tokenA), v.reg.Refused(tokenB))
	}
}

// Every collection name the fork probes for the delegated tenants and datasets
// is admitted, and nothing else: the tenants' text and doc-meta collections,
// and with vision every vision name (search.py _vision_collection_names).
func TestVisionCollectionsAreDerived(t *testing.T) {
	v := newEnv(t)
	token := v.register(TA, datasets(KB1, KB2, KBV), nil, true)
	e := v.reg.entries[token]
	want := map[string]collectionKind{"ragflow_" + TA: textCollection, "ragflow_" + TB: textCollection,
		"ragflow_doc_meta_" + TA: docMetaCollection, "ragflow_doc_meta_" + TB: docMetaCollection,
		"ragflow_" + TA + "_vision": visionCollection, "ragflow_" + TB + "_vision": visionCollection}
	for _, tenant := range []string{TA, TB} {
		for _, kb := range []string{KB1, KB2, KBV} {
			want["ragflow_"+tenant+"_"+kb+"_vision"] = visionCollection
		}
	}
	if !reflect.DeepEqual(e.collections, want) {
		t.Fatalf("collections %v", e.collections)
	}
	text := v.register(TA, datasets(KB1), nil, false)
	wantText := map[string]collectionKind{"ragflow_" + TA: textCollection, "ragflow_doc_meta_" + TA: docMetaCollection}
	if got := v.reg.entries[text].collections; !reflect.DeepEqual(got, wantText) {
		t.Fatalf("a request without vision admits its text and doc-meta collections only: %v", got)
	}
}

func TestRegisterValidates(t *testing.T) {
	v := newEnv(t)
	deadline := v.now.Add(time.Minute)
	ok := Delegation{UserID: TA, TenantIDs: []string{TA, TB}, Datasets: datasets(KB1, KB2), Deadline: deadline}
	if _, err := v.reg.Register(ok); err != nil {
		t.Fatal(err)
	}
	for name, change := range map[string]func(d *Delegation){
		"no user":             func(d *Delegation) { d.UserID = "" },
		"past deadline":       func(d *Delegation) { d.Deadline = v.now },
		"duplicate tenant":    func(d *Delegation) { d.TenantIDs = []string{TA, TB, TA} },
		"extra tenant":        func(d *Delegation) { d.TenantIDs = []string{TA, TB, TC} },
		"missing tenant":      func(d *Delegation) { d.TenantIDs = []string{TA} },
		"duplicate dataset":   func(d *Delegation) { d.Datasets = datasets(KB1, KB1, KB2) },
		"empty documents":     func(d *Delegation) { d.Documents = []string{} },
		"underscore in id":    func(d *Delegation) { d.Datasets = []Dataset{{ID: "a_b", TenantID: TA}, {ID: KB2, TenantID: TB}} },
		"no datasets":         func(d *Delegation) { d.Datasets = nil },
		"slash in a document": func(d *Delegation) { d.Documents = []string{"../x"} },
		// Tenant doc's vision collection of dataset meta is tenant vision's
		// doc-meta collection.
		"colliding derived names": func(d *Delegation) {
			d.TenantIDs = []string{"doc", "vision"}
			d.Datasets = []Dataset{{ID: "meta", TenantID: "doc"}, {ID: KB2, TenantID: "vision"}}
			d.Vision = true
		},
	} {
		d := ok
		change(&d)
		if _, err := v.reg.Register(d); err == nil {
			t.Fatalf("%s: registered", name)
		}
	}
	// Tenants in any order: the route sends the fork's order (F-Q-10).
	unsorted := ok
	unsorted.TenantIDs = []string{TB, TA}
	if _, err := v.reg.Register(unsorted); err != nil {
		t.Fatalf("unsorted tenants: %v", err)
	}
	// The same named ids without vision derive distinct names.
	named := Delegation{UserID: TA, TenantIDs: []string{"doc", "vision"},
		Datasets: []Dataset{{ID: "meta", TenantID: "doc"}, {ID: KB2, TenantID: "vision"}}, Deadline: deadline}
	if _, err := v.reg.Register(named); err != nil {
		t.Fatalf("named ids without vision: %v", err)
	}
}

func TestRecheckReevaluatesAccess(t *testing.T) {
	ctx := context.Background()
	v := newEnv(t)
	token := v.register(TA, datasets(KB1, KB2), []string{D1, D3}, false)
	if err := v.reg.Recheck(ctx, token); err != nil {
		t.Fatalf("live delegation: %v", err)
	}
	// The membership that granted the team dataset is revoked mid-request.
	if err := v.db.Model(&entity.UserTenant{}).Where("id = ?", "ut-a-b").Update("role", "invite").Error; err != nil {
		t.Fatal(err)
	}
	if err := v.reg.Recheck(ctx, token); err != ErrAccessRevoked {
		t.Fatalf("revoked membership: %v", err)
	}
	if err := v.db.Model(&entity.UserTenant{}).Where("id = ?", "ut-a-b").Update("role", "normal").Error; err != nil {
		t.Fatal(err)
	}
	if err := v.db.Model(&entity.Knowledgebase{}).Where("id = ?", KB1).Update("status", string(entity.StatusInvalid)).Error; err != nil {
		t.Fatal(err)
	}
	if err := v.reg.Recheck(ctx, token); err != ErrAccessRevoked {
		t.Fatalf("deleted dataset: %v", err)
	}
	if err := v.db.Model(&entity.Knowledgebase{}).Where("id = ?", KB1).Update("status", string(entity.StatusValid)).Error; err != nil {
		t.Fatal(err)
	}
	if err := v.db.Where("id = ?", D3).Delete(&entity.Document{}).Error; err != nil {
		t.Fatal(err)
	}
	if err := v.reg.Recheck(ctx, token); err != ErrDocumentGone {
		t.Fatalf("deleted document: %v", err)
	}
	unrestricted := v.register(TA, datasets(KB1, KB2), nil, false)
	if err := v.reg.Recheck(ctx, unrestricted); err != nil {
		t.Fatalf("unrestricted: %v", err)
	}
	v.now = v.now.Add(10 * time.Minute)
	if err := v.reg.Recheck(ctx, unrestricted); err != ErrDelegationExpired {
		t.Fatalf("expired: %v", err)
	}
	if err := v.reg.Recheck(ctx, "unknown"); err != ErrUnknownDelegation {
		t.Fatalf("unknown: %v", err)
	}
}

// A database error during the recheck is an error, not a denial (L29, review
// finding 4).
func TestRecheckReturnsDatabaseErrors(t *testing.T) {
	v := newEnv(t)
	token := v.register(TA, datasets(KB1), nil, false)
	sqlDB, err := v.db.DB()
	if err != nil {
		t.Fatal(err)
	}
	if err := sqlDB.Close(); err != nil {
		t.Fatal(err)
	}
	err = v.reg.Recheck(context.Background(), token)
	if err == nil || errors.Is(err, ErrAccessRevoked) || !strings.Contains(err.Error(), "access recheck") {
		t.Fatalf("closed database: %v", err)
	}
}

// S24 serves only a delegation whose datasets have the visual graph on
// (Delegation.VisualGraph, set by the route from visual_graph_enabled): a
// vision delegation without it is refused the relation scroll before Qdrant is
// reached, and the flag needs the vision branch. The by-id vision read (S25)
// needs only the vision branch: the answer path's group hydration sends it
// whatever the visual graph (A6, s3c_design.md §2.5; P25, P26).
func TestVisualGraphNeedsTheDelegationFlag(t *testing.T) {
	var scroll recordedRequest
	for _, r := range recordedCases(t)["VG"] {
		if strings.HasSuffix(r.Path, "/points/scroll") && bytes.Contains(r.bytes(), []byte("visual_graph_kwd")) {
			scroll = r
			break
		}
	}
	if scroll.Path == "" {
		t.Fatal("no recorded relation scroll")
	}
	fetch := recordedSuffix(t, "VG", "_vision/points", 0)
	v := newEnv(t)
	v.noVisualGraph = true
	token := v.register(TA, datasets(KBV), nil, true)
	if got := v.send(token, "POST", scroll.Path, scroll.bytes()); got.status != 403 || got.refusal != RefusalFilter {
		t.Errorf("relation scroll without the visual graph: %+v", got)
	}
	if forwarded := v.qdrant.forwarded(); len(forwarded) != 0 {
		t.Errorf("the refused relation scroll reached Qdrant: %+v", forwarded)
	}
	v.qdrant.retrievePoints = []any{map[string]any{"id": "n", "payload": map[string]any{"kb_id": KBV, "doc_id": DV}}}
	if got := v.send(token, "POST", fetch.Path, fetch.bytes()); got.status != 200 || got.refusal != "" {
		t.Errorf("P25 by-id vision read without the visual graph: %+v %s", got, got.body)
	}
	if forwarded := v.qdrant.forwarded(); len(forwarded) != 1 || !bytes.Equal(forwarded[0].Body, fetch.bytes()) {
		t.Errorf("by-id vision read not forwarded verbatim once: %+v", forwarded)
	}
	if admitted := v.reg.Admitted(token); admitted["vision_neighbours"] != 1 {
		t.Errorf("admitted %v", admitted)
	}
	v.qdrant.retrievePoints = []any{map[string]any{"id": "n", "payload": map[string]any{"kb_id": KBX, "doc_id": DXC}}}
	if got := v.send(token, "POST", fetch.Path, fetch.bytes()); got.status != 403 || got.refusal != RefusalNeighbour || bytes.Contains(got.body, []byte(KBX)) {
		t.Errorf("P26 foreign point without the visual graph: %+v %s", got, got.body)
	}
	if _, err := v.reg.Register(Delegation{UserID: TA, TenantIDs: []string{TA}, Datasets: datasets(KBV), VisualGraph: true,
		Deadline: v.now.Add(time.Minute)}); err == nil {
		t.Error("a visual-graph delegation without the vision branch was registered")
	}
}

// P28: the patch-grounding vector read (A4, qdrant_conn.py
// retrieve_vision_vectors: payload and the vision_late vectors by id, inv-206)
// is admitted on a vision collection with or without the visual graph,
// forwarded verbatim and counted apart from the neighbour fetch; its answer is
// checked as the neighbour fetch's (a point of another dataset refuses it, one
// of another document under a restriction is dropped). Any other vector
// selection, and the same body on a text collection, stay refused before
// Qdrant is reached.
func TestVisionLateVectorRead(t *testing.T) {
	fetch := recordedSuffix(t, "VG", "_vision/points", 0)
	body := mutate(t, fetch, func(b map[string]any) { b["with_vector"] = []any{visionLateVector} })
	late := []any{1.5, 2.5}
	for _, visualGraph := range []bool{true, false} {
		v := newEnv(t)
		v.noVisualGraph = !visualGraph
		token := v.register(TA, datasets(KBV), nil, true)
		v.qdrant.retrievePoints = []any{map[string]any{"id": "n", "payload": map[string]any{"kb_id": KBV, "doc_id": DV},
			"vector": map[string]any{visionLateVector: []any{late}}}}
		if got := v.send(token, "POST", fetch.Path, body); got.status != 200 || got.refusal != "" ||
			!bytes.Contains(got.body, []byte(`"vision_late":[[1.5,2.5]]`)) {
			t.Errorf("visual graph %v: %+v %s", visualGraph, got, got.body)
		}
		if forwarded := v.qdrant.forwarded(); len(forwarded) != 1 || !bytes.Equal(forwarded[0].Body, body) {
			t.Errorf("visual graph %v: not forwarded verbatim once: %+v", visualGraph, forwarded)
		}
		if admitted := v.reg.Admitted(token); admitted["vision_late_vectors"] != 1 || admitted["vision_neighbours"] != 0 {
			t.Errorf("visual graph %v: admitted %v", visualGraph, admitted)
		}
		v.qdrant.retrievePoints = []any{map[string]any{"id": "n", "payload": map[string]any{"kb_id": KBX, "doc_id": DXC}}}
		if got := v.send(token, "POST", fetch.Path, body); got.status != 403 || got.refusal != RefusalNeighbour {
			t.Errorf("visual graph %v: a point of another dataset: %+v", visualGraph, got)
		}
		for name, vectors := range map[string]any{"true": true, "the dense vector": []any{"vision_dense"},
			"late and dense": []any{visionLateVector, "vision_dense"}, "late as a string": visionLateVector} {
			refusedBody := mutate(t, fetch, func(b map[string]any) { b["with_vector"] = vectors })
			if got := v.send(token, "POST", fetch.Path, refusedBody); got.status != 403 || got.refusal != RefusalWithVector {
				t.Errorf("visual graph %v, %s: %+v", visualGraph, name, got)
			}
		}
		if forwarded := v.qdrant.forwarded(); len(forwarded) != 2 {
			t.Errorf("visual graph %v: a refused read reached Qdrant: %d forwarded", visualGraph, len(forwarded))
		}
	}

	// Under a document restriction a point of another document is dropped from the answer.
	v := newEnv(t)
	token := v.register(TA, datasets(KBV), []string{DV}, true)
	v.qdrant.retrievePoints = []any{
		map[string]any{"id": "a", "payload": map[string]any{"kb_id": KBV, "doc_id": DV}, "vector": map[string]any{visionLateVector: []any{late}}},
		map[string]any{"id": "b", "payload": map[string]any{"kb_id": KBV, "doc_id": D1}, "vector": map[string]any{visionLateVector: []any{late}}}}
	if got := v.send(token, "POST", fetch.Path, body); got.status != 200 || !bytes.Contains(got.body, []byte(`"a"`)) ||
		bytes.Contains(got.body, []byte(`"b"`)) {
		t.Errorf("document restriction: %+v %s", got, got.body)
	}

	// The same read on a text collection is no recorded shape.
	text := recorded(t, "T8", "/points", 1)
	textBody := mutate(t, text, func(b map[string]any) { b["with_vector"] = []any{visionLateVector} })
	v = newEnv(t)
	token = v.register(TA, datasets(KB1), nil, false)
	if got := v.send(token, "POST", text.Path, textBody); got.status != 403 || got.refusal != RefusalWithVector {
		t.Errorf("text collection: %+v", got)
	}
}

// C-P14 (W2d C5): the admitted-shape counters are per delegation: token A's
// S27 pair counts one doc-meta existence probe and one scroll (its chain
// pending while a page offset is out), token B's two S26 reads count two
// retrieves and no scroll, an untouched token C answers an empty map, and a
// refused request is not counted.
func TestAdmittedCounters(t *testing.T) {
	v := newEnv(t)
	v.qdrant.paginate = true
	metaGet := docMeta(t, caseMetaGet, "/points", 0)
	metaByKBs := docMeta(t, caseMetaByKBs, "/points/scroll", 0)
	meta := "/qdrant/collections/ragflow_doc_meta_" + TA
	a := v.register(TA, datasets(KB1, KB2), nil, false)
	b := v.register(TA, datasets(KB1, KB2), nil, false)
	c := v.register(TA, datasets(KB1, KB2), nil, false)
	if got := v.send(a, "GET", meta+"/exists", nil); got.status != 200 {
		t.Fatalf("exists: %+v %s", got, got.body)
	}
	v.qdrant.scrollPoints = []any{metaPoint(KB1, D2), metaPoint(KB2, D3)}
	if got := v.send(a, "POST", metaByKBs.Path, metaByKBs.bytes()); got.status != 200 || got.refusal != "" {
		t.Fatalf("scroll: %+v %s", got, got.body)
	}
	if got := v.send(a, "POST", "/qdrant/collections/ragflow_doc_meta_"+TC+"/points", metaGet.bytes()); got.refusal != RefusalCollection {
		t.Fatalf("other tenant: %+v", got)
	}
	v.qdrant.retrievePoints = []any{metaPoint(KB1, D1)}
	for i := 0; i < 2; i++ {
		if got := v.send(b, "POST", metaGet.Path, metaGet.bytes()); got.status != 200 || got.refusal != "" {
			t.Fatalf("retrieve %d: %+v %s", i, got, got.body)
		}
	}
	gotA := v.reg.Admitted(a)
	pending := len(pendingChains(v, a))
	wantA := map[string]int{"doc_meta_exists": 1, "doc_meta_scroll": 1}
	if pending > 0 {
		wantA["chains_pending"] = pending
	}
	if !reflect.DeepEqual(gotA, wantA) {
		t.Errorf("A %v, want %v", gotA, wantA)
	}
	if gotB := v.reg.Admitted(b); !reflect.DeepEqual(gotB, map[string]int{"doc_meta_retrieve": 2}) {
		t.Errorf("B %v", gotB)
	}
	if gotC := v.reg.Admitted(c); len(gotC) != 0 {
		t.Errorf("C %v, want empty", gotC)
	}
	if got := v.reg.Admitted("unknown"); len(got) != 0 {
		t.Errorf("unknown token %v", got)
	}
}

// inv-199a: Extend moves the deadline every reader sees (the gateway's lookup,
// Recheck); a far deadline (a turn whose silence bound is 0) survives another
// turn's Register purge; Extend after Release is a no-op.
func TestRegistryExtend(t *testing.T) {
	v := newEnv(t)
	token := v.register(TA, datasets(KB1), nil, false)
	exists := "/qdrant/collections/ragflow_" + TA + "/exists"
	v.reg.Extend(token, v.now.Add(100*365*24*time.Hour))
	v.now = v.now.Add(ledgerRetention + time.Hour) // past the registered deadline by more than the retention
	v.register(TA, datasets(KB1), nil, false)
	if got := v.send(token, "GET", exists, nil); got.status != 200 {
		t.Fatalf("extended token after another Register: %+v", got)
	}
	v.reg.Extend(token, v.now.Add(time.Minute))
	v.now = v.now.Add(time.Minute)
	if got := v.send(token, "GET", exists, nil); got.refusal != RefusalTokenExpired {
		t.Fatalf("token past its moved deadline: %+v", got)
	}
	if err := v.reg.Recheck(t.Context(), token); !errors.Is(err, ErrDelegationExpired) {
		t.Fatalf("Recheck past the moved deadline: %v", err)
	}
	v.reg.Release(token)
	v.reg.Extend(token, v.now.Add(time.Hour))
	if got := v.send(token, "GET", exists, nil); got.refusal != RefusalTokenUnknown {
		t.Fatalf("Extend after Release: %+v", got)
	}
}

// inv-199a (-race): Extend runs against concurrent deadline reads.
func TestRegistryExtendConcurrentReads(t *testing.T) {
	v := newEnv(t)
	token := v.register(TA, datasets(KB1), nil, false)
	var wg sync.WaitGroup
	for i := 0; i < 4; i++ {
		wg.Add(2)
		go func() {
			defer wg.Done()
			for j := 0; j < 500; j++ {
				v.reg.Extend(token, v.now.Add(time.Duration(j+1)*time.Minute))
			}
		}()
		go func() {
			defer wg.Done()
			for j := 0; j < 500; j++ {
				if e, refusal := v.reg.lookup(token); refusal == "" {
					_ = v.reg.remaining(e)
				}
				_, _ = v.reg.Register(Delegation{UserID: TA, TenantIDs: []string{TA}, Datasets: datasets(KB1),
					Deadline: v.now.Add(time.Minute)})
			}
		}()
	}
	wg.Wait()
}

// setStructureExclusion replaces the filter's knowledge_graph_kwd must_not
// clause (search.py _exclude_structure_graph_rows) by one over kinds, or drops
// it when kinds is nil.
func setStructureExclusion(filter map[string]any, kinds []any) {
	var out []any
	list, _ := filter["must_not"].([]any)
	for _, clause := range list {
		if c, ok := clause.(map[string]any); ok && c["key"] == "knowledge_graph_kwd" {
			continue
		}
		out = append(out, clause)
	}
	if kinds != nil {
		out = append(out, map[string]any{"key": "knowledge_graph_kwd", "match": map[string]any{"any": kinds}})
	}
	filter["must_not"] = out
}

// TestStructureRowExclusion pins inv-229 (RC-12 (c), r36): the ranked text
// leaves (hybrid, S14 dense-only, S16 document scroll) carry the must_not
// knowledge_graph_kwd any [entity, relation] clause and are refused without
// it or with other kinds; the vision leaves never carry it.
func TestStructureRowExclusion(t *testing.T) {
	hybrid := recorded(t, "T1", "/points/query", 0)
	dense := recorded(t, "T13", "/points/query", 0)
	scrollDocs := recorded(t, "T7d", "/points/scroll", 0)
	vision := recorded(t, "V1", "_vision/points/query", 0)
	visionSparse := recorded(t, "V1", "_vision/points/query", 2)
	text := "/qdrant/collections/ragflow_" + TA
	visionColl := "/qdrant/collections/ragflow_" + TA + "_" + KBV + "_vision"
	kinds := func(k ...any) []any { return k }
	hybridWith := func(k []any) []byte {
		return mutate(t, hybrid, func(b map[string]any) { bothFilters(b, func(f map[string]any) { setStructureExclusion(f, k) }) })
	}
	topWith := func(r recordedRequest, k []any) []byte {
		return mutate(t, r, func(b map[string]any) { setStructureExclusion(b["filter"].(map[string]any), k) })
	}
	both := kinds("entity", "relation")
	for _, c := range []struct {
		name, path string
		body       []byte
		docs       []string
		want       string // "" = admitted
	}{
		{"hybrid with the exclusion", text + "/points/query", hybridWith(both), nil, ""},
		{"S14 dense-only with the exclusion", text + "/points/query", topWith(dense, both), nil, ""},
		{"S16 document scroll with the exclusion", text + "/points/scroll", topWith(scrollDocs, both), []string{D1}, ""},
		{"hybrid without the exclusion", text + "/points/query", hybridWith(nil), nil, RefusalFilter},
		{"S14 dense-only without the exclusion", text + "/points/query", topWith(dense, nil), nil, RefusalFilter},
		{"S16 document scroll without the exclusion", text + "/points/scroll", topWith(scrollDocs, nil), []string{D1}, RefusalFilter},
		{"hybrid excluding entity only", text + "/points/query", hybridWith(kinds("entity")), nil, RefusalFilter},
		{"hybrid excluding another kind too", text + "/points/query", hybridWith(kinds("entity", "relation", "mind_map")), nil, RefusalFilter},
		{"hybrid excluding another kind instead", text + "/points/query", hybridWith(kinds("entity", "subgraph")), nil, RefusalFilter},
		{"hybrid with the exclusion twice", text + "/points/query", mutate(t, hybrid, func(b map[string]any) {
			bothFilters(b, func(f map[string]any) {
				setStructureExclusion(f, both)
				addMustNot(f, map[string]any{"key": "knowledge_graph_kwd", "match": map[string]any{"any": both}})
			})
		}), nil, RefusalFilter},
		{"vision MaxSim carrying the exclusion", visionColl + "/points/query", mutate(t, vision, func(b map[string]any) {
			setStructureExclusion(prefetchFilter(b, 0), both)
		}), nil, RefusalFilter},
		{"vision sparse carrying the exclusion", visionColl + "/points/query", topWith(visionSparse, both), nil, RefusalFilter},
	} {
		t.Run(c.name, func(t *testing.T) {
			v := newEnv(t)
			token := v.register(TA, datasets(KB1, KBV), c.docs, true)
			got := v.send(token, http.MethodPost, c.path, c.body)
			if c.want == "" {
				if got.status != http.StatusOK || got.refusal != "" {
					t.Fatalf("status %d refusal %q, want admitted (%s)", got.status, got.refusal, got.body)
				}
				if refused := v.reg.Refused(token); refused != nil {
					t.Fatalf("ledger %v", refused)
				}
				return
			}
			if got.status != http.StatusForbidden || got.refusal != c.want {
				t.Fatalf("status %d refusal %q, want 403 %q (%s)", got.status, got.refusal, c.want, got.body)
			}
			if forwarded := v.qdrant.forwarded(); len(forwarded) != 0 {
				t.Fatalf("refused request reached Qdrant: %+v", forwarded)
			}
		})
	}
}
