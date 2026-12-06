package abstain

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkeval/store"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/pyvalue"
	"ragflow/internal/server/config"
	"ragflow/internal/visioncanonical"
)

// commandGoldens is testdata/command_goldens.json
// (vision_sidecar/harness/wp9_abstain_goldens.py commands, CPython).
type commandGoldens struct {
	Prior        string `json:"prior"`
	S4           string `json:"s4"`
	ExportStdout string `json:"export_stdout"`
	ABResult     string `json:"ab_result"`
	Model        string `json:"model"`
	S5           string `json:"s5"`
	ABStdout     string `json:"ab_stdout"`
}

func loadCommandGoldens(t *testing.T) commandGoldens {
	t.Helper()
	raw, err := os.ReadFile("testdata/command_goldens.json")
	if err != nil {
		t.Fatal(err)
	}
	var g commandGoldens
	if err := json.Unmarshal(raw, &g); err != nil {
		t.Fatal(err)
	}
	return g
}

func load(t *testing.T, text string) any {
	t.Helper()
	v, err := pyvalue.JSONLoads(text, 64, pyvalue.SurrogatePass)
	if err != nil {
		t.Fatalf("load %s: %v", text, err)
	}
	return v
}

// docFixture is one document of the fake database; config is its fork
// document config (nil: none).
type docFixture struct {
	kb, status string
	log        *string
	config     *entity.ForkDocumentConfig
}

// fakeReads is the database: one dataset kb1 of tenant t1, at vision
// generation visionGeneration.
type fakeReads struct {
	events           *[]string
	noKB             bool
	visionGeneration int32
	profile          *entity.ForkDatasetProfile
	done             []string
	docs             map[string]docFixture
	inventory        [][2]string
}

func (r *fakeReads) KB(_ context.Context, kbID string) (*entity.Knowledgebase, error) {
	*r.events = append(*r.events, "kb")
	if r.noKB || kbID != "kb1" {
		return nil, nil
	}
	return &entity.Knowledgebase{ID: "kb1", TenantID: "t1", VisionGeneration: r.visionGeneration}, nil
}

func (r *fakeReads) Profile(context.Context, string) (*entity.ForkDatasetProfile, error) {
	return r.profile, nil
}

func (r *fakeReads) DoneDocuments(context.Context, string) ([]string, error) { return r.done, nil }

func (r *fakeReads) Document(_ context.Context, docID string) (*entity.Document, error) {
	d, ok := r.docs[docID]
	if !ok {
		return nil, nil
	}
	name := docID + ".pdf"
	return &entity.Document{ID: docID, KbID: d.kb, Name: &name}, nil
}

func (r *fakeReads) IngestionStatus(_ context.Context, docID string) (string, *string, error) {
	d := r.docs[docID]
	return d.status, d.log, nil
}

func (r *fakeReads) DocumentConfig(_ context.Context, docID string) (*entity.ForkDocumentConfig, error) {
	return r.docs[docID].config, nil
}

func (r *fakeReads) DatasetObjectInventory(context.Context, string) ([][2]string, error) {
	return r.inventory, nil
}

// recStore records the store calls in order over the real store.
type recStore struct {
	*store.Store
	events *[]string
}

func (s recStore) TryLockArtifact(id string) (func(), error) {
	*s.events = append(*s.events, "lock")
	release, err := s.Store.TryLockArtifact(id)
	if err != nil {
		return nil, err
	}
	return func() { *s.events = append(*s.events, "unlock"); release() }, nil
}

func (s recStore) ReadRecords(id string) ([]*pyvalue.Dict, error) {
	*s.events = append(*s.events, "read")
	return s.Store.ReadRecords(id)
}

func (s recStore) WriteArtifactRecords(id string, records []*pyvalue.Dict) error {
	*s.events = append(*s.events, "write")
	return s.Store.WriteArtifactRecords(id, records)
}

func (s recStore) WriteABResult(id string, payload *pyvalue.Dict) error {
	*s.events = append(*s.events, "write_ab")
	return s.Store.WriteABResult(id, payload)
}

// fakeSidecar builds each document's records from its candidates (crop-order
// member lists) and the request's generation, as the S11 records; the A/B
// answers the configured decisions.
type fakeSidecar struct {
	t          *testing.T
	events     *[]string
	candidates map[string][][]string
	failDoc    string
	exports    []visioncanonical.AbstainExportRequest
	attempts   []forkrun.AbstainExportAttempt
	abs        []visioncanonical.AbstainABRequest
	decisions  string
	abResult   string
	laneOff    bool
	call       *forkrun.AbstainCall
}

func commandRecord(t *testing.T, doc, generation string, crop []string) *pyvalue.Dict {
	sorted := append([]string(nil), crop...)
	for i := range sorted {
		for j := i + 1; j < len(sorted); j++ {
			if sorted[j] < sorted[i] {
				sorted[i], sorted[j] = sorted[j], sorted[i]
			}
		}
	}
	crops := make([]string, len(crop))
	for i, m := range crop {
		crops[i] = "kb1-crop-" + m
	}
	text, _ := json.Marshal(map[string]any{"crops": crops, "crop": crop, "sorted": sorted})
	var parts struct{ Crops, Crop, Sorted json.RawMessage }
	_ = json.Unmarshal(text, &parts)
	return load(t, fmt.Sprintf(`{"candidate_key": %q, "canonical": {"dataset_id": "kb1", "doc_id": %q, "parse_generation": %q, `+
		`"grouper_version": "7", "member_ids": %s}, "reason": "formula_split", "page_num": 1, "crop_img_ids": %s, `+
		`"crop_member_ids": %s, "ocr_preview": "Müller — 中", "label": null, "labeler": null, "labeled_at": null, `+
		`"generator_version": "p2-4a-2", "exported_at": "2026-11-10T12:30:05+00:00"}`,
		doc+":"+generation+":"+strings.Join(sorted, ","), doc, generation, parts.Sorted, parts.Crops, parts.Crop)).(*pyvalue.Dict)
}

func (s *fakeSidecar) AbstainExport(_ context.Context, request visioncanonical.AbstainExportRequest, attempt forkrun.AbstainExportAttempt) (*forkrun.AbstainCall, error) {
	*s.events = append(*s.events, "call "+request.Scope.DocID)
	s.exports = append(s.exports, request)
	s.attempts = append(s.attempts, attempt)
	if attempt.Generation != request.ParseGeneration || attempt.DocID != request.Scope.DocID || attempt.Collection != "ragflow_t1" {
		s.t.Errorf("attempt %+v for request %+v", attempt, request)
	}
	if request.Scope.DocID == s.failDoc {
		return &forkrun.AbstainCall{Err: errors.New("sidecar failure: boundary")}, nil
	}
	records := []*pyvalue.Dict{}
	for _, crop := range s.candidates[request.Scope.DocID] {
		records = append(records, commandRecord(s.t, request.Scope.DocID, request.ParseGeneration, crop))
	}
	return &forkrun.AbstainCall{Result: &visioncanonical.AbstainResult{Records: records}}, nil
}

func (s *fakeSidecar) AbstainAB(_ context.Context, request visioncanonical.AbstainABRequest, attempt forkrun.AbstainABAttempt) (*forkrun.AbstainCall, error) {
	*s.events = append(*s.events, "call ab")
	s.abs = append(s.abs, request)
	if s.call != nil {
		return s.call, nil
	}
	return &forkrun.AbstainCall{Result: &visioncanonical.AbstainResult{Decisions: load(s.t, s.decisions).(*pyvalue.Dict),
		ABResult: load(s.t, s.abResult).(*pyvalue.Dict), AllLaneOff: s.laneOff}}, nil
}

// fakeModels resolves one image2text model.
type fakeModels struct {
	calls int
	slot  visioncanonical.ChatModelConfig
	err   error
}

func (m *fakeModels) Image2TextConfig(_ context.Context, _, id string) (visioncanonical.ChatModelConfig, error) {
	m.calls++
	if m.err != nil {
		return visioncanonical.ChatModelConfig{}, m.err
	}
	slot := m.slot
	if slot.Ref == "" {
		slot.Ref = id
	}
	return slot, nil
}

type harness struct {
	events  []string
	dir     string
	store   *store.Store
	reads   *fakeReads
	sidecar *fakeSidecar
	models  *fakeModels
	stdout  bytes.Buffer
	stderr  bytes.Buffer
	c       *Commands
}

func newHarness(t *testing.T) *harness {
	t.Helper()
	dir := t.TempDir()
	h := &harness{dir: filepath.Join(dir, "artifact_gold")}
	h.store = store.New(config.ForkEvalStoreConfig{Dir: dir, ArtifactGoldDir: h.dir}, nil, nil)
	g := loadCommandGoldens(t)
	log1 := "log-1"
	h.reads = &fakeReads{events: &h.events, profile: &entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1},
		done: []string{"doc1"}, docs: map[string]docFixture{"doc1": {kb: "kb1", status: common.COMPLETED, log: &log1}},
		inventory: [][2]string{{"kb1", "crop-a"}, {"kb1", "crop-b"}}}
	h.sidecar = &fakeSidecar{t: t, events: &h.events, candidates: map[string][][]string{"doc1": {{"b", "a"}}},
		decisions: `{"k1": "merge", "k2": "no_crop"}`, abResult: g.ABResult}
	h.models = &fakeModels{slot: visioncanonical.ChatModelConfig{LLMFactory: "OpenAI-API-Compatible", LLMName: "vlm",
		ModelType: visioncanonical.VLMModelType, APIBase: "https://api.example.com/v1", MaxTokens: 4096}}
	h.c = &Commands{Reads: h.reads, Store: recStore{Store: h.store, events: &h.events}, Sidecar: h.sidecar, Models: h.models,
		ChatMode: "stub", ChatStubURL: "http://chat-stub:8080/v1", ChatKey: func() error { return nil },
		Endpoints: []string{"chat-stub:8080"},
		Now:       func() time.Time { return time.Date(2026, 11, 10, 12, 30, 5, 123000, time.UTC) },
		Stdout:    &h.stdout, Stderr: &h.stderr}
	return h
}

func (h *harness) s4(t *testing.T) string {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(h.dir, "kb1.json"))
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		t.Fatal(err)
	}
	return string(data)
}

func (h *harness) writeS4(t *testing.T, text string) {
	t.Helper()
	if err := os.MkdirAll(h.dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(h.dir, "kb1.json"), []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
}

func (h *harness) keys(t *testing.T) []string {
	t.Helper()
	records, err := h.store.ReadRecords("kb1")
	if err != nil {
		t.Fatal(err)
	}
	keys := []string{}
	for _, r := range records {
		k, _ := r.Get("candidate_key")
		label, _ := r.Get("label")
		keys = append(keys, fmt.Sprintf("%v=%v", k, label))
	}
	return keys
}

// unlocked: the lock is free again (another holder can take it).
func (h *harness) unlocked(t *testing.T) bool {
	t.Helper()
	release, err := h.store.TryLockArtifact("kb1")
	if err != nil {
		return false
	}
	release()
	return true
}

func doc(id string) *string { return &id }

// AX-1 (A2), AX-22, AX-21: the order KB read → lock → prior read → each
// document's call → write → unlock (then the summary's read-back); the S4
// bytes keep a hand-edited prior record (NaN, 1.0) of an unscanned document
// and add the fresh record, as CPython's json.dump(indent=2,
// ensure_ascii=False); stdout is the fork's f-string over the file read back.
func TestExportOrderBytesAndStdout(t *testing.T) {
	h := newHarness(t)
	g := loadCommandGoldens(t)
	h.writeS4(t, g.Prior)
	h.reads.done = []string{"doc1", "doc2"}
	log2 := "log-2"
	h.reads.docs["doc2"] = docFixture{kb: "kb1", status: common.COMPLETED, log: &log2}
	if code := h.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatalf("exit %d: %s", code, h.stderr.String())
	}
	if got := strings.Join(h.events, ","); got != "kb,lock,read,call doc1,call doc2,write,unlock,read" {
		t.Errorf("order %s", got)
	}
	if got := h.s4(t); got != g.S4 {
		t.Errorf("S4\n got %s\nwant %s", got, g.S4)
	}
	// AX-21: counts (3, 1, 1, 0, 1) from the file read back after the write.
	h2 := newHarness(t)
	h2.writeS4(t, `{"dataset_id": "kb1", "records": [{"candidate_key": "g1", "canonical": {"doc_id": "doc-gone"}, "label": "merge"}, `+
		`{"candidate_key": "g2", "canonical": {"doc_id": "doc-gone"}, "label": "unsure"}]}`)
	if code := h2.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatalf("exit %d: %s", code, h2.stderr.String())
	}
	path := filepath.Join(h2.dir, "kb1.json")
	if want := strings.Replace(g.ExportStdout, "<path>", path, 1); h2.stdout.String() != want {
		t.Errorf("stdout\n got %q\nwant %q", h2.stdout.String(), want)
	}
}

// AX-2 (A2b): the lock held by another descriptor → abstain_busy, exit 1, no
// sidecar spawn, the file untouched.
func TestExportLockHeld(t *testing.T) {
	h := newHarness(t)
	release, err := h.store.TryLockArtifact("kb1")
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	if code := h.c.Export(context.Background(), "kb1", nil); code != 1 || !strings.HasPrefix(h.stderr.String(), "fork-abstain: abstain_busy: ") {
		t.Fatalf("exit %d: %q", code, h.stderr.String())
	}
	if len(h.sidecar.exports) != 0 || h.s4(t) != "" {
		t.Fatalf("spawned %d, file %q", len(h.sidecar.exports), h.s4(t))
	}
}

// AX-3 (A3), AX-8: two exports of one parse with a label added between them
// carry the label through the merge; a reparse (new pipeline_log_id) sends the
// new generation and the new key carries nothing (the old record of the
// rescanned document is dropped).
func TestExportCarriesLabelsWithinAParse(t *testing.T) {
	h := newHarness(t)
	if code := h.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatal(h.stderr.String())
	}
	labelled := strings.Replace(h.s4(t), `"label": null`, `"label": "merge"`, 1)
	h.writeS4(t, labelled)
	if code := h.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatal(h.stderr.String())
	}
	if got := fmt.Sprint(h.keys(t)); got != "[doc1:log-1:a,b=merge]" {
		t.Fatalf("after re-export %s", got)
	}
	log9 := "log-9"
	h.reads.docs["doc1"] = docFixture{kb: "kb1", status: common.COMPLETED, log: &log9}
	if code := h.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatal(h.stderr.String())
	}
	if last := h.sidecar.exports[len(h.sidecar.exports)-1]; last.ParseGeneration != "log-9" {
		t.Fatalf("generation sent %q", last.ParseGeneration)
	}
	if got := fmt.Sprint(h.keys(t)); got != "[doc1:log-9:a,b=<nil>]" {
		t.Fatalf("after reparse %s", got)
	}
}

// AX-4: a missing dataset is exit 1 with no lock or record file created.
func TestExportMissingDataset(t *testing.T) {
	h := newHarness(t)
	h.reads.noKB = true
	if code := h.c.Export(context.Background(), "kb1", nil); code != 1 || h.stderr.Len() != 0 {
		t.Fatalf("exit %d: %q", code, h.stderr.String())
	}
	if _, err := os.Stat(h.dir); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("artifact dir touched: %v", err)
	}
}

// AX-5 (A5): the second document's call fails → no S4 write, the prior file
// byte-equal, the lock released, exit 1.
func TestExportAbortsOnACallFailure(t *testing.T) {
	h := newHarness(t)
	g := loadCommandGoldens(t)
	h.writeS4(t, g.Prior)
	h.reads.done = []string{"doc1", "doc2"}
	log2 := "log-2"
	h.reads.docs["doc2"] = docFixture{kb: "kb1", status: common.COMPLETED, log: &log2}
	h.sidecar.failDoc = "doc2"
	if code := h.c.Export(context.Background(), "kb1", nil); code != 1 || !strings.HasPrefix(h.stderr.String(), "fork-abstain: sidecar: doc2: ") {
		t.Fatalf("exit %d: %q", code, h.stderr.String())
	}
	if h.s4(t) != g.Prior || !h.unlocked(t) {
		t.Fatalf("file %q, unlocked %v", h.s4(t), h.unlocked(t))
	}
	for _, e := range h.events {
		if e == "write" {
			t.Fatal("written")
		}
	}
}

// AX-5b (S5(a) end to end), AX-9: a document reparsed with zero candidates
// loses its records; another document's records and a document without a
// generation (skipped, not scanned) keep theirs.
func TestExportDropsTheRecordsOfARescannedDocument(t *testing.T) {
	h := newHarness(t)
	h.reads.done = []string{"doc1", "doc2", "doc3"}
	log2 := "log-2"
	h.reads.docs["doc2"] = docFixture{kb: "kb1", status: common.COMPLETED, log: &log2}
	h.reads.docs["doc3"] = docFixture{kb: "kb1", status: common.COMPLETED, log: &log2}
	h.sidecar.candidates = map[string][][]string{"doc1": {{"a", "b"}}, "doc2": {{"c", "d"}}, "doc3": {{"e", "f"}}}
	if code := h.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatal(h.stderr.String())
	}
	h.sidecar.candidates["doc1"] = nil
	empty, blank := "", (*string)(nil)
	h.reads.docs["doc3"] = docFixture{kb: "kb1", status: common.COMPLETED, log: &empty}
	if code := h.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatal(h.stderr.String())
	}
	if got := fmt.Sprint(h.keys(t)); got != "[doc3:log-2:e,f=<nil> doc2:log-2:c,d=<nil>]" {
		t.Fatalf("records %s", got)
	}
	h.reads.docs["doc3"] = docFixture{kb: "kb1", status: common.COMPLETED, log: blank}
	calls := len(h.sidecar.exports)
	if code := h.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatal(h.stderr.String())
	}
	if len(h.sidecar.exports) != calls+2 || fmt.Sprint(h.keys(t)) != "[doc3:log-2:e,f=<nil> doc2:log-2:c,d=<nil>]" {
		t.Fatalf("nil generation: %d calls, %v", len(h.sidecar.exports)-calls, h.keys(t))
	}
}

// AX-10: --doc-id not found / of another dataset / not DONE → skipped,
// nothing scanned, every prior record kept; a valid one → only it scanned.
func TestExportDocIDChecks(t *testing.T) {
	h := newHarness(t)
	g := loadCommandGoldens(t)
	log2 := "log-2"
	h.reads.docs["doc-other"] = docFixture{kb: "kb2", status: common.COMPLETED, log: &log2}
	h.reads.docs["doc-running"] = docFixture{kb: "kb1", status: common.RUNNING, log: &log2}
	h.reads.docs["doc-gone"] = docFixture{kb: "kb1", status: common.COMPLETED, log: &log2}
	for _, id := range []string{"doc-absent", "doc-other", "doc-running"} {
		h.writeS4(t, g.Prior)
		if code := h.c.Export(context.Background(), "kb1", doc(id)); code != 0 {
			t.Fatalf("%s: %s", id, h.stderr.String())
		}
		if len(h.sidecar.exports) != 0 || fmt.Sprint(h.keys(t)) != "[gone-1=merge]" {
			t.Fatalf("%s: %d calls, %v", id, len(h.sidecar.exports), h.keys(t))
		}
	}
	h.sidecar.candidates["doc-gone"] = nil
	if code := h.c.Export(context.Background(), "kb1", doc("doc-gone")); code != 0 {
		t.Fatal(h.stderr.String())
	}
	if len(h.sidecar.exports) != 1 || h.sidecar.exports[0].Scope.DocID != "doc-gone" || fmt.Sprint(h.keys(t)) != "[]" {
		t.Fatalf("valid doc id: %d calls, %v", len(h.sidecar.exports), h.keys(t))
	}
	// An empty --doc-id is absent (the fork's `if args.doc_id:`): every DONE
	// document is scanned.
	if code := h.c.Export(context.Background(), "kb1", doc("")); code != 0 {
		t.Fatal(h.stderr.String())
	}
	if len(h.sidecar.exports) != 2 || h.sidecar.exports[1].Scope.DocID != "doc1" {
		t.Fatalf("empty doc id: %d calls", len(h.sidecar.exports))
	}
}

// AX-19: a dataset without a fork profile (no row, or another profile) →
// abstain_profile, no lock taken.
// AX-20: a corrupt prior → the fork's message, exit 1, no spawn.
func TestExportRefusals(t *testing.T) {
	for _, profile := range []*entity.ForkDatasetProfile{nil, {KbID: "kb1", Profile: "upstream"}} {
		h := newHarness(t)
		h.reads.profile = profile
		if code := h.c.Export(context.Background(), "kb1", nil); code != 1 || !strings.HasPrefix(h.stderr.String(), "fork-abstain: abstain_profile: ") {
			t.Fatalf("%+v: exit %d: %q", profile, code, h.stderr.String())
		}
		if _, err := os.Stat(filepath.Join(h.dir, "kb1.lock")); !errors.Is(err, os.ErrNotExist) {
			t.Fatalf("%+v: lock file: %v", profile, err)
		}
	}
	h := newHarness(t)
	h.writeS4(t, `{"records": [`)
	want := "fork-abstain: abstain_corrupt: artifact gold file is corrupt, refusing to proceed (would destroy labels): "
	if code := h.c.Export(context.Background(), "kb1", nil); code != 1 || !strings.HasPrefix(h.stderr.String(), want) {
		t.Fatalf("exit %d: %q", code, h.stderr.String())
	}
	if len(h.sidecar.exports) != 0 || !h.unlocked(t) {
		t.Fatal("spawned or lock kept")
	}
}

// The export request: the document's generation, configs from the fork
// profile (no document config: the profile's for both), name, scope and the
// request id's form. AX-24 (Go half): a document config overrides
// parser_config only; kb_parser_config stays the profile's.
func TestExportRequest(t *testing.T) {
	h := newHarness(t)
	h.reads.profile.ParserConfig = entity.JSONMap{"chunk_token_num": 512}
	log1 := "log-1"
	h.reads.docs["doc2"] = docFixture{kb: "kb1", status: common.COMPLETED, log: &log1,
		config: &entity.ForkDocumentConfig{DocID: "doc2", KbID: "kb1", ParserConfig: entity.JSONMap{"chunk_token_num": 256}}}
	h.reads.done = []string{"doc1", "doc2"}
	if code := h.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatal(h.stderr.String())
	}
	r := h.sidecar.exports[0]
	if r.ParseGeneration != "log-1" || r.Name != "doc1.pdf" || string(r.ParserConfig) != `{"chunk_token_num":512}` ||
		string(r.KBParserConfig) != `{"chunk_token_num":512}` || r.Scope != (visioncanonical.AbstainExportScope{TenantID: "t1", KBID: "kb1", DocID: "doc1"}) ||
		!strings.HasPrefix(r.RequestID, "abstain-export-kb1-doc1-") {
		t.Fatalf("request %+v", r)
	}
	r = h.sidecar.exports[1]
	if r.Scope.DocID != "doc2" || string(r.ParserConfig) != `{"chunk_token_num":256}` {
		t.Fatalf("document config: parser_config %s", r.ParserConfig)
	}
	if string(r.KBParserConfig) != `{"chunk_token_num":512}` {
		t.Fatalf("document config: kb_parser_config %s", r.KBParserConfig)
	}
}

func labelledS4(records ...string) string {
	return `{"dataset_id": "kb1", "records": [` + strings.Join(records, ", ") + `]}`
}

func labelled(key, label string) string {
	return fmt.Sprintf(`{"candidate_key": %s, "canonical": {"doc_id": "doc1", "member_ids": ["a", "b"]}, `+
		`"crop_img_ids": ["kb1-crop-b", "kb1-crop-a"], "crop_member_ids": ["b", "a"], "label": %s}`, key, label)
}

// AB-7 (A4), AB-10, AB-1b: the S5 bytes equal save_ab_result's json.dump with
// the model id as typed and a microsecond clock; stdout is the script's
// json.dumps(indent=2) with the non-ASCII model id escaped; the guard admits
// the stub URL whose host differs in case from the listed endpoint (the
// endpoint is derived as the sidecar derives it).
func TestABPayloadAndStdout(t *testing.T) {
	h := newHarness(t)
	g := loadCommandGoldens(t)
	h.c.ChatStubURL = "http://CHAT-STUB:8080/v1"
	h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`), labelled(`"k2"`, `"split"`)))
	if code := h.c.AB(context.Background(), "kb1", g.Model, "English"); code != 0 {
		t.Fatalf("exit %d: %s", code, h.stderr.String())
	}
	data, err := os.ReadFile(filepath.Join(h.dir, "kb1.abtest.json"))
	if err != nil || string(data) != g.S5 {
		t.Fatalf("S5 %v\n got %s\nwant %s", err, data, g.S5)
	}
	if h.stdout.String() != g.ABStdout {
		t.Fatalf("stdout\n got %q\nwant %q", h.stdout.String(), g.ABStdout)
	}
	r := h.sidecar.abs[0]
	if r.ModelID != g.Model || r.VLMModelConfig == nil || r.VLMModelConfig.Ref != pyvalue.Strip(g.Model) ||
		r.VLMModelConfig.APIBase != "http://CHAT-STUB:8080/v1" || r.Language != "English" || len(r.Records) != 2 {
		t.Fatalf("request %+v", r)
	}
	if got := strings.Join(h.events, ","); got != "kb,lock,read,call ab,write_ab,unlock" {
		t.Errorf("order %s", got)
	}
}

// AB-1 (A1): a resolved slot whose endpoint is not listed (stub mode with an
// unlisted stub URL; cloud mode with the real base) → abstain_model_endpoint,
// no spawn, no S5.
func TestABEndpointGuard(t *testing.T) {
	for name, edit := range map[string]func(*Commands){
		"stub":  func(c *Commands) { c.ChatStubURL = "http://other-stub:8080/v1" },
		"cloud": func(c *Commands) { c.ChatMode = "cloud" },
	} {
		h := newHarness(t)
		edit(h.c)
		h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
		if code := h.c.AB(context.Background(), "kb1", "m", "English"); code != 1 ||
			!strings.HasPrefix(h.stderr.String(), "fork-abstain: abstain_model_endpoint: ") {
			t.Fatalf("%s: exit %d: %q", name, code, h.stderr.String())
		}
		if len(h.sidecar.abs) != 0 || h.unlocked(t) == false {
			t.Fatalf("%s: spawned or lock kept", name)
		}
		if _, err := os.Stat(filepath.Join(h.dir, "kb1.abtest.json")); !errors.Is(err, os.ErrNotExist) {
			t.Fatalf("%s: S5 written", name)
		}
	}
	// Listed cloud endpoint: admitted, the key checked.
	h := newHarness(t)
	h.c.ChatMode, h.c.Endpoints = "cloud", []string{"api.example.com:443"}
	keyChecked := false
	h.c.ChatKey = func() error { keyChecked = true; return nil }
	h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
	if code := h.c.AB(context.Background(), "kb1", "m", "English"); code != 0 || !keyChecked {
		t.Fatalf("cloud listed: exit %d, key %v: %s", code, keyChecked, h.stderr.String())
	}
}

// AB-6a, AB-6c, AB-6d (Decision 12): a model that strips to empty sends no
// slot and resolves nothing; a refused model sends vlm_unresolvable; both
// write S5. A store read error fails the command with no spawn and no S5.
func TestABModelResolution(t *testing.T) {
	for _, model := range []string{"", "  "} {
		h := newHarness(t)
		h.sidecar.laneOff = true
		h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
		if code := h.c.AB(context.Background(), "kb1", model, "English"); code != 0 || h.models.calls != 0 {
			t.Fatalf("%q: exit %d, %d resolutions: %s", model, code, h.models.calls, h.stderr.String())
		}
		if r := h.sidecar.abs[0]; r.VLMModelConfig != nil || r.VLMUnresolvable || r.ModelID != model {
			t.Fatalf("%q: request %+v", model, r)
		}
	}
	h := newHarness(t)
	h.models.err = fmt.Errorf("legacy id: %w", forkrun.ErrVLMModelRefused)
	h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
	if code := h.c.AB(context.Background(), "kb1", "legacy", "English"); code != 0 {
		t.Fatal(h.stderr.String())
	}
	if r := h.sidecar.abs[0]; r.VLMModelConfig != nil || !r.VLMUnresolvable {
		t.Fatalf("refused: request %+v", r)
	}
	if _, err := os.Stat(filepath.Join(h.dir, "kb1.abtest.json")); err != nil {
		t.Fatal("refused: no S5")
	}
	h = newHarness(t)
	h.models.err = errors.New("connection refused")
	h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
	if code := h.c.AB(context.Background(), "kb1", "m", "English"); code != 1 || !strings.HasPrefix(h.stderr.String(), "fork-abstain: model: ") ||
		len(h.sidecar.abs) != 0 {
		t.Fatalf("read error: exit %d %q", code, h.stderr.String())
	}
}

// AB-8, AB-12, AB-13: only str labels merge and split are sent (both records
// of a duplicate str key); none → the hint on stdout, exit 1, no spawn, no
// S5; an int candidate_key → abstain_record, no spawn.
func TestABLabelledRecords(t *testing.T) {
	h := newHarness(t)
	h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`), labelled(`"k2"`, `"split"`), labelled(`"k3"`, `"unsure"`),
		labelled(`"k4"`, `null`), labelled(`"k5"`, `"Merge"`), labelled(`"k6"`, `1`), labelled(`"k1"`, `"split"`)))
	if code := h.c.AB(context.Background(), "kb1", "", "English"); code != 0 {
		t.Fatal(h.stderr.String())
	}
	var keys []string
	for _, r := range h.sidecar.abs[0].Records {
		k, _ := r.Get("candidate_key")
		keys = append(keys, k.(string))
	}
	if fmt.Sprint(keys) != "[k1 k2 k1]" {
		t.Fatalf("sent %v", keys)
	}
	h = newHarness(t)
	h.writeS4(t, labelledS4(labelled(`"k3"`, `"unsure"`)))
	if code := h.c.AB(context.Background(), "kb1", "m", "English"); code != 1 || len(h.sidecar.abs) != 0 ||
		h.stdout.String() != "No labelled abstain candidates for kb1 — run ragflow_server --fork-abstain=export and label them first.\n" {
		t.Fatalf("none: exit %d %q", code, h.stdout.String())
	}
	if _, err := os.Stat(filepath.Join(h.dir, "kb1.abtest.json")); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("none: S5 written")
	}
	h = newHarness(t)
	h.writeS4(t, labelledS4(labelled(`1`, `"merge"`)))
	if code := h.c.AB(context.Background(), "kb1", "m", "English"); code != 1 || h.stderr.String() != "fork-abstain: abstain_record: 1\n" ||
		len(h.sidecar.abs) != 0 {
		t.Fatalf("int key: exit %d %q", code, h.stderr.String())
	}
}

// AB-9: the lock held → abstain_busy before any read.
func TestABLockHeld(t *testing.T) {
	h := newHarness(t)
	h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
	release, err := h.store.TryLockArtifact("kb1")
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	if code := h.c.AB(context.Background(), "kb1", "m", "English"); code != 1 ||
		!strings.HasPrefix(h.stderr.String(), "fork-abstain: abstain_busy: ") {
		t.Fatalf("exit %d %q", code, h.stderr.String())
	}
	if got := strings.Join(h.events, ","); got != "kb,lock" {
		t.Fatalf("events %s", got)
	}
}

// Decision 10, D21: the admitted keys are the labelled records' crop ids
// split on the first hyphen, in the dataset's bucket and inventory, once each,
// in the records' order (an inventory row of another bucket is not admitted).
func TestABObjectKeys(t *testing.T) {
	h := newHarness(t)
	h.reads.inventory = [][2]string{{"kb1", "crop-a"}, {"kb1", "crop-b"}, {"kb1", "x-y-z"}, {"kb2", "crop-a"}}
	h.writeS4(t, labelledS4(
		`{"candidate_key": "k1", "canonical": {"member_ids": ["a", "b", "c", "d", "e", "f", "g"]}, "crop_member_ids": ["b", "a", "c", "d", "e", "f", "g"], "label": "merge", `+
			`"crop_img_ids": ["kb1-crop-b", "kb2-crop-a", "kb1-crop-a", "kb1-missing", "nohyphen", "", "kb1-x-y-z"]}`,
		`{"candidate_key": "k2", "canonical": {"member_ids": ["a"]}, "crop_member_ids": ["a"], "label": "split", "crop_img_ids": ["kb1-crop-b", 5]}`))
	if code := h.c.AB(context.Background(), "kb1", "", "English"); code != 0 {
		t.Fatal(h.stderr.String())
	}
	if got := fmt.Sprint(h.sidecar.abs[0].ObjectKeys); got != "[[kb1 crop-b] [kb1 crop-a] [kb1 x-y-z]]" {
		t.Fatalf("keys %s", got)
	}
}

// AB-4f, AB-14 (runner half): a backend note is logged and S5 is written; a
// call error (an invalid result) fails the command with no S5.
func TestABCallOutcomes(t *testing.T) {
	g := loadCommandGoldens(t)
	h := newHarness(t)
	h.sidecar.call = &forkrun.AbstainCall{Backend: "objects/exists: 502", Result: &visioncanonical.AbstainResult{
		Decisions: load(t, `{"k1": "no_crop"}`).(*pyvalue.Dict), ABResult: load(t, g.ABResult).(*pyvalue.Dict)}}
	h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
	if code := h.c.AB(context.Background(), "kb1", "", "English"); code != 0 {
		t.Fatal(h.stderr.String())
	}
	h = newHarness(t)
	h.sidecar.call = &forkrun.AbstainCall{Err: visioncanonical.ErrResult}
	h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
	if code := h.c.AB(context.Background(), "kb1", "", "English"); code != 1 || !strings.HasPrefix(h.stderr.String(), "fork-abstain: sidecar: ") {
		t.Fatalf("exit %d %q", code, h.stderr.String())
	}
	if _, err := os.Stat(filepath.Join(h.dir, "kb1.abtest.json")); !errors.Is(err, os.ErrNotExist) || !h.unlocked(t) {
		t.Fatal("S5 written or lock kept")
	}
}

// An ab_result the stdout cannot be built from (no p1_vlm, no deltas) fails
// with ab_result before the write: the prior S5 bytes are unchanged, nothing
// is printed and the lock is released.
func TestABMalformedResultKeepsS5(t *testing.T) {
	for _, abResult := range []string{`{"deltas": {}}`, `{"p1_vlm": {"n": 1, "false_merge_rate": 0, "false_split_rate": 0, ` +
		`"correct_merge_rate": 0, "coverage": 0}}`} {
		h := newHarness(t)
		h.sidecar.abResult = abResult
		h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
		prior := []byte(`{"prior": "S5"}`)
		if err := os.WriteFile(filepath.Join(h.dir, "kb1.abtest.json"), prior, 0o644); err != nil {
			t.Fatal(err)
		}
		if code := h.c.AB(context.Background(), "kb1", "", "English"); code != 1 ||
			!strings.HasPrefix(h.stderr.String(), "fork-abstain: ab_result: ") || h.stdout.String() != "" {
			t.Fatalf("%s: exit %d %q %q", abResult, code, h.stderr.String(), h.stdout.String())
		}
		data, err := os.ReadFile(filepath.Join(h.dir, "kb1.abtest.json"))
		if err != nil || !bytes.Equal(data, prior) || !h.unlocked(t) {
			t.Fatalf("%s: S5 %s (%v) or lock kept", abResult, data, err)
		}
		if got := strings.Join(h.events, ","); got != "kb,lock,read,call ab,unlock" {
			t.Fatalf("%s: events %s", abResult, got)
		}
	}
}

// TestABStubBaseHasNoIdentifierBound pins review_t1_fix_sol N1: the abstain
// lane's readers (validAbstainSlot, _read_vlm_slot) apply no length or
// whitespace rule to api_base, so resolveModel admits the shared golden's long
// stub base ("ab long api_base", 322 bytes) and its trailing-space base, and the
// request carries them unchanged.
func TestABStubBaseHasNoIdentifierBound(t *testing.T) {
	raw, err := os.ReadFile("../../../vision_sidecar/testdata/abstain_frames.json")
	if err != nil {
		t.Fatal(err)
	}
	var frames struct {
		Accepted []struct {
			Name    string `json:"name"`
			Request string `json:"request"`
		} `json:"accepted"`
	}
	if err := json.Unmarshal(raw, &frames); err != nil {
		t.Fatal(err)
	}
	bases := map[string]string{}
	for _, c := range frames.Accepted {
		if c.Name != "ab long api_base" && c.Name != "ab api_base trailing space" {
			continue
		}
		var request struct {
			VLM struct {
				APIBase string `json:"api_base"`
			} `json:"vlm_model_config"`
		}
		if err := json.Unmarshal([]byte(c.Request), &request); err != nil {
			t.Fatal(err)
		}
		bases[c.Name] = request.VLM.APIBase
	}
	if len(bases) != 2 || len(bases["ab long api_base"]) <= 255 {
		t.Fatalf("golden bases %v", bases)
	}
	for name, base := range bases {
		h := newHarness(t)
		h.c.ChatStubURL = base
		h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
		if code := h.c.AB(context.Background(), "kb1", "m", "English"); code != 0 {
			t.Fatalf("%s: exit %d: %s", name, code, h.stderr.String())
		}
		if r := h.sidecar.abs[0]; r.VLMModelConfig == nil || r.VLMModelConfig.APIBase != base {
			t.Fatalf("%s: request slot %+v", name, r.VLMModelConfig)
		}
	}
}

// TestABSlotRule pins the abstain lane's share of P-PARSERS T2 U10 (pins EP4,
// EP5) in cloud mode, where the resolved base is checked: a profile or runtime
// name over 512 characters fails the model step before any request is built;
// a base the sidecar's endpoint rule refuses (a bracket in the userinfo) fails
// it too; a base with an embedded tab is the same endpoint as without it, and a
// base over the ingestion readers' 255-byte bound is admitted (the abstain
// reader has no identifier bound).
func TestABSlotRule(t *testing.T) {
	long := func(n int) *string { s := strings.Repeat("é", n); return &s }
	for name, c := range map[string]struct {
		edit func(*visioncanonical.ChatModelConfig)
		ok   bool
	}{
		"profile 512":      {func(m *visioncanonical.ChatModelConfig) { m.Profile = long(512) }, true},
		"profile 513":      {func(m *visioncanonical.ChatModelConfig) { m.Profile = long(513) }, false},
		"runtime name 512": {func(m *visioncanonical.ChatModelConfig) { m.RuntimeModelName = long(512) }, true},
		"runtime name 513": {func(m *visioncanonical.ChatModelConfig) { m.RuntimeModelName = long(513) }, false},
		"bracket base":     {func(m *visioncanonical.ChatModelConfig) { m.APIBase = "https://a[@api.example.com:443/v1" }, false},
		"tab in base":      {func(m *visioncanonical.ChatModelConfig) { m.APIBase = "https://api.exa\tmple.com/v1" }, true},
		"long base": {func(m *visioncanonical.ChatModelConfig) {
			m.APIBase = "https://api.example.com/" + strings.Repeat("v", 300)
		}, true},
	} {
		h := newHarness(t)
		h.c.ChatMode, h.c.Endpoints = "cloud", []string{"api.example.com:443"}
		c.edit(&h.models.slot)
		h.writeS4(t, labelledS4(labelled(`"k1"`, `"merge"`)))
		code := h.c.AB(context.Background(), "kb1", "m", "English")
		if c.ok {
			if code != 0 || len(h.sidecar.abs) != 1 {
				t.Errorf("%s: exit %d: %s", name, code, h.stderr.String())
			}
			continue
		}
		if code != 1 || !strings.HasPrefix(h.stderr.String(), "fork-abstain: model: ") || len(h.sidecar.abs) != 0 {
			t.Errorf("%s: exit %d %q; want the model step's refusal, no spawn", name, code, h.stderr.String())
		}
	}
}

// TestExportAttemptCarriesTheDatasetsVisionGeneration pins P15 (P-RC267 U3
// G1): the export's attempt carries the vision generation of the dataset row
// readKB read, which its dry run's vision read names.
func TestExportAttemptCarriesTheDatasetsVisionGeneration(t *testing.T) {
	h := newHarness(t)
	h.reads.visionGeneration = 4
	h.reads.done = []string{"doc1"}
	if code := h.c.Export(context.Background(), "kb1", nil); code != 0 {
		t.Fatal(h.stderr.String())
	}
	if len(h.sidecar.attempts) != 1 || h.sidecar.attempts[0].VisionGeneration != 4 {
		t.Fatalf("attempts %+v; want one at vision generation 4", h.sidecar.attempts)
	}
}
