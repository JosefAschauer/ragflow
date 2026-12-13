package document

import (
	"context"
	"errors"
	"strings"
	"sync"
	"testing"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	enginetypes "ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-653 (U5): a status toggle that fails after its status commit and is
// reverted publishes one corrective status event, so a consumer that read the
// transient status is brought back to the document's final status. The
// corrective event carries no variants and no task types: the consumer then
// loads every product the document holds.

// rc653Publish is one Publish call the double saw.
type rc653Publish struct {
	DocID     string
	EventType string
	Variants  []string
	TaskTypes []string
}

// rc653Publisher is the knowledge_compile publisher the toggles publish to: it
// keeps attempts (every Publish call) apart from successful appends, returns
// the context's error when the context is done (as a real append would) and
// can be told to fail.
type rc653Publisher struct {
	*knowledge_compile.FakeScheduler
	mu       sync.Mutex
	fail     bool
	attempts []rc653Publish
	appended []rc653Publish
}

func (p *rc653Publisher) Publish(ctx context.Context, _, _, docID, eventType string, variants, taskTypes []string) error {
	p.mu.Lock()
	defer p.mu.Unlock()
	event := rc653Publish{DocID: docID, EventType: eventType, Variants: variants, TaskTypes: taskTypes}
	p.attempts = append(p.attempts, event)
	if err := ctx.Err(); err != nil {
		return err
	}
	if p.fail {
		return errors.New("publisher down")
	}
	p.appended = append(p.appended, event)
	return nil
}

func installRC653Publisher(t *testing.T, fail bool) *rc653Publisher {
	t.Helper()
	p := &rc653Publisher{FakeScheduler: knowledge_compile.NewFakeScheduler(), fail: fail}
	previous := knowledge_compile.DefaultPublisher()
	knowledge_compile.SetScheduler(p)
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	return p
}

// rc653Direction is a toggle from start to target; restored is the event type
// of the status the revert restores, and applied the event type of the status
// the toggle wrote.
type rc653Direction struct {
	start, target    string
	restored, wasNew string
}

var rc653Directions = []rc653Direction{
	{start: "1", target: "0", restored: string(knowledge_compile.EventTypeEnabled), wasNew: string(knowledge_compile.EventTypeDisabled)},
	{start: "0", target: "1", restored: string(knowledge_compile.EventTypeDisabled), wasNew: string(knowledge_compile.EventTypeEnabled)},
}

var rc653Paths = []string{"batch", "single"}

// rc653Seed seeds the vision-status document at the direction's start status.
func rc653Seed(t *testing.T, d rc653Direction) {
	t.Helper()
	seedVisionStatusDoc(t, true)
	if d.start != "1" {
		if err := dao.DB.Exec("UPDATE document SET status = ? WHERE id = 'doc-1'", d.start).Error; err != nil {
			t.Fatal(err)
		}
	}
}

// rc653Toggle runs the toggle on the path and returns the error text the
// caller sees; it fails the test when the toggle reports success.
func rc653Toggle(t *testing.T, path string, svc *DocumentService, target string) string {
	t.Helper()
	if path == "batch" {
		result, _, err := svc.BatchUpdateDocumentStatus(documentTestContextFor(t.Context(), "tenant-1"), "kb-1", target, []string{"doc-1"})
		if err == nil {
			t.Fatalf("batch toggle reported success: %v", result)
		}
		return docStatusError(result, "doc-1")
	}
	var doc entity.Document
	var kb entity.Knowledgebase
	if e := dao.DB.First(&doc, "id = ?", "doc-1").Error; e != nil {
		t.Fatal(e)
	}
	if e := dao.DB.First(&kb, "id = ?", "kb-1").Error; e != nil {
		t.Fatal(e)
	}
	status := 0
	if target == "1" {
		status = 1
	}
	err := svc.updateDocumentStatusOnly(t.Context(), &doc, &kb, status)
	if err == nil {
		t.Fatal("single toggle reported success")
	}
	return err.Error()
}

// rc653WantOne asserts exactly one successful append of eventType for doc-1
// with nil variants and nil task types.
func rc653WantOne(t *testing.T, p *rc653Publisher, eventType string) {
	t.Helper()
	p.mu.Lock()
	defer p.mu.Unlock()
	if len(p.appended) != 1 || len(p.attempts) != 1 {
		t.Fatalf("attempts %+v appended %+v; want exactly one corrective %s", p.attempts, p.appended, eventType)
	}
	got := p.appended[0]
	if got.DocID != "doc-1" || got.EventType != eventType || got.Variants != nil || got.TaskTypes != nil {
		t.Fatalf("event %+v; want %s for doc-1 with nil variants and nil task types", got, eventType)
	}
}

func rc653WantNone(t *testing.T, p *rc653Publisher) {
	t.Helper()
	p.mu.Lock()
	defer p.mu.Unlock()
	if len(p.attempts) != 0 {
		t.Fatalf("attempts %+v; want no publish", p.attempts)
	}
}

// S10: a reverted toggle publishes one corrective event for the restored
// status, after a text failure (the :144 and :1138 sites) or a vision failure
// (the :165 and :1145 sites); a restore that changed no row (another request
// holds the status) and the nil-engine site publish nothing.
func TestRC653S10_RevertPublishesCorrectiveEvent(t *testing.T) {
	for _, d := range rc653Directions {
		for _, path := range rc653Paths {
			t.Run("text_"+path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				p := installRC653Publisher(t, false)
				svc := testDocumentService(t)
				svc.docEngine = &failingTextEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{}), failCalls: map[int]bool{1: true}}
				rc653Toggle(t, path, svc, d.target)
				if got := documentStatus(t); got != d.start {
					t.Fatalf("status %s, want %s restored", got, d.start)
				}
				rc653WantOne(t, p, d.restored)
			})
			t.Run("vision_"+path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				p := installRC653Publisher(t, false)
				svc := testDocumentService(t)
				svc.docEngine = newVisionStatusEngine(t, &visionRecorder{fail: true, healAfterFail: true})
				rc653Toggle(t, path, svc, d.target)
				if got := documentStatus(t); got != d.start {
					t.Fatalf("status %s, want %s restored", got, d.start)
				}
				rc653WantOne(t, p, d.restored)
			})
		}
	}
	for _, path := range rc653Paths {
		t.Run("concurrent_status_"+path, func(t *testing.T) {
			seedVisionStatusDoc(t, true)
			p := installRC653Publisher(t, false)
			rec := &visionRecorder{fail: true, onRequest: func() {
				if err := dao.DB.Exec("UPDATE document SET status = '2' WHERE id = 'doc-1'").Error; err != nil {
					panic(err)
				}
			}}
			svc := testDocumentService(t)
			svc.docEngine = newVisionStatusEngine(t, rec)
			rc653Toggle(t, path, svc, "0")
			if got := documentStatus(t); got != "2" {
				t.Fatalf("status %s, want the concurrent toggle's 2 left alone", got)
			}
			rc653WantNone(t, p)
		})
	}
	t.Run("nil_engine_batch", func(t *testing.T) {
		seedVisionStatusDoc(t, true)
		p := installRC653Publisher(t, false)
		svc := testDocumentService(t)
		rc653Toggle(t, "batch", svc, "0")
		if got := documentStatus(t); got != "1" {
			t.Fatalf("status %s, want 1 restored", got)
		}
		rc653WantNone(t, p)
	})
}

// rc653FailAllEngine fails every text-store call (writes and scans).
type rc653FailAllEngine struct {
	*visionStatusEngine
}

func (e *rc653FailAllEngine) UpdateChunks(context.Context, map[string]interface{}, map[string]interface{}, string, string) error {
	return errors.New("text store down")
}

func (e *rc653FailAllEngine) Search(context.Context, *enginetypes.SearchRequest) (*enginetypes.SearchResult, error) {
	return nil, errors.New("text store down")
}

// S10c: the store fails every call after the status commit, the restore and
// any variant lookup included; the corrective event needs no engine call.
func TestRC653S10c_EngineFailsAfterCommit(t *testing.T) {
	for _, d := range rc653Directions {
		for _, path := range rc653Paths {
			t.Run(path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				p := installRC653Publisher(t, false)
				svc := testDocumentService(t)
				svc.docEngine = &rc653FailAllEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{})}
				rc653Toggle(t, path, svc, d.target)
				if got := documentStatus(t); got != d.start {
					t.Fatalf("status %s, want %s restored", got, d.start)
				}
				rc653WantOne(t, p, d.restored)
			})
		}
	}
}

// S10d: the text write fails and the text restore fails too; the corrective
// event is still published with the previous status and the revert error is
// returned.
func TestRC653S10d_RestoreFailsToo(t *testing.T) {
	for _, d := range rc653Directions {
		for _, path := range rc653Paths {
			t.Run(path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				p := installRC653Publisher(t, false)
				svc := testDocumentService(t)
				svc.docEngine = &failingTextEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{}), failCalls: map[int]bool{1: true, 2: true}}
				text := rc653Toggle(t, path, svc, d.target)
				if !strings.Contains(text, "text availability restore failed") {
					t.Fatalf("error %q; want the failed restore reported", text)
				}
				rc653WantOne(t, p, d.restored)
			})
		}
	}
}

// rc653DropEngine drops the document table in its failing text write, so the
// revert's SQL restore fails.
type rc653DropEngine struct {
	*visionStatusEngine
}

func (e *rc653DropEngine) UpdateChunks(context.Context, map[string]interface{}, map[string]interface{}, string, string) error {
	if err := dao.DB.Exec("DROP TABLE document").Error; err != nil {
		panic(err)
	}
	return errors.New("text store down")
}

// S10f: the SQL restore fails (the row still holds the new status); the
// corrective event carries the new status.
func TestRC653S10f_StatusRestoreFails(t *testing.T) {
	for _, d := range rc653Directions {
		for _, path := range rc653Paths {
			t.Run(path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				p := installRC653Publisher(t, false)
				svc := testDocumentService(t)
				svc.docEngine = &rc653DropEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{})}
				text := rc653Toggle(t, path, svc, d.target)
				if !strings.Contains(text, "status restore failed") {
					t.Fatalf("error %q; want the failed status restore reported", text)
				}
				rc653WantOne(t, p, d.wasNew)
			})
		}
	}
}

// S10g: S10f with the publisher failing too (correlated database failure,
// the recorded residual): one attempt, no append, a Warn that names the
// document, the toggle error returned.
func TestRC653S10g_PublishFailsToo(t *testing.T) {
	for _, d := range rc653Directions {
		for _, path := range rc653Paths {
			t.Run(path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				p := installRC653Publisher(t, true)
				core, logs := observer.New(zapcore.WarnLevel)
				previousLogger := common.Logger
				common.Logger = zap.New(core)
				t.Cleanup(func() { common.Logger = previousLogger })
				svc := testDocumentService(t)
				svc.docEngine = &rc653DropEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{})}
				text := rc653Toggle(t, path, svc, d.target)
				if !strings.Contains(text, "status restore failed") {
					t.Fatalf("error %q; want the failed status restore reported", text)
				}
				p.mu.Lock()
				defer p.mu.Unlock()
				if len(p.attempts) != 1 || len(p.appended) != 0 {
					t.Fatalf("attempts %+v appended %+v; want exactly one failed attempt", p.attempts, p.appended)
				}
				named := false
				for _, entry := range logs.FilterMessage("document mutation: failed to publish knowledge compile status change").All() {
					if entry.ContextMap()["document_id"] == "doc-1" {
						named = true
					}
				}
				if !named {
					t.Fatalf("warnings %v; want the failed publish named for doc-1", logs.All())
				}
			})
		}
	}
}
