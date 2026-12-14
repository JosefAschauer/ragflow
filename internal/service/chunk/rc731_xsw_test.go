package chunk

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"reflect"
	"strings"
	"sync"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
)

// RC-731 / RC-733 (X-SW): SwitchChunks checks every requested id before its
// first write, sends the maps the bounded engine accepts, and mirrors the
// switch onto the chunk's vision regions.

// xswEvents is one ordered record of what a switch did.
type xswEvents struct {
	mu     sync.Mutex
	events []string
}

func (e *xswEvents) add(event string) {
	e.mu.Lock()
	defer e.mu.Unlock()
	e.events = append(e.events, event)
}

func (e *xswEvents) list() []string {
	e.mu.Lock()
	defer e.mu.Unlock()
	return append([]string(nil), e.events...)
}

func (e *xswEvents) count(prefix string) int {
	n := 0
	for _, event := range e.list() {
		if strings.HasPrefix(event, prefix) {
			n++
		}
	}
	return n
}

// xswEngine is the text engine of the switch tests. GetChunk answers the row
// as the last write left it (a stateful store), UpdateChunks records the maps
// and applies the availability, and VisionStore exposes the recording client
// as the Qdrant doc engine does.
type xswEngine struct {
	switchChunksEngineMock
	mu     sync.Mutex
	events *xswEvents
	getErr map[string]error
	client *qdrant.Client
}

func (e *xswEngine) GetChunk(_ context.Context, _, chunkID string, _ []string) (interface{}, error) {
	e.mu.Lock()
	defer e.mu.Unlock()
	if err := e.getErr[chunkID]; err != nil {
		return nil, err
	}
	row, ok := e.rows[chunkID]
	if !ok {
		return nil, nil
	}
	return copyMap(row), nil
}

func (e *xswEngine) UpdateChunks(_ context.Context, condition, newValue map[string]interface{}, indexName, datasetID string) error {
	e.mu.Lock()
	defer e.mu.Unlock()
	e.updateCalls = append(e.updateCalls, updateChunksCall{condition: copyMap(condition), newValue: copyMap(newValue), indexName: indexName, datasetID: datasetID})
	id, _ := condition["id"].(string)
	e.events.add("update:" + id)
	if row, ok := e.rows[id]; ok {
		row["available_int"] = newValue["available_int"]
	}
	return nil
}

func (e *xswEngine) VisionStore() *qdrant.Client { return e.client }

func (e *xswEngine) updates() []updateChunksCall {
	e.mu.Lock()
	defer e.mu.Unlock()
	return append([]updateChunksCall(nil), e.updateCalls...)
}

type xswTransport func(*http.Request) (*http.Response, error)

func (f xswTransport) RoundTrip(r *http.Request) (*http.Response, error) { return f(r) }

// xswVision is the vision store: every payload write is recorded (also a
// failed one), and failOn names the collection whose write fails with fail.
type xswVision struct {
	events *xswEvents
	mu     sync.Mutex
	writes []map[string]any
	paths  []string
	failOn string
	fail   error
}

func (v *xswVision) client(t *testing.T) *qdrant.Client {
	t.Helper()
	httpClient := &http.Client{Transport: xswTransport(func(r *http.Request) (*http.Response, error) {
		body := `{"status":"ok","result":{"exists":true}}`
		if !strings.HasSuffix(r.URL.Path, "/exists") {
			raw, _ := io.ReadAll(r.Body)
			var decoded map[string]any
			_ = json.Unmarshal(raw, &decoded)
			v.events.add("mirror")
			v.mu.Lock()
			v.writes = append(v.writes, decoded)
			v.paths = append(v.paths, r.URL.Path)
			fail := v.fail != nil && strings.Contains(r.URL.Path, v.failOn)
			err := v.fail
			v.mu.Unlock()
			if fail {
				return nil, err
			}
			body = `{"status":"ok","result":{"status":"completed"}}`
		}
		return &http.Response{StatusCode: 200, Header: http.Header{"Content-Type": {"application/json"}}, Body: io.NopCloser(strings.NewReader(body)), Request: r}, nil
	})}
	client, err := qdrant.NewClient("http://qdrant.test", httpClient)
	if err != nil {
		t.Fatal(err)
	}
	return client
}

func (v *xswVision) pathCount(fragment string) int {
	v.mu.Lock()
	defer v.mu.Unlock()
	n := 0
	for _, p := range v.paths {
		if strings.Contains(p, fragment) {
			n++
		}
	}
	return n
}

type xswFixtureOut struct {
	svc    *ChunkService
	engine *xswEngine
	vision *xswVision
	events *xswEvents
	marked [][]string
	ctx    context.Context
}

// xswSetup seeds kb-1 (tenant-1, a fork profile) and document d1, with rows.
func xswSetup(t *testing.T, rows map[string]map[string]interface{}) *xswFixtureOut {
	t.Helper()
	forkmodetest.On(t)
	db := setupChunkTestDB(t)
	pushChunkTestDB(t, db)
	insertChunkTestUserTenant(t, "user-1", "tenant-1")
	insertChunkTestKB(t, "kb-1", "tenant-1")
	insertChunkTestDoc(t, "d1", "kb-1")
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatalf("seed fork profile: %v", err)
	}
	out := &xswFixtureOut{events: &xswEvents{}}
	out.vision = &xswVision{events: out.events}
	out.engine = &xswEngine{events: out.events, client: out.vision.client(t)}
	out.engine.rows = rows
	out.svc = &ChunkService{
		docEngine: out.engine,
		kbDAO:     dao.NewKnowledgebaseDAO(),
		markWikiDirtyFunc: func(_, _, _ string, chunkIDs []string, _ int64) {
			out.events.add("mark")
			out.marked = append(out.marked, append([]string(nil), chunkIDs...))
		},
	}
	out.ctx = chunkTestContext(t, "user-1", "tenant-1")
	return out
}

func xswRow(doc string, available int) map[string]interface{} {
	return map[string]interface{}{"doc_id": doc, "available_int": available}
}

// goldenSwitch reads the shared golden the bounded engine's pins read too.
func goldenSwitch(t *testing.T) (switchMaps, revertMaps map[string]map[string]any) {
	t.Helper()
	raw, err := os.ReadFile("../../engine/qdrant/testdata/rc731_switch_maps.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Switch map[string]map[string]any `json:"switch"`
		Revert map[string]map[string]any `json:"revert"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	return golden.Switch, golden.Revert
}

// asJSON normalises a value (int and float64 alike) for comparison.
func asJSON(t *testing.T, v any) any {
	t.Helper()
	raw, err := json.Marshal(v)
	if err != nil {
		t.Fatal(err)
	}
	var out any
	if err := json.Unmarshal(raw, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

// W1: the mirror gets every requested id and the requested availability after
// the dirty mark; the engine maps equal the golden, for the switch and the revert.
func TestRC731W1_SwitchMirrorsAllRequestedIDsAfterTheDirtyMark(t *testing.T) {
	f := xswSetup(t, map[string]map[string]interface{}{"c1": xswRow("d1", 1), "c2": xswRow("d1", 0)})
	if err := f.svc.SwitchChunks(f.ctx, "kb-1", "d1", 0, []string{"c1", "c2"}); err != nil {
		t.Fatalf("SwitchChunks: %v", err)
	}
	wantEvents := []string{"update:c1", "update:c2", "mark", "mirror", "mirror"}
	if got := f.events.list(); !reflect.DeepEqual(got, wantEvents) {
		t.Fatalf("events %v, want %v", got, wantEvents)
	}
	if !reflect.DeepEqual(f.marked, [][]string{{"c1", "c2"}}) {
		t.Fatalf("marked %v", f.marked)
	}
	// The maps of the first id equal the golden; the second id's differ by the id only.
	golden, goldenRevert := goldenSwitch(t)
	updates := f.engine.updates()
	if len(updates) != 2 {
		t.Fatalf("updates %d", len(updates))
	}
	if !reflect.DeepEqual(asJSON(t, updates[0].condition), asJSON(t, golden["condition"])) || !reflect.DeepEqual(asJSON(t, updates[0].newValue), asJSON(t, golden["value"])) {
		t.Fatalf("switch maps %v %v, want the golden %v", updates[0].condition, updates[0].newValue, golden)
	}
	if !reflect.DeepEqual(updates[1].condition, map[string]interface{}{"id": "c2", "doc_id": "d1"}) ||
		!reflect.DeepEqual(updates[1].newValue, map[string]interface{}{"id": "c2", "available_int": 0}) {
		t.Fatalf("second id maps %v %v", updates[1].condition, updates[1].newValue)
	}
	// Both vision collections get the same payload and the requested ids.
	if len(f.vision.writes) != 2 {
		t.Fatalf("mirror writes %d, want 2", len(f.vision.writes))
	}
	for i, write := range f.vision.writes {
		if !reflect.DeepEqual(asJSON(t, write["payload"]), map[string]any{"available_int": float64(0)}) {
			t.Fatalf("mirror %d payload %v", i, write["payload"])
		}
		must, _ := write["filter"].(map[string]any)["must"].([]any)
		last, _ := must[len(must)-1].(map[string]any)
		if !reflect.DeepEqual(last["match"], map[string]any{"any": []any{"c1", "c2"}}) || last["key"] != "source_chunk_ids_kwd" {
			t.Fatalf("mirror %d filter %v", i, write["filter"])
		}
	}
	// The revert maps equal the golden's revert half.
	f.engine.mu.Lock()
	f.engine.updateCalls = nil
	f.engine.mu.Unlock()
	f.svc.revertChunkSwitches(f.ctx, "ragflow_tenant-1", "kb-1", "d1", []chunkSwitchTarget{{chunkID: "c1", existing: xswRow("d1", 1)}})
	reverts := f.engine.updates()
	if len(reverts) != 1 {
		t.Fatalf("reverts %d", len(reverts))
	}
	if !reflect.DeepEqual(asJSON(t, reverts[0].condition), asJSON(t, goldenRevert["condition"])) || !reflect.DeepEqual(asJSON(t, reverts[0].newValue), asJSON(t, goldenRevert["value"])) {
		t.Fatalf("revert maps %v %v, want the golden %v", reverts[0].condition, reverts[0].newValue, goldenRevert)
	}
}

// W2: a failed mirror is returned with the repeat hint and wraps the cause;
// the dirty mark ran, every id was written once, and nothing is written after
// the mirror (the text switch stands, as in prod).
func TestRC731W2_MirrorErrorIsReturnedWithoutARevert(t *testing.T) {
	f := xswSetup(t, map[string]map[string]interface{}{"c1": xswRow("d1", 1), "c2": xswRow("d1", 1)})
	injected := errors.New("injected mirror failure")
	f.vision.failOn, f.vision.fail = "_vision", injected
	err := f.svc.SwitchChunks(f.ctx, "kb-1", "d1", 0, []string{"c1", "c2"})
	const prefix = "vision availability update failed (repeat the switch to repair it): "
	if err == nil || !strings.HasPrefix(err.Error(), prefix) || !errors.Is(err, injected) {
		t.Fatalf("error %v, want the %q prefix wrapping the injected error", err, prefix)
	}
	if f.events.count("mark") != 1 {
		t.Fatalf("the dirty mark ran %d times, want 1", f.events.count("mark"))
	}
	if n := len(f.engine.updates()); n != 2 {
		t.Fatalf("engine writes %d, want exactly one per requested id", n)
	}
	events := f.events.list()
	firstMirror := -1
	for i, event := range events {
		if event == "mirror" && firstMirror < 0 {
			firstMirror = i
		}
		if strings.HasPrefix(event, "update:") && firstMirror >= 0 {
			t.Fatalf("a write after the mirror (a revert): %v", events)
		}
	}
	if firstMirror < 0 {
		t.Fatalf("no mirror attempt: %v", events)
	}
}

func assertNothingWritten(t *testing.T, f *xswFixtureOut) {
	t.Helper()
	if n := len(f.engine.updates()); n != 0 {
		t.Errorf("engine writes %d, want none", n)
	}
	if got := f.events.list(); len(got) != 0 {
		t.Errorf("events %v, want none (no write, mirror or dirty mark)", got)
	}
}

func assertRefused(t *testing.T, err error, want string) {
	t.Helper()
	if err == nil || err.Error() != want {
		t.Fatalf("error %v, want %q", err, want)
	}
}

func TestRC731W3a_ForeignDocumentChunkIsRefused(t *testing.T) {
	f := xswSetup(t, map[string]map[string]interface{}{"c1": xswRow("other-doc", 1)})
	err := f.svc.SwitchChunks(f.ctx, "kb-1", "d1", 0, []string{"c1"})
	assertRefused(t, err, "can't switch c1: not a chunk of this document")
	assertNothingWritten(t, f)
}

func TestRC731W3b_MissingChunkIsRefused(t *testing.T) {
	f := xswSetup(t, map[string]map[string]interface{}{})
	err := f.svc.SwitchChunks(f.ctx, "kb-1", "d1", 0, []string{"c1"})
	assertRefused(t, err, "can't switch c1: not found")
	assertNothingWritten(t, f)
}

func TestRC731W3c_CompiledRowIsRefused(t *testing.T) {
	row := xswRow("d1", 1)
	row["compile_kwd"] = "wiki"
	f := xswSetup(t, map[string]map[string]interface{}{"c1": row})
	err := f.svc.SwitchChunks(f.ctx, "kb-1", "d1", 0, []string{"c1"})
	assertRefused(t, err, "can't switch c1: not a chunk")
	assertNothingWritten(t, f)
}

// W3d: the valid id comes first, so a check that runs per write would have
// written it before refusing the foreign one.
func TestRC731W3d_OneForeignIDRefusesTheWholeRequestBeforeAnyWrite(t *testing.T) {
	f := xswSetup(t, map[string]map[string]interface{}{"c1": xswRow("d1", 1), "c2": xswRow("other-doc", 1)})
	err := f.svc.SwitchChunks(f.ctx, "kb-1", "d1", 0, []string{"c1", "c2"})
	assertRefused(t, err, "can't switch c2: not a chunk of this document")
	assertNothingWritten(t, f)
}

func TestRC731W3e_ReadErrorFailsTheRequest(t *testing.T) {
	f := xswSetup(t, map[string]map[string]interface{}{"c1": xswRow("d1", 1)})
	injected := errors.New("injected read failure")
	f.engine.getErr = map[string]error{"c1": injected}
	err := f.svc.SwitchChunks(f.ctx, "kb-1", "d1", 0, []string{"c1"})
	if !errors.Is(err, injected) {
		t.Fatalf("error %v, want the injected read error", err)
	}
	if strings.Contains(err.Error(), "not found") {
		t.Fatalf("a read error reported as the not-found refusal: %v", err)
	}
	assertNothingWritten(t, f)
}

// W4: the legacy collection fails after the per-dataset one succeeded; the
// identical second call repeats the engine write and both mirror writes, so a
// retry heals.
func TestRC731W4_RetryRepeatsTheWriteAndBothMirrors(t *testing.T) {
	f := xswSetup(t, map[string]map[string]interface{}{"c1": xswRow("d1", 1)})
	injected := errors.New("injected legacy failure")
	f.vision.failOn, f.vision.fail = "ragflow_tenant-1_vision", injected
	if err := f.svc.SwitchChunks(f.ctx, "kb-1", "d1", 0, []string{"c1"}); !errors.Is(err, injected) {
		t.Fatalf("first call: %v, want the injected legacy error", err)
	}
	f.vision.mu.Lock()
	f.vision.fail = nil
	f.vision.mu.Unlock()
	if err := f.svc.SwitchChunks(f.ctx, "kb-1", "d1", 0, []string{"c1"}); err != nil {
		t.Fatalf("second call: %v", err)
	}
	if n := len(f.engine.updates()); n != 2 {
		t.Fatalf("engine writes %d, want 2 (one per call)", n)
	}
	if n := f.vision.pathCount("/collections/ragflow_tenant-1_kb-1_vision/"); n != 2 {
		t.Fatalf("per-dataset mirror writes %d, want 2", n)
	}
	if n := f.vision.pathCount("/collections/ragflow_tenant-1_vision/"); n != 2 {
		t.Fatalf("legacy mirror writes %d, want 2", n)
	}
}
