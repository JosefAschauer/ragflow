package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"reflect"
	"strings"
	"sync"
	"testing"
	"time"

	"go.uber.org/zap"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/common"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/utility"
	"ragflow/internal/visioncanonical"
)

// recordedDocling is the canonical result the real sidecar returned for the
// outline PDF through Docling (Gate A, isolated container), validated against
// the expectation it was recorded under.
func recordedDocling(t *testing.T) *visioncanonical.Result {
	t.Helper()
	raw, err := os.ReadFile("testdata/fork_canonical_docling_outline.json")
	if err != nil {
		t.Fatal(err)
	}
	result, err := visioncanonical.ValidateResult(raw, visioncanonical.Expected{
		RequestID:     "pin-docling_outline",
		Scope:         visioncanonical.Scope{TenantID: "trial-tenant", KBID: "trial-kb", DocID: "docling_outline", Generation: "pin"},
		SourceSHA256:  "a6ddce95158f9da3fc86e7d69646c686ed38569fd3bbcd6b2df21b2495adb68d",
		Provenance:    visioncanonical.Provenance{ForkCommit: "2d3c63ea42b5af9d77ff2f73c1a30854a5b4ffae", ManifestSHA256: "e7050632f5620965066563704023567804ed6ee5788dc5b3bf21d33b3bf8ca12"},
		FreshDocument: true,
	}, visioncanonical.Limits{MaxRequestBytes: 1 << 24, MaxResultBytes: 1 << 26, MaxSourceBytes: 1 << 24,
		MaxObjectBytes: 1 << 25, MaxTotalObjectBytes: 1 << 25, MaxChunks: 10000, MaxObjects: 2048,
		MaxIdentifierBytes: 255, MaxJSONDepth: 64, MaxNumberBytes: 4300, MaxStderrBytes: 4096, Timeout: time.Minute})
	if err != nil {
		t.Fatalf("validate recorded result: %v", err)
	}
	return result
}

type fakeSidecar struct {
	// mu makes the fake safe for a run whose canonical calls run ahead.
	mu        sync.Mutex
	plan      *visioncanonical.PlanResult
	canonical *visioncanonical.Result
	planned   int
	planCalls []visioncanonical.PlanRequest
	canonCall []map[string]any
	// canonRequests are the canonical requests' bytes, in call order.
	canonRequests [][]byte
	indexed       []IndexAttempt
	requests      []visioncanonical.IndexRequest
	indexErr      error
	// canonicalErr fails every canonical call after its request check.
	canonicalErr error
	// cacheErrors and cacheRefusals are what a range with a chat model reports.
	cacheErrors   int64
	cacheRefusals map[string]int
	// tocRanges lists the indexes of the ranges whose TOC chunk the fork inserted
	// (the result carries the toc and credit fields, +1 chunk, 0 tokens).
	tocRanges map[int]bool
	// regionSkips is what a vision range with chunks reports (zero counts when nil).
	regionSkips *visioncanonical.RegionSkips
	// admission is what Run checks before the purge and wakes when it
	// returns; the fake's own calls take nothing (ProcessSidecar's do).
	admission *ChildAdmission
}

func (f *fakeSidecar) ChildAdmission() *ChildAdmission { return f.admission }

func (f *fakeSidecar) Plan(_ context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.planned++
	f.planCalls = append(f.planCalls, request)
	return f.plan, nil
}

func (f *fakeSidecar) Canonical(_ context.Context, request []byte, expected visioncanonical.Expected, _ string) (*visioncanonical.Result, error) {
	var r struct {
		Task map[string]any `json:"task"`
	}
	if err := json.Unmarshal(request, &r); err != nil {
		return nil, err
	}
	// The real boundary check of the request and its trusted expectation.
	if _, err := visioncanonical.ValidateRequest(request, expected, testLimits()); err != nil {
		return nil, fmt.Errorf("canonical request: %w", err)
	}
	if expected.Scope.Generation != "log-1" || !expected.FreshDocument {
		return nil, fmt.Errorf("unexpected expectation %+v", expected)
	}
	f.mu.Lock()
	defer f.mu.Unlock()
	f.canonCall = append(f.canonCall, r.Task)
	f.canonRequests = append(f.canonRequests, append([]byte(nil), request...))
	if f.canonicalErr != nil {
		return nil, f.canonicalErr
	}
	return f.canonical, nil
}

func (f *fakeSidecar) Index(_ context.Context, request visioncanonical.IndexRequest, attempt IndexAttempt) (*visioncanonical.IndexResult, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	if f.indexErr != nil {
		return nil, f.indexErr
	}
	// The gateway asks for the status when the fork's insert starts.
	if attempt.Status != nil {
		status, err := attempt.Status(context.Background())
		if err != nil {
			return nil, err
		}
		attempt.DocEnabled = status == "1"
	}
	f.indexed = append(f.indexed, attempt)
	f.requests = append(f.requests, request)
	n := int64(len(request.Chunks))
	result := &visioncanonical.IndexResult{ChunkCount: n, TokenCount: 4 * n, VectorSize: 2048,
		Accounting: visioncanonical.IndexAccounting{TokenCount: 4 * n, ChunkCount: n}}
	if request.VisionModelConfig != nil && n > 0 {
		skips := visioncanonical.RegionSkips{}
		if f.regionSkips != nil {
			skips = *f.regionSkips
		}
		result.VisionRegionSkips = &skips
	}
	if request.ChatModelConfig != nil {
		errs := f.cacheErrors
		result.CacheErrors, result.CacheRefusals = &errs, f.cacheRefusals
		if f.tocRanges[len(f.requests)-1] {
			result.TOC = &visioncanonical.IndexTOC{ID: "0123456789abcdef", ChunkNum: 1}
			result.Credit = map[string]visioncanonical.CreditTotals{"toc": {ChunkNum: 1}}
		}
	}
	return result, nil
}

type fakeStore struct {
	// mu makes the fake safe for a run whose canonical calls run ahead.
	mu        sync.Mutex
	statuses  []string // per DocumentStatus call; "1" when exhausted
	profile   *entity.ForkDatasetProfile
	prior     []*entity.Task
	purgeOpen bool // the document has a purge-open row (PurgeOpen)
	ledger    []*entity.Task
	completed []string
	events    []string
	recordErr error
	objects   map[string][]byte
	settings  map[string]string // recorded vision settings by dataset
	recorded  []map[string]string
	docConfig *entity.ForkDocumentConfig
	// order records the ledger write and (through orderedPurger) the purge.
	order []string
	// generations are the settings generations SettingsGeneration answers in
	// turn (the profile's when exhausted); generationReads counts the calls.
	generations     []int64
	generationReads int
	// inventory is the document's object inventory (ObjectInventory).
	inventory [][2]string
	// defaults are the tenant's default models (TenantDefaults).
	defaults entity.UserTenant
}

// noSettingsChange is an index attempt's settings fence for tests that do
// not exercise it: generation 0, the zero attempt's.
func noSettingsChange(context.Context) (int64, error) { return 0, nil }

func (s *fakeStore) Profile(context.Context, string) (*entity.ForkDatasetProfile, error) {
	return s.profile, nil
}
func (s *fakeStore) DocumentConfig(context.Context, string) (*entity.ForkDocumentConfig, error) {
	return s.docConfig, nil
}
func (s *fakeStore) TenantDefaults(context.Context, string) (*entity.UserTenant, error) {
	defaults := s.defaults
	return &defaults, nil
}
func (s *fakeStore) Ledger(context.Context, string) ([]*entity.Task, error) { return s.prior, nil }
func (s *fakeStore) PurgeOpen(context.Context, string) (bool, error)        { return s.purgeOpen, nil }
func (s *fakeStore) CreateLedger(_ context.Context, rows []*entity.Task) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.ledger = append(s.ledger, rows...)
	s.order = append(s.order, "ledger")
	return nil
}
func (s *fakeStore) CompleteRange(_ context.Context, id string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.completed = append(s.completed, id)
	return nil
}
func (s *fakeStore) RecordObject(_ context.Context, _, _, _, bucket, key string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.recordErr != nil {
		return s.recordErr
	}
	s.events = append(s.events, "record "+bucket+"/"+key)
	return nil
}
func (s *fakeStore) PutObject(_ context.Context, bucket, key string, _ []byte) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.events = append(s.events, "put "+bucket+"/"+key)
	return nil
}
func (s *fakeStore) GetObject(_ context.Context, bucket, key string) ([]byte, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if data, ok := s.objects[bucket+"/"+key]; ok {
		return data, nil
	}
	return nil, fmt.Errorf("no object %s/%s", bucket, key)
}
func (s *fakeStore) VisionSettings(_ context.Context, kbID string) (map[string]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if kbID != "trial-kb" {
		return nil, fmt.Errorf("unexpected dataset %s", kbID)
	}
	return s.settings, nil
}
func (s *fakeStore) RecordVisionSettings(_ context.Context, kbID string, snapshot map[string]string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	if kbID != "trial-kb" {
		return fmt.Errorf("unexpected dataset %s", kbID)
	}
	s.settings = snapshot
	s.recorded = append(s.recorded, snapshot)
	return nil
}
func (s *fakeStore) SettingsGeneration(_ context.Context, kbID string) (int64, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if kbID != "trial-kb" {
		return 0, fmt.Errorf("unexpected dataset %s", kbID)
	}
	s.generationReads++
	if len(s.generations) > 0 {
		g := s.generations[0]
		s.generations = s.generations[1:]
		return g, nil
	}
	if s.profile == nil {
		return 0, nil
	}
	return s.profile.SettingsGeneration, nil
}
func (s *fakeStore) DocumentStatus(context.Context, string) (string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if len(s.statuses) == 0 {
		return "1", nil
	}
	status := s.statuses[0]
	s.statuses = s.statuses[1:]
	return status, nil
}
func (s *fakeStore) ObjectInventory(context.Context, string) ([][2]string, error) {
	return s.inventory, nil
}
func (s *fakeStore) ObjectExists(_ context.Context, bucket, key string) (bool, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	_, ok := s.objects[bucket+"/"+key]
	return ok, nil
}
func (s *fakeStore) SourceBytes(context.Context, *entity.Document) ([]byte, error) {
	return []byte("%PDF-fixture"), nil
}

type fakePurger struct{ calls int }

func (p *fakePurger) PurgeDocument(context.Context, string, string, string) error {
	p.calls++
	return nil
}

type fakeModels struct {
	visionErr    error
	vision       *visioncanonical.VisionModelConfig
	asked        []string
	chatErr      error
	chat         *visioncanonical.ChatModelConfig
	chatAsked    []string
	embeddingErr error
	embedAsked   int
	vlmErr       error
	vlm          *visioncanonical.ChatModelConfig
	vlmAsked     []string
	imageErr     error
	image        *visioncanonical.ChatModelConfig
	imageAsked   []string
}

// ImageDefaultConfig records each ask as tenant|id|name and answers imageErr, image, or
// an OpenRouter model whose ref is the name.
func (m *fakeModels) ImageDefaultConfig(_ context.Context, tenantID string, tenantModelID *string, name string) (visioncanonical.ChatModelConfig, error) {
	id := ""
	if tenantModelID != nil {
		id = *tenantModelID
	}
	m.imageAsked = append(m.imageAsked, tenantID+"|"+id+"|"+name)
	if m.imageErr != nil {
		return visioncanonical.ChatModelConfig{}, m.imageErr
	}
	if m.image != nil {
		return *m.image, nil
	}
	runtime := "image-model"
	return visioncanonical.ChatModelConfig{Ref: name, LLMFactory: "OpenRouter", LLMName: "image-model", ModelType: visioncanonical.ImageModelType,
		APIBase: "https://image.cloud.example/v1", MaxTokens: 8192, RuntimeModelName: &runtime}, nil
}

func (m *fakeModels) Image2TextConfig(_ context.Context, tenantID, id string) (visioncanonical.ChatModelConfig, error) {
	m.vlmAsked = append(m.vlmAsked, tenantID+"|"+id)
	if m.vlmErr != nil {
		return visioncanonical.ChatModelConfig{}, m.vlmErr
	}
	if m.vlm != nil {
		return *m.vlm, nil
	}
	return visioncanonical.ChatModelConfig{Ref: id, LLMFactory: "OpenRouter", LLMName: "vlm-model", ModelType: visioncanonical.VLMModelType,
		APIBase: "https://api.cloud.example/v1", MaxTokens: 8192}, nil
}

func (m *fakeModels) ChatConfig(_ context.Context, tenantID, ref string) (visioncanonical.ChatModelConfig, error) {
	m.chatAsked = append(m.chatAsked, tenantID+"|"+ref)
	if m.chatErr != nil {
		return visioncanonical.ChatModelConfig{}, m.chatErr
	}
	if m.chat != nil {
		return *m.chat, nil
	}
	runtime := "chat-model"
	return visioncanonical.ChatModelConfig{Ref: ref, LLMFactory: "OpenAI-API-Compatible", LLMName: "chat-model", ModelType: visioncanonical.ChatModelType,
		APIBase: "https://api.cloud.example/v1", MaxTokens: 16384, RuntimeModelName: &runtime}, nil
}

func (m *fakeModels) VisionConfig(_ context.Context, tenantID, ref string) (visioncanonical.VisionModelConfig, error) {
	m.asked = append(m.asked, tenantID+"|"+ref)
	if m.visionErr != nil {
		return visioncanonical.VisionModelConfig{}, m.visionErr
	}
	if m.vision != nil {
		return *m.vision, nil
	}
	profile := "p"
	return visioncanonical.VisionModelConfig{Ref: ref, LLMFactory: "HuggingFace", LLMName: "jina", ModelType: visioncanonical.VisionModelType,
		APIBase: "http://egress:1", MaxTokens: 8192, Profile: &profile}, nil
}

func (m *fakeModels) EmbeddingConfig(context.Context, string, string) (visioncanonical.IndexModelConfig, error) {
	m.embedAsked++
	if m.embeddingErr != nil {
		return visioncanonical.IndexModelConfig{}, m.embeddingErr
	}
	return visioncanonical.IndexModelConfig{LLMFactory: "HuggingFace", LLMName: "m", ModelType: "embedding", APIBase: "http://egress:1", MaxTokens: 1}, nil
}

func testLimits() visioncanonical.Limits {
	return visioncanonical.Limits{MaxRequestBytes: 1 << 24, MaxResultBytes: 1 << 26, MaxSourceBytes: 1 << 24,
		MaxObjectBytes: 1 << 25, MaxTotalObjectBytes: 1 << 25, MaxChunks: 10000, MaxObjects: 2048,
		MaxIdentifierBytes: 255, MaxJSONDepth: 64, MaxNumberBytes: 4300, MaxStderrBytes: 4096, Timeout: time.Minute}
}

func testInput() Input {
	log, name, status := "log-1", "outline-fixture.pdf", "1"
	return Input{
		Task:     &entity.IngestionTask{ID: "task-1", DocumentID: "docling_outline", PipelineLogID: &log},
		Doc:      &entity.Document{ID: "docling_outline", KbID: "trial-kb", Name: &name, Type: "pdf", ParserID: "naive", Status: &status, Size: int64(len("%PDF-fixture"))},
		KB:       &entity.Knowledgebase{ID: "trial-kb", TenantID: "trial-tenant", EmbdID: "embd"},
		Tenant:   &entity.Tenant{ID: "trial-tenant"},
		Defaults: &entity.UserTenant{TenantID: "trial-tenant"},
	}
}

// productionTextSparse is fork_sidecar.qdrant_text_sparse's default
// (production's triple), the value the real runner sends.
var productionTextSparse = worker.QdrantSettings{SparseModel: "token", SparseVocabSize: 1 << 32, TextIndexTokenizer: "multilingual"}

// testRunner is a runner at the current vendor's provenance
// (vision_sidecar/manifest.json source_head and sha256); its fake sidecar
// returns the recorded result without checking it.
func testRunner(sidecar *fakeSidecar, store *fakeStore, purger *fakePurger) *Runner {
	if sidecar.admission == nil {
		sidecar.admission = permissiveAdmission()
	}
	return &Runner{Sidecar: sidecar, Store: store, Purger: purger, Models: &fakeModels{}, EmbeddingBatchSize: 16, DocBulkSize: 4,
		QdrantTextSparse: productionTextSparse,
		Provenance: visioncanonical.Provenance{ForkCommit: "d0cfeec3800d8eb0a584a7ab3424deb4bb0b8ccb",
			ManifestSHA256: "2b505a549674094e20db97bb4ec00ffaba81f13536f845b49f5be3ea7946a8a6"}}
}

func twoRanges() *visioncanonical.PlanResult {
	return &visioncanonical.PlanResult{QueueSuffix: "common", Refused: []string{}, Ranges: []visioncanonical.PlanRange{
		{FromPage: 0, ToPage: 12, Digest: "0123456789abcdef"}, {FromPage: 12, ToPage: 20, Digest: "fedcba9876543210"}}}
}

// TestRunnerIndexesEachRangeAndFoldsMetadata pins L20/L21: one ledger row per
// fork range, ranges in order with the range's pages in the fork task, every
// object inventoried before it is stored, accounting summed, outline folded.
func TestRunnerIndexesEachRangeAndFoldsMetadata(t *testing.T) {
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}}
	out, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), testInput(), nil)
	if err != nil {
		t.Fatal(err)
	}
	if len(store.ledger) != 2 || store.ledger[0].ID == store.ledger[1].ID || store.ledger[1].FromPage != 12 {
		t.Fatalf("ledger = %+v", store.ledger)
	}
	if !reflect.DeepEqual(store.completed, []string{store.ledger[0].ID, store.ledger[1].ID}) {
		t.Fatalf("completed = %v", store.completed)
	}
	for i, task := range sidecar.canonCall {
		if task["id"] != store.ledger[i].ID || fmt.Sprint(task["from_page"]) != fmt.Sprint(store.ledger[i].FromPage) || task["generation"] != "log-1" {
			t.Fatalf("canonical task %d = %v", i, task)
		}
	}
	for i := 0; i < len(store.events); i += 2 {
		if store.events[i][:7] != "record " || store.events[i+1] != "put "+store.events[i][7:] {
			t.Fatalf("object %d not inventoried before it was stored: %v", i/2, store.events[i:i+2])
		}
	}
	if len(sidecar.indexed) != 2 || sidecar.indexed[0].TaskID != store.ledger[0].ID || !sidecar.indexed[0].DocEnabled {
		t.Fatalf("index attempts = %+v", sidecar.indexed)
	}
	if out.ChunkCount != 12 || out.TokenCount != 48 {
		t.Fatalf("accounting = %+v, want 12 chunks and 48 tokens over two ranges", out)
	}
	outline, ok := out.Metadata["outline"].([]any)
	if !ok || len(outline) != 3 {
		t.Fatalf("folded outline = %#v", out.Metadata["outline"])
	}
}

func TestRunnerFailsClosedOnRefusedStage(t *testing.T) {
	plan := twoRanges()
	plan.Refused = []string{"vision", "toc"}
	sidecar := &fakeSidecar{plan: plan}
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}}
	_, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), testInput(), nil)
	if !errors.Is(err, ErrNotAdmitted) || err.Error() != "fork profile: stage not admitted: vision, toc" {
		t.Fatalf("err = %v", err)
	}
	if len(store.ledger) != 0 || len(sidecar.canonCall) != 0 {
		t.Fatal("a refused document must not start a range")
	}
}

// A source the fork plans no task for ends as the fork ends it (invariant 170):
// the run fails with the fork's "Nothing to parse" message, writes no ledger
// row, calls neither canonical nor index, and a prior run is purged after the
// plan and before that end, as the fork deletes and then fails in queue_tasks
// (L20, L32); the document's counts are already zero (the fork resets them to
// 0 and 0).
func TestRunnerFailsWithTheForksMessageWhenItPlansNoTask(t *testing.T) {
	const forkMessage = "Nothing to parse: the document has no readable pages or rows in the configured range."
	for name, prior := range map[string][]*entity.Task{"first run": nil, "rerun": {{ID: "old-range"}}} {
		t.Run(name, func(t *testing.T) {
			plan := twoRanges()
			plan.Ranges = []visioncanonical.PlanRange{}
			sidecar := &fakeSidecar{plan: plan}
			store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}, prior: prior}
			purger := &fakePurger{}
			_, err := testRunner(sidecar, store, purger).Run(context.Background(), testInput(), nil)
			if !errors.Is(err, ErrNothingToParse) || err.Error() != forkMessage {
				t.Fatalf("err = %v, want exactly the fork's message %q", err, forkMessage)
			}
			if len(store.ledger) != 0 || len(sidecar.canonCall) != 0 || len(sidecar.indexed) != 0 {
				t.Fatalf("a document with no task must write no ledger and run no range: %v %v %v", store.ledger, sidecar.canonCall, sidecar.indexed)
			}
			if want := len(prior); purger.calls != want {
				t.Fatalf("purges = %d, want %d (a prior run is purged before the zero-range end)", purger.calls, want)
			}
		})
	}
}

// TestRunnerReadsAvailabilityPerRange pins the fork's insert-time status read:
// a document disabled between ranges indexes its later ranges as disabled.
func TestRunnerReadsAvailabilityPerRange(t *testing.T) {
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}, statuses: []string{"1", "0"}}
	if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if !sidecar.indexed[0].DocEnabled || sidecar.indexed[1].DocEnabled {
		t.Fatalf("availability per range = %v, %v; want enabled then disabled", sidecar.indexed[0].DocEnabled, sidecar.indexed[1].DocEnabled)
	}
}

// Configured page ranges may overlap (queue_tasks emits [0,12] and [0,6]).
func TestLedgerIDsDistinguishOverlappingRanges(t *testing.T) {
	a := ledgerID("task", "log", 0, visioncanonical.PlanRange{FromPage: 0, ToPage: 12})
	b := ledgerID("task", "log", 1, visioncanonical.PlanRange{FromPage: 0, ToPage: 6})
	c := ledgerID("task", "log", 2, visioncanonical.PlanRange{FromPage: 0, ToPage: 12}) // same bounds as a
	if a == b || a == c || len(a) != 32 {
		t.Fatalf("ledger ids %q, %q, %q must differ and fit the 32-char task id", a, b, c)
	}
}

// The fork binds the dataset's tenant_embd_id first, then embd_id.
func TestEmbeddingIDPrefersTheBoundModel(t *testing.T) {
	bound := "tenant-model-1"
	if got := embeddingID(&entity.Knowledgebase{EmbdID: "m@i@p", TenantEmbdID: &bound}); got != bound {
		t.Fatalf("embedding id = %q, want the bound %q", got, bound)
	}
	empty := " "
	if got := embeddingID(&entity.Knowledgebase{EmbdID: "m@i@p", TenantEmbdID: &empty}); got != "m@i@p" {
		t.Fatalf("embedding id = %q, want embd_id when unbound", got)
	}
}

// TestFoldEqualsApplyingEachRangeInTurn pins L21 with deltas that differ: the
// fold applied once to the stored record equals the fork's per-range writes.
func TestFoldEqualsApplyingEachRangeInTurn(t *testing.T) {
	deltas := []map[string]any{
		{"title": "first", "outline": []any{map[string]any{"title": "A"}}, "tags": []any{"x"}},
		{"title": "second", "outline": []any{map[string]any{"title": "B"}}, "tags": []any{"y"}, "extra": "z"},
	}
	stored := func() map[string]any { return map[string]any{"author": "stored", "tags": []any{"s"}} }
	sequential := stored()
	for _, d := range deltas {
		target := map[string]any{}
		for k, v := range d {
			target[k] = v
		}
		sequential = utility.UpdateMetadataTo(target, sequential)
	}
	var fold map[string]any
	for _, d := range deltas {
		fold = foldMetadata(fold, d)
	}
	folded := utility.UpdateMetadataTo(fold, stored())
	if !reflect.DeepEqual(folded, sequential) {
		t.Fatalf("fold applied once = %#v\nper-range writes = %#v", folded, sequential)
	}
}

// orderedPurger records each purge into the store's order, beside its ledger
// write.
type orderedPurger struct{ store *fakeStore }

func (p orderedPurger) PurgeDocument(context.Context, string, string, string) error {
	p.store.order = append(p.store.order, "purge")
	return nil
}

func priorStore() *fakeStore {
	return &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1},
		prior: []*entity.Task{{ID: "old", DocID: "docling_outline"}}}
}

// TestRunnerPurgesAPriorRunOnlyAfterAdmission pins L20/L23/L32: a run purges a
// prior run's output only once its own plan admitted the document and the
// models resolved, and before it writes its own ledger; a refused plan or an
// unresolvable model leaves the prior output in place.
func TestRunnerPurgesAPriorRunOnlyAfterAdmission(t *testing.T) {
	refused := twoRanges()
	refused.Refused = []string{"raptor"}
	vision := twoRanges()
	vision.Vision = true
	vision.VisionSettings = &visioncanonical.VisionSettings{Quantization: "none", SparseMode: "off", RetrievalID: "jina@local@HuggingFace"}
	for name, tc := range map[string]struct {
		plan   *visioncanonical.PlanResult
		models *fakeModels
		want   error
	}{
		"refused plan": {refused, &fakeModels{}, ErrNotAdmitted},
		"vision model": {vision, &fakeModels{visionErr: errors.New("no such model")}, nil},
	} {
		t.Run(name, func(t *testing.T) {
			store := priorStore()
			runner := testRunner(&fakeSidecar{plan: tc.plan}, store, nil)
			runner.Purger, runner.Models = orderedPurger{store}, tc.models
			_, err := runner.Run(context.Background(), testInput(), nil)
			if err == nil || (tc.want != nil && !errors.Is(err, tc.want)) {
				t.Fatalf("err = %v, want a refusal", err)
			}
			if len(store.order) != 0 {
				t.Fatalf("order = %v; a refused run must neither purge the prior run nor write a ledger", store.order)
			}
		})
	}
	store := priorStore()
	runner := testRunner(&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}, store, nil)
	runner.Purger = orderedPurger{store}
	if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if fmt.Sprint(store.order) != "[purge ledger]" {
		t.Fatalf("order = %v, want the prior run purged once, before the new ledger", store.order)
	}
	fresh := &fakePurger{}
	store.prior = nil
	if _, err := testRunner(&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}, store, fresh).Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if fresh.calls != 0 {
		t.Fatal("a fresh document must not be purged")
	}
}

// TestRunnerFinishesAnOpenPurge pins VG design §8 row 4 (run half): a document
// with no ledger rows but a purge-open row is purged once, before the new
// ledger; with neither it is not purged.
func TestRunnerFinishesAnOpenPurge(t *testing.T) {
	for name, open := range map[string]bool{"purge-open row": true, "no purge-open row": false} {
		t.Run(name, func(t *testing.T) {
			store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}, purgeOpen: open}
			runner := testRunner(&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}, store, nil)
			runner.Purger = orderedPurger{store}
			if _, err := runner.Run(context.Background(), testInput(), nil); err != nil {
				t.Fatal(err)
			}
			want := "[ledger]"
			if open {
				want = "[purge ledger]"
			}
			if fmt.Sprint(store.order) != want {
				t.Fatalf("order = %v, want %s", store.order, want)
			}
		})
	}
}

// TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger pins that the embedding
// model resolves with the other models, before the prior run is purged and
// before the ledger is written.
func TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger(t *testing.T) {
	store := priorStore()
	runner := testRunner(&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}, store, nil)
	runner.Purger = orderedPurger{store}
	runner.Models = &fakeModels{embeddingErr: errors.New("embedding model embd has an API key; the fork sidecar takes none yet")}
	_, err := runner.Run(context.Background(), testInput(), nil)
	if err == nil || err.Error() != "fork profile: embedding model: embedding model embd has an API key; the fork sidecar takes none yet" {
		t.Fatalf("err = %v", err)
	}
	if len(store.order) != 0 || len(store.ledger) != 0 {
		t.Fatalf("order = %v, ledger = %v; want nothing purged or written", store.order, store.ledger)
	}
}

// TestRunnerRefusesACustomPipelineFirst pins L19's custom-pipeline refusal in
// the runner: before the profile, the plan and any purge, with the pipeline id
// trimmed as the task context resolves it.
func TestRunnerRefusesACustomPipelineFirst(t *testing.T) {
	store := priorStore()
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	runner := testRunner(sidecar, store, nil)
	runner.Purger = orderedPurger{store}
	in := testInput()
	pipeline := " canvas-1 "
	in.Doc.PipelineID = &pipeline
	_, err := runner.Run(context.Background(), in, nil)
	if !errors.Is(err, ErrNotAdmitted) || !strings.Contains(err.Error(), "custom pipelines are refused") {
		t.Fatalf("err = %v", err)
	}
	if sidecar.planned != 0 || len(store.order) != 0 {
		t.Fatalf("plans = %d, order = %v; want the refusal before the plan and any purge", sidecar.planned, store.order)
	}
	blank := "  "
	in.Doc.PipelineID = &blank
	if _, err := runner.Run(context.Background(), in, nil); err != nil {
		t.Fatalf("a blank pipeline id is no pipeline: %v", err)
	}
}

func TestRunnerStoresNoObjectItCouldNotInventory(t *testing.T) {
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}, recordErr: errors.New("db down")}
	_, err := testRunner(&fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}, store, &fakePurger{}).Run(context.Background(), testInput(), nil)
	if err == nil || len(store.events) != 0 {
		t.Fatalf("err = %v, events = %v; want failure before any put", err, store.events)
	}
}

func TestRunnerRefusesASourceOfAnotherSize(t *testing.T) {
	in := testInput()
	in.Doc.Size++
	store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}}
	sidecar := &fakeSidecar{plan: twoRanges()}
	if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), in, nil); err == nil || sidecar.planned != 0 {
		t.Fatalf("err = %v, plans = %d; want a size mismatch before planning", err, sidecar.planned)
	}
}

func TestRunnerRequiresProfileAndRunIdentity(t *testing.T) {
	in := testInput()
	in.Task.PipelineLogID = nil
	if _, err := testRunner(&fakeSidecar{}, &fakeStore{}, &fakePurger{}).Run(context.Background(), in, nil); err == nil {
		t.Fatal("a run without identity must fail")
	}
	if _, err := testRunner(&fakeSidecar{}, &fakeStore{}, &fakePurger{}).Run(context.Background(), testInput(), nil); err == nil {
		t.Fatal("a dataset without the fork profile must fail")
	}
}

// A naive dataset's documents are stored under the builtin pipeline id; the fork
// keys its naive-only stages (the TOC step) on its own id, so the plan request
// and every task dict carry the id the alias table maps from.
func TestForkSeesTheLegacyParserIDOfABuiltinAlias(t *testing.T) {
	for stored, want := range map[string]string{"general": "naive", "naive": "naive", "paper": "paper", "table": "table"} {
		sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
		store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}}
		in := testInput()
		in.Doc.ParserID = stored
		if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), in, nil); err != nil {
			t.Fatalf("%s: %v", stored, err)
		}
		if len(sidecar.planCalls) != 1 || len(sidecar.canonCall) == 0 {
			t.Fatalf("%s: plan calls %d, canonical calls %d", stored, len(sidecar.planCalls), len(sidecar.canonCall))
		}
		plan := sidecar.planCalls[0]
		var doc, chunking map[string]any
		if err := json.Unmarshal(plan.Doc, &doc); err != nil {
			t.Fatal(err)
		}
		if err := json.Unmarshal(plan.ChunkingConfig, &chunking); err != nil {
			t.Fatal(err)
		}
		if doc["parser_id"] != want || chunking["parser_id"] != want {
			t.Fatalf("%s: plan doc parser_id %v, chunking parser_id %v, want %s", stored, doc["parser_id"], chunking["parser_id"], want)
		}
		for i, task := range sidecar.canonCall {
			if task["parser_id"] != want {
				t.Fatalf("%s: task %d parser_id %v, want %s", stored, i, task["parser_id"], want)
			}
		}
		if in.Doc.ParserID != stored {
			t.Fatalf("the stored document id was rewritten: %s", in.Doc.ParserID)
		}
	}
}

// TestPlanAndRangeTasksCarryTheSameConfigs pins P2b P9: the plan request and
// every range's parse and index task embed the same document and dataset
// parser configs (PlanConfigs is read once), so the plan's vision decision and
// the chunker's derived epub_vision_indexes key come from one input. The two
// maps differ, so a swap or a second read is caught.
func TestPlanAndRangeTasksCarryTheSameConfigs(t *testing.T) {
	sidecar := &fakeSidecar{plan: twoRanges(), canonical: recordedDocling(t)}
	store := &fakeStore{
		profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1,
			ParserConfig: entity.JSONMap{"enable_vision_rag": true, "vision_adaptive_scope": true, "dataset_only": "kb"}},
		docConfig: &entity.ForkDocumentConfig{DocID: "docling_outline", KbID: "trial-kb",
			ParserConfig: entity.JSONMap{"vision_adaptive_scope": false, "document_only": "doc"}},
	}
	if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if len(sidecar.planCalls) != 1 || len(sidecar.canonCall) != 2 || len(sidecar.requests) != 2 {
		t.Fatalf("plan calls %d, canonical calls %d, index calls %d", len(sidecar.planCalls), len(sidecar.canonCall), len(sidecar.requests))
	}
	plan := sidecar.planCalls[0]
	var doc, chunking struct {
		ParserConfig map[string]any `json:"parser_config"`
	}
	var kb map[string]any
	for raw, into := range map[string]any{string(plan.Doc): &doc, string(plan.ChunkingConfig): &chunking, string(plan.KBParserConfig): &kb} {
		if err := json.Unmarshal([]byte(raw), into); err != nil {
			t.Fatal(err)
		}
	}
	if doc.ParserConfig["document_only"] != "doc" || kb["dataset_only"] != "kb" || !reflect.DeepEqual(doc.ParserConfig, chunking.ParserConfig) {
		t.Fatalf("plan configs: doc %v, chunking %v, kb %v", doc.ParserConfig, chunking.ParserConfig, kb)
	}
	tasks := append([]map[string]any{}, sidecar.canonCall...)
	for _, request := range sidecar.requests {
		var task map[string]any
		if err := json.Unmarshal(request.Task, &task); err != nil {
			t.Fatal(err)
		}
		tasks = append(tasks, task)
	}
	for i, task := range tasks {
		if !reflect.DeepEqual(task["parser_config"], doc.ParserConfig) || !reflect.DeepEqual(task["kb_parser_config"], kb) {
			t.Fatalf("task %d: parser_config %v, kb_parser_config %v; want the plan's %v and %v",
				i, task["parser_config"], task["kb_parser_config"], doc.ParserConfig, kb)
		}
	}
}

// TestRunnerReportsSkippedRegionImages pins P2b P10d: a vision range whose fork
// skipped region images it could not read says so in its index step and logs a
// warning with the counts; a range with none skipped adds nothing and logs
// nothing.
func TestRunnerReportsSkippedRegionImages(t *testing.T) {
	core, logs := observer.New(zap.WarnLevel)
	previous := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })
	indexSteps := func(progress *recordedProgress) []string {
		var out []string
		for _, step := range progress.steps {
			if strings.HasPrefix(step, "index ") {
				out = append(out, step)
			}
		}
		return out
	}

	sidecar := &fakeSidecar{plan: visionPlan(), canonical: recordedDocling(t),
		regionSkips: &visioncanonical.RegionSkips{Candidates: 3, Skipped: 1, SkippedWithoutText: 1}}
	runner := testRunner(sidecar, visionStore(), &fakePurger{})
	progress := &recordedProgress{}
	if _, err := runner.Run(context.Background(), testInput(), progress); err != nil {
		t.Fatal(err)
	}
	steps := indexSteps(progress)
	if len(steps) != 2 {
		t.Fatalf("index steps = %v", progress.steps)
	}
	for _, step := range steps {
		if !strings.HasSuffix(step, " chunks, region images skipped: 1 (1 without text)") {
			t.Errorf("step %q does not carry the skip count", step)
		}
	}
	entries := logs.FilterMessage("fork index region images skipped").All()
	if len(entries) != 2 {
		t.Fatalf("%d skip warnings, want one per range", len(entries))
	}
	fields := entries[0].ContextMap()
	if id, _ := fields["task_id"].(string); id == "" || fields["doc_id"] != testInput().Doc.ID || fields["skipped"] != int64(1) ||
		fields["skipped_without_text"] != int64(1) || fields["candidates"] != int64(3) ||
		fields["report"] != "region images skipped: 1 (1 without text)" {
		t.Fatalf("warning fields = %v", fields)
	}

	// Logged without a progress reporter too.
	logs.TakeAll()
	sidecar = &fakeSidecar{plan: visionPlan(), canonical: recordedDocling(t),
		regionSkips: &visioncanonical.RegionSkips{Candidates: 3, Skipped: 2}}
	if _, err := testRunner(sidecar, visionStore(), &fakePurger{}).Run(context.Background(), testInput(), nil); err != nil {
		t.Fatal(err)
	}
	if got := logs.FilterMessage("fork index region images skipped").Len(); got != 2 {
		t.Fatalf("%d warnings without progress, want 2", got)
	}

	// Nothing skipped: no text, no warning.
	logs.TakeAll()
	sidecar = &fakeSidecar{plan: visionPlan(), canonical: recordedDocling(t),
		regionSkips: &visioncanonical.RegionSkips{Candidates: 3}}
	progress = &recordedProgress{}
	if _, err := testRunner(sidecar, visionStore(), &fakePurger{}).Run(context.Background(), testInput(), progress); err != nil {
		t.Fatal(err)
	}
	for _, step := range indexSteps(progress) {
		if strings.Contains(step, "region images") {
			t.Errorf("step %q reports a skip of zero", step)
		}
	}
	if got := logs.FilterMessage("fork index region images skipped").Len(); got != 0 {
		t.Fatalf("%d warnings for no skip", got)
	}
}
