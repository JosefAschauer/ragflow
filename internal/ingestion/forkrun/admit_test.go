package forkrun

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

// fakeAdmitter answers every document admitted unless verdict says otherwise,
// and records each frame.
type fakeAdmitter struct {
	requests []visioncanonical.AdmitRequest
	verdict  func(visioncanonical.AdmitDocument) visioncanonical.AdmitVerdict
}

func (a *fakeAdmitter) Admit(_ context.Context, req visioncanonical.AdmitRequest) (*visioncanonical.AdmitResult, error) {
	a.requests = append(a.requests, req)
	out := &visioncanonical.AdmitResult{RequestID: req.RequestID}
	for _, d := range req.Documents {
		v := visioncanonical.AdmitVerdict{Refused: []string{}}
		if a.verdict != nil {
			v = a.verdict(d)
		}
		v.DocID = d.Scope.DocID
		out.Verdicts = append(out.Verdicts, v)
	}
	return out, nil
}

// useAdmissions installs adm as the configured admission for one test.
func useAdmissions(t *testing.T, adm *Admissions) {
	t.Helper()
	previous := Admitters
	Admitters = func() (*Admissions, error) { return adm, nil }
	t.Cleanup(func() { Admitters = previous })
}

// admissionsFor is an Admissions over store and models whose source objects
// are docs' own, each stored at "<doc id>.pdf" in its dataset's bucket with
// the document row's size.
func admissionsFor(t *testing.T, store AdmissionStore, models Models, docs ...*entity.Document) (*Admissions, *fakeAdmitter) {
	t.Helper()
	objects := storage.NewMemoryStorage()
	for _, doc := range docs {
		if err := objects.Put(context.Background(), doc.KbID, doc.ID+".pdf", make([]byte, doc.Size)); err != nil {
			t.Fatal(err)
		}
	}
	admitter := &fakeAdmitter{}
	return &Admissions{Admitter: admitter, Store: store, Objects: objects, Models: models,
		SourceAddress: func(_ context.Context, doc *entity.Document) (string, string, error) {
			return doc.KbID, doc.ID + ".pdf", nil
		},
		ChatMode: "stub", ImageMode: "stub", ChatStubURL: stubURL}, admitter
}

// richInput is testInput with every document and dataset record field the plan
// request carries set (the tenant defaults are the store's).
func richInput() Input {
	in := testInput()
	location, hash, language := "trial-kb/outline.pdf", "abc123", "English"
	in.Doc.Location, in.Doc.ContentHash, in.KB.Language = &location, &hash, &language
	return in
}

// TestAdmissionRequestMatchesThePlanRequest pins that the admission worker
// judges the records plan mode receives for the same document: doc,
// kb_parser_config and chunking_config, with and without a
// fork_document_config, and the same scope.
func TestAdmissionRequestMatchesThePlanRequest(t *testing.T) {
	for name, docConfig := range map[string]*entity.ForkDocumentConfig{
		"profile":         nil,
		"document config": {DocID: "docling_outline", ParserConfig: entity.JSONMap{"layout_recognize": "Docling", "pages": []any{[]any{1, 3}}}},
	} {
		t.Run(name, func(t *testing.T) {
			in := richInput()
			refused := twoRanges()
			refused.Refused = []string{"raptor"}
			store := &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1,
				ParserConfig: entity.JSONMap{"layout_recognize": "DeepDOC", "toc_extraction": true}}, docConfig: docConfig,
				defaults: entity.UserTenant{LLMID: tocChatRef, Img2TxtID: "img2txt@local@HuggingFace", ASRID: "asr@x@y"}}
			sidecar := &fakeSidecar{plan: refused}
			if _, err := testRunner(sidecar, store, &fakePurger{}).Run(context.Background(), in, nil); !errors.Is(err, ErrNotAdmitted) {
				t.Fatalf("run: %v", err)
			}
			adm, admitter := admissionsFor(t, store, &fakeModels{}, in.Doc)
			useAdmissions(t, adm)
			if _, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, []*entity.Document{in.Doc}); err != nil {
				t.Fatalf("admit: %v", err)
			}
			plan, sent := sidecar.planCalls[0], admitter.requests[0].Documents[0]
			for field, pair := range map[string][2]json.RawMessage{
				"doc": {plan.Doc, sent.Doc}, "kb_parser_config": {plan.KBParserConfig, sent.KBParserConfig},
				"chunking_config": {plan.ChunkingConfig, sent.ChunkingConfig},
			} {
				if string(pair[0]) != string(pair[1]) {
					t.Errorf("%s differs:\nplan  %s\nadmit %s", field, pair[0], pair[1])
				}
			}
			if sent.Scope != (visioncanonical.AdmitScope{TenantID: plan.Scope.TenantID, KBID: plan.Scope.KBID, DocID: plan.Scope.DocID}) {
				t.Errorf("scope %+v, plan scope %+v", sent.Scope, plan.Scope)
			}
			if docConfig != nil && !strings.Contains(string(sent.Doc), "Docling") {
				t.Errorf("the document's fork_document_config was not sent: %s", sent.Doc)
			}
		})
	}
}

// TestAdmitModelsIsSharedByRunAndRequest pins #7: the request refuses a
// document on the same model failures as the run, with the same text. The run
// resolves models only for a plan with ranges; the request (which has no
// ranges) always does, which is the recorded deviation (L32), asserted both
// ways.
func TestAdmitModelsIsSharedByRunAndRequest(t *testing.T) {
	settings := &visioncanonical.VisionSettings{Quantization: "none", SparseMode: "off", RetrievalID: "jina@local@HuggingFace"}
	cases := map[string]struct {
		models  *fakeModels
		plan    func() *visioncanonical.PlanResult
		verdict visioncanonical.AdmitVerdict
	}{
		"vision": {&fakeModels{visionErr: errors.New("model not found")},
			func() *visioncanonical.PlanResult {
				p := twoRanges()
				p.Vision, p.VisionSettings = true, settings
				return p
			}, visioncanonical.AdmitVerdict{Refused: []string{}, Vision: true, VisionSettings: settings}},
		"chat": {&fakeModels{chatErr: errors.New("no chat model")}, tocPlan,
			visioncanonical.AdmitVerdict{Refused: []string{}, TOC: true}},
		"embedding": {&fakeModels{embeddingErr: errors.New("embedding model embd has an API key")}, twoRanges,
			visioncanonical.AdmitVerdict{Refused: []string{}}},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			in := tocInput()
			store := priorStore()
			store.defaults.LLMID = tocChatRef
			runner := tocRunner(&fakeSidecar{plan: tc.plan()}, store, tc.models, newMemLLMCache())
			runner.Purger = orderedPurger{store}
			_, runErr := runner.Run(context.Background(), in, nil)
			if runErr == nil || len(store.order) != 0 {
				t.Fatalf("run: err = %v, order = %v; want a model refusal with nothing purged", runErr, store.order)
			}
			adm, admitter := admissionsFor(t, store, tc.models, in.Doc)
			admitter.verdict = func(visioncanonical.AdmitDocument) visioncanonical.AdmitVerdict { return tc.verdict }
			useAdmissions(t, adm)
			_, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, []*entity.Document{in.Doc})
			if !errors.Is(err, ErrNotAdmitted) || err.Error() != "document docling_outline: "+runErr.Error() {
				t.Fatalf("request: %v\nrun:     %v", err, runErr)
			}
		})
	}
	t.Run("zero ranges", func(t *testing.T) {
		in := tocInput()
		models := &fakeModels{embeddingErr: errors.New("embedding model embd has an API key")}
		empty := twoRanges()
		empty.Ranges = []visioncanonical.PlanRange{}
		store := priorStore()
		store.defaults.LLMID = tocChatRef
		runner := tocRunner(&fakeSidecar{plan: empty}, store, models, newMemLLMCache())
		runner.Purger = orderedPurger{store}
		if _, err := runner.Run(context.Background(), in, nil); !errors.Is(err, ErrNothingToParse) || fmt.Sprint(store.order) != "[purge]" || models.embedAsked != 0 {
			t.Fatalf("run: err = %v, order = %v, embedding lookups = %d; want purge then Nothing to parse, no model lookup",
				err, store.order, models.embedAsked)
		}
		adm, _ := admissionsFor(t, store, models, in.Doc)
		useAdmissions(t, adm)
		if _, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, []*entity.Document{in.Doc}); !errors.Is(err, ErrNotAdmitted) {
			t.Fatalf("request: %v; want the model refusal the run would not make", err)
		}
	})
}

// TestAdmissionsDefaultIsNotConfigured pins §2.6: a process that sets no
// admission refuses every fork-profile re-parse by name.
func TestAdmissionsDefaultIsNotConfigured(t *testing.T) {
	adm, err := Admitters()
	if adm != nil || !errors.Is(err, ErrAdmissionNotConfigured) || !errors.Is(err, ErrNotAdmitted) {
		t.Fatalf("default Admitters = %v, %v; want ErrAdmissionNotConfigured wrapping ErrNotAdmitted", adm, err)
	}
	in := testInput()
	if _, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, []*entity.Document{in.Doc}); !errors.Is(err, ErrAdmissionNotConfigured) ||
		!strings.Contains(err.Error(), "not configured") {
		t.Fatalf("AdmitDocuments = %v", err)
	}
}

// TestAdmitDocumentsRefusesAnInvalidDocumentByName pins A5.2: a document the
// worker answers as not judged (invalid) is refused by id and code, like a
// stage refusal, and another document's admission does not pass the batch.
func TestAdmitDocumentsRefusesAnInvalidDocumentByName(t *testing.T) {
	in := testInput()
	a, b := *in.Doc, *in.Doc
	a.ID, b.ID = "doc-a", "doc-b"
	adm, admitter := admissionsFor(t, &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}},
		&fakeModels{}, &a, &b)
	invalid := "source_name"
	admitter.verdict = func(d visioncanonical.AdmitDocument) visioncanonical.AdmitVerdict {
		if d.Scope.DocID == "doc-b" {
			return visioncanonical.AdmitVerdict{Invalid: &invalid, Refused: []string{}}
		}
		return visioncanonical.AdmitVerdict{Refused: []string{}}
	}
	useAdmissions(t, adm)
	_, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, []*entity.Document{&a, &b})
	var refusal *RefusalError
	if !errors.As(err, &refusal) || !errors.Is(err, ErrNotAdmitted) ||
		err.Error() != "document doc-b: fork profile: request not admissible: source_name" {
		t.Fatalf("err = %v; want doc-b refused by its code alone", err)
	}
	if len(admitter.requests) != 1 || len(admitter.requests[0].Documents) != 2 {
		t.Fatalf("frames = %+v; want one frame with both documents", admitter.requests)
	}
}

// poolAnswers is a worker pool that answers every frame with admitted
// verdicts in the worker's wire shape, recording the frame sizes.
type poolAnswers struct{ frames []int }

func (p *poolAnswers) Call(_ context.Context, request []byte) ([]byte, error) {
	var frame struct {
		RequestID string `json:"request_id"`
		Documents []struct {
			Scope struct {
				DocID string `json:"doc_id"`
			} `json:"scope"`
		} `json:"documents"`
	}
	if err := json.Unmarshal(request, &frame); err != nil {
		return nil, err
	}
	p.frames = append(p.frames, len(frame.Documents))
	verdicts := make([]map[string]any, 0, len(frame.Documents))
	for _, d := range frame.Documents {
		verdicts = append(verdicts, map[string]any{"doc_id": d.Scope.DocID, "invalid": nil, "refused": []string{},
			"vision": false, "vision_settings": nil, "toc": false, "figure_description": false,
			"llm_extras": false, "chat_llm_id": ""})
	}
	return json.Marshal(map[string]any{"type": "result", "request_id": frame.RequestID, "verdicts": verdicts})
}

// TestPoolAdmitterSplitsADatasetAtTheFrameBound pins that the production
// Admitter goes through the checked client (visioncanonical.CallAdmit) and that
// a dataset with more documents than one frame takes is sent in frames of at
// most MaxAdmitDocuments.
func TestPoolAdmitterSplitsADatasetAtTheFrameBound(t *testing.T) {
	in := testInput()
	docs := make([]*entity.Document, visioncanonical.MaxAdmitDocuments+1)
	for i := range docs {
		doc := *in.Doc
		doc.ID = fmt.Sprintf("doc-%03d", i)
		docs[i] = &doc
	}
	adm, _ := admissionsFor(t, &fakeStore{profile: &entity.ForkDatasetProfile{KbID: "trial-kb", Profile: entity.ForkProfileV1}},
		&fakeModels{}, docs...)
	pool := &poolAnswers{}
	adm.Admitter = PoolAdmitter{Pool: pool}
	useAdmissions(t, adm)
	admission, err := AdmitDocuments(context.Background(), in.KB, in.Tenant, docs)
	if err != nil {
		t.Fatal(err)
	}
	if fmt.Sprint(pool.frames) != fmt.Sprintf("[%d 1]", visioncanonical.MaxAdmitDocuments) {
		t.Fatalf("frames = %v", pool.frames)
	}
	for _, doc := range docs {
		if !admission.Admits(doc.ID) {
			t.Fatalf("%s not admitted", doc.ID)
		}
	}
	if admission.Admits("doc-other") || (*Admission)(nil).Admits(docs[0].ID) {
		t.Fatal("a token admits only its documents; a nil token admits none")
	}
}

// TestGuardHoldsItsTargetsUnderAnEnclosingGuard pins A3: Holds answers from
// the guard's targets, so the nested guard GuardForkDocuments returns under
// WithGuard (which has no release of its own) holds its document.
func TestGuardHoldsItsTargetsUnderAnEnclosingGuard(t *testing.T) {
	db := purgeDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.Document{}, &entity.Knowledgebase{}); err != nil {
		t.Fatal(err)
	}
	status := "1"
	for _, row := range []any{
		&entity.ForkDatasetProfile{KbID: "kb1", Profile: entity.ForkProfileV1},
		&entity.Knowledgebase{ID: "kb1", TenantID: "t1", Name: "kb1", EmbdID: "e", CreatedBy: "u", Permission: "me", Status: &status},
		&entity.Document{ID: "doc-a", KbID: "kb1", ParserID: "naive", ParserConfig: entity.JSONMap{}},
		&entity.Document{ID: "doc-b", KbID: "kb1", ParserID: "naive", ParserConfig: entity.JSONMap{}},
	} {
		if err := db.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	previousDB, previousLocks, previousPurgers := dao.DB, RunLocks, Purgers
	t.Cleanup(func() { dao.DB, RunLocks, Purgers = previousDB, previousLocks, previousPurgers })
	dao.DB = db
	locks := &exclusiveLocks{held: map[string]string{}}
	n := 0
	RunLocks = func(docID, _ string) (Lock, error) {
		n++
		return exclusiveLock{locks: locks, doc: docID, owner: fmt.Sprint(n)}, nil
	}
	Purgers = func() (Purger, error) { return &countingPurger{}, nil }
	ctx := context.Background()
	outer, err := GuardDocumentsByID(ctx, []string{"doc-a", "doc-b"})
	if err != nil {
		t.Fatal(err)
	}
	defer outer.Release()
	inner, err := GuardForkDocuments(WithGuard(ctx, outer), "t1", "kb1", "doc-b")
	if err != nil {
		t.Fatal(err)
	}
	if !outer.Holds("doc-a") || !inner.Holds("doc-b") || inner.Holds("doc-a") || inner.Holds("doc-c") {
		t.Fatalf("outer holds a: %v; inner holds b: %v, a: %v, c: %v", outer.Holds("doc-a"), inner.Holds("doc-b"),
			inner.Holds("doc-a"), inner.Holds("doc-c"))
	}
	if (&Guard{}).Holds("doc-a") {
		t.Fatal("the no-op guard holds nothing")
	}
}

// deadlinePool is poolAnswers recording each call's deadline.
type deadlinePool struct {
	poolAnswers
	deadlines []time.Time
}

func (p *deadlinePool) Call(ctx context.Context, request []byte) ([]byte, error) {
	deadline, _ := ctx.Deadline()
	p.deadlines = append(p.deadlines, deadline)
	return p.poolAnswers.Call(ctx, request)
}

// TestPoolAdmitterBoundsOneCallByItsTimeout pins fork_sidecar.admit.timeout:
// one frame's pool call ends at the earlier of the request's deadline and the
// configured timeout; a zero timeout leaves the request's deadline alone.
func TestPoolAdmitterBoundsOneCallByItsTimeout(t *testing.T) {
	req := visioncanonical.AdmitRequest{RequestID: "admit-kb-0-x", Documents: []visioncanonical.AdmitDocument{{
		Scope:          visioncanonical.AdmitScope{TenantID: "t1", KBID: "kb1", DocID: "doc-a"},
		Doc:            json.RawMessage(`{"id":"doc-a","kb_id":"kb1","name":"a.pdf","type":"pdf","parser_id":"naive","parser_config":{},"location":"a.pdf","size":1}`),
		KBParserConfig: json.RawMessage(`{}`), ChunkingConfig: json.RawMessage(`{}`)}}}
	far, cancel := context.WithTimeout(context.Background(), time.Hour)
	defer cancel()
	near, cancelNear := context.WithTimeout(context.Background(), time.Second)
	defer cancelNear()
	for _, c := range []struct {
		name    string
		ctx     context.Context
		timeout time.Duration
		within  time.Duration
	}{
		{"timeout earlier than the request", far, 5 * time.Second, 5 * time.Second},
		{"request earlier than the timeout", near, time.Minute, time.Second},
		{"no timeout", far, 0, time.Hour},
	} {
		pool := &deadlinePool{}
		start := time.Now()
		if _, err := (PoolAdmitter{Pool: pool, Timeout: c.timeout}).Admit(c.ctx, req); err != nil {
			t.Fatalf("%s: %v", c.name, err)
		}
		if len(pool.deadlines) != 1 {
			t.Fatalf("%s: %d calls", c.name, len(pool.deadlines))
		}
		if left := pool.deadlines[0].Sub(start); left > c.within+100*time.Millisecond || left < c.within-time.Second {
			t.Fatalf("%s: the call's deadline is %v away; want about %v", c.name, left, c.within)
		}
	}
}
