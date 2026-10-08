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
		_, _ = w.Write(envelope(map[string]any{"exists": true}))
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
	gateway, err := NewGateway(v.reg, qdrant.URL, qdrant.Client(), func(ctx context.Context, bucket, key string) ([]byte, error) {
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
// dataset KB2 (A is a normal member of B), tenant C owns KBX; documents; the
// fork object inventory of KBV's page images.
func (v *env) seed() {
	t, db := v.t, v.db
	valid := string(entity.StatusValid)
	for _, tenant := range []string{TA, TB, TC} {
		if err := db.Create(&entity.Tenant{ID: tenant, Status: strPtr(valid)}).Error; err != nil {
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

// register delegates the datasets to user (default tenant A's owner).
func (v *env) register(user string, ds []Dataset, docs []string, vision bool) string {
	v.t.Helper()
	token, err := v.reg.Register(Delegation{UserID: user, TenantIDs: tenantsOf(ds), Datasets: ds, Vision: vision,
		Documents: docs, Deadline: v.now.Add(10 * time.Minute)})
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
	"V3":    {[]string{KBV}, nil, true, visionShapes(shapeVisionStages3)},
	"Vdoc":  {[]string{KBV}, []string{DV}, true, visionShapes(shapeVision)},
	"Vthr":  {[]string{KBV}, nil, true, visionShapes(shapeVision)},
	"Vint8": {[]string{KBV}, nil, true, visionShapes(shapeVision)},
	"VT":    {[]string{KB1, KBV}, nil, true, visionShapes(shapeVision)},
	"Vcomp": {[]string{KBV}, nil, true, visionShapes(shapeVision)},
	"TB":    {[]string{KB1, KB2}, nil, false, []string{"S1", shapeHybrid, "S1", shapeHybrid, shapeRetrieve, shapeRetrieve}},
}

func visionShapes(maxSim string) []string {
	return []string{"S1", shapeHybrid, maxSim, maxSim, shapeVisionSparse, shapeVisionSparse, shapeHydration, shapeGroupText, shapeGroupVision}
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
	text := "/qdrant/collections/ragflow_" + TA
	visionColl := "/qdrant/collections/ragflow_" + TA + "_" + KBV + "_vision"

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
		{"retrieve on a vision collection", "POST", visionColl + "/points", retrieve.bytes(), nil, RefusalRoute},
		// collections outside the delegation
		{"other tenant's collection", "POST", "/qdrant/collections/ragflow_" + TC + "/points/query", hybrid.bytes(), nil, RefusalCollection},
		{"doc meta collection", "GET", "/qdrant/collections/ragflow_doc_meta_" + TA + "/exists", nil, nil, RefusalCollection},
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
		{"three-stage leaf without kb_id", "POST", visionColl + "/points/query", mutate(t, stages3, func(b map[string]any) {
			leaf := b["prefetch"].([]any)[0].(map[string]any)["prefetch"].(map[string]any)["filter"].(map[string]any)
			dropMust(leaf, func(c map[string]any) bool { return clauseKey(c) != "kb_id" })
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
		"key outside the inventory":          {token, "bucket=" + KBV + "&key=other.png", RefusalObject},
		"bucket outside the delegation":      {token, "bucket=" + KBX + "&key=x.png", RefusalObject},
		"key of another dataset's bucket":    {token, "bucket=" + KB1 + "&key=page-1-pk.png", RefusalObject},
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

// Every vision collection name the fork probes for the delegated tenants and
// datasets is admitted, and nothing else (search.py _vision_collection_names).
func TestVisionCollectionsAreDerived(t *testing.T) {
	v := newEnv(t)
	token := v.register(TA, datasets(KB1, KB2, KBV), nil, true)
	e := v.reg.entries[token]
	want := map[string]collectionKind{"ragflow_" + TA: textCollection, "ragflow_" + TB: textCollection,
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
	if got := len(v.reg.entries[text].collections); got != 1 {
		t.Fatalf("a request without vision admits only its text collections: %v", v.reg.entries[text].collections)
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
		"unsorted tenants":    func(d *Delegation) { d.TenantIDs = []string{TB, TA} },
		"extra tenant":        func(d *Delegation) { d.TenantIDs = []string{TA, TB, TC} },
		"missing tenant":      func(d *Delegation) { d.TenantIDs = []string{TA} },
		"duplicate dataset":   func(d *Delegation) { d.Datasets = datasets(KB1, KB1, KB2) },
		"empty documents":     func(d *Delegation) { d.Documents = []string{} },
		"underscore in id":    func(d *Delegation) { d.Datasets = []Dataset{{ID: "a_b", TenantID: TA}, {ID: KB2, TenantID: TB}} },
		"no datasets":         func(d *Delegation) { d.Datasets = nil },
		"slash in a document": func(d *Delegation) { d.Documents = []string{"../x"} },
	} {
		d := ok
		change(&d)
		if _, err := v.reg.Register(d); err == nil {
			t.Fatalf("%s: registered", name)
		}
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
