package document

import (
	"context"
	"errors"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/dao"
	enginetypes "ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
)

// RC-653 (U5), re-mapped by RC-649 U7c: a status toggle's event commits with
// its status, and a toggle that fails after its status commit and is reverted
// commits one corrective event with the restore, so a consumer that read the
// transient status is brought back to the document's final status. Both events
// carry no variants and no task types: the consumer then loads every product
// the document holds. The backlog is the sqlite scheduler's on the seeded
// document database; an event the toggle's own transaction rolled back, or a
// restore that failed, leaves none.

// installRC653Scheduler installs the sqlite scheduler on the seeded dao.DB with
// the scheduling row of kb-1.
func installRC653Scheduler(t *testing.T) {
	t.Helper()
	u7cScheduler(t, nil, true)
}

// rc653Backlog is the event types of doc-1's backlog rows in queue order; each
// row must carry nil variants and nil task types.
func rc653Backlog(t testing.TB) []string {
	t.Helper()
	var rows []entity.KnowledgeCompileEntry
	if err := dao.DB.Table("knowledge_compile_docs_backlog").Where("doc_id = ?", "doc-1").Order("queue_position").Find(&rows).Error; err != nil {
		t.Fatal(err)
	}
	var types []string
	for _, row := range rows {
		if row.Variants != nil || row.TaskTypes != nil {
			t.Fatalf("backlog row %+v; want nil variants and nil task types", row)
		}
		types = append(types, row.EventType)
	}
	return types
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

// S10: a reverted toggle commits its own event and one corrective event for the
// restored status, after a text failure (the :144 and :1138 sites) or a vision
// failure (the :165 and :1145 sites), and after the nil-engine site; a restore
// that changed no row (another request holds the status) leaves the toggle's
// event alone.
func TestRC653S10_RevertPublishesCorrectiveEvent(t *testing.T) {
	for _, d := range rc653Directions {
		for _, path := range rc653Paths {
			t.Run("text_"+path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				installRC653Scheduler(t)
				svc := testDocumentService(t)
				svc.docEngine = &failingTextEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{}), failCalls: map[int]bool{1: true}}
				rc653Toggle(t, path, svc, d.target)
				if got := documentStatus(t); got != d.start {
					t.Fatalf("status %s, want %s restored", got, d.start)
				}
				u7cWantBacklog(t, d.wasNew, d.restored)
			})
			t.Run("vision_"+path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				installRC653Scheduler(t)
				svc := testDocumentService(t)
				svc.docEngine = newVisionStatusEngine(t, &visionRecorder{fail: true, healAfterFail: true})
				rc653Toggle(t, path, svc, d.target)
				if got := documentStatus(t); got != d.start {
					t.Fatalf("status %s, want %s restored", got, d.start)
				}
				u7cWantBacklog(t, d.wasNew, d.restored)
			})
		}
	}
	for _, path := range rc653Paths {
		t.Run("concurrent_status_"+path, func(t *testing.T) {
			seedVisionStatusDoc(t, true)
			installRC653Scheduler(t)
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
			u7cWantBacklog(t, "doc_disabled")
		})
	}
	t.Run("nil_engine_batch", func(t *testing.T) {
		seedVisionStatusDoc(t, true)
		installRC653Scheduler(t)
		svc := testDocumentService(t)
		rc653Toggle(t, "batch", svc, "0")
		if got := documentStatus(t); got != "1" {
			t.Fatalf("status %s, want 1 restored", got)
		}
		u7cWantBacklog(t, "doc_disabled", "doc_enabled")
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
				installRC653Scheduler(t)
				svc := testDocumentService(t)
				svc.docEngine = &rc653FailAllEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{})}
				rc653Toggle(t, path, svc, d.target)
				if got := documentStatus(t); got != d.start {
					t.Fatalf("status %s, want %s restored", got, d.start)
				}
				u7cWantBacklog(t, d.wasNew, d.restored)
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
				installRC653Scheduler(t)
				svc := testDocumentService(t)
				svc.docEngine = &failingTextEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{}), failCalls: map[int]bool{1: true, 2: true}}
				text := rc653Toggle(t, path, svc, d.target)
				if !strings.Contains(text, "text availability restore failed") {
					t.Fatalf("error %q; want the failed restore reported", text)
				}
				u7cWantBacklog(t, d.wasNew, d.restored)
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

// S10f: the restore transaction and the fallback both fail (the row still
// holds the new status): the toggle's own event is the only one, and the error
// says the restore failed.
func TestRC653S10f_BothRestoresFailLeaveNoRevertEvent(t *testing.T) {
	for _, d := range rc653Directions {
		for _, path := range rc653Paths {
			t.Run(path+"_"+d.start+"to"+d.target, func(t *testing.T) {
				rc653Seed(t, d)
				installRC653Scheduler(t)
				svc := testDocumentService(t)
				svc.docEngine = &rc653DropEngine{visionStatusEngine: newVisionStatusEngine(t, &visionRecorder{})}
				text := rc653Toggle(t, path, svc, d.target)
				if !strings.Contains(text, "status restore failed") {
					t.Fatalf("error %q; want the failed status restore reported", text)
				}
				if got := rc653Backlog(t); !slices.Equal(got, []string{d.wasNew}) {
					t.Fatalf("backlog %v; want only the toggle's %s", got, d.wasNew)
				}
			})
		}
	}
}
