//go:build integration

package document

import (
	"context"
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync"
	"testing"
	"time"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/knowledge_compile"
	"ragflow/internal/service"
	"ragflow/internal/storage"
)

// P7b (RC-649 U7 design B7, lock order A4/B5): a user delete and, on a row the
// delete never saw, a document delete (M6) or a task completion (M1) finish
// one after the other on MySQL, with no deadlock. The user delete pauses twice
// inside its row transaction:
//
//	P-A  after the transaction's first query: its read view is fixed, so the
//	     row committed next (a document, or a RUNNING ingestion task, of the
//	     deleted dataset) is outside the delete's snapshot and never locked;
//	P-B  after the first DELETE on knowledge_compile_docs: the delete holds
//	     the knowledgebase row (X) and the dataset's kc row.
//
// While the delete is paused at P-B, M6 or M1 starts and must be seen waiting
// on the knowledgebase row with its first row lock (document, or
// ingestion_task) already held. With the dataset's kc delete before the
// knowledgebase delete (the U7e1 base) the delete holds the kc row but not the
// knowledgebase row at P-B, the other side holds the knowledgebase row and
// waits for the kc row, and InnoDB kills one side with 1213. A recorder on
// every statement keeps the MySQL error number, because the delete's retry
// would hide a deadlock from the caller.

type u7e2Marker struct{}

// u7e2Tables is the user delete's table list (userDeletionTables of package
// service, which this package cannot import).
func u7e2Tables() []any {
	return []any{
		&entity.User{}, &entity.Tenant{}, &entity.UserTenant{},
		&entity.Knowledgebase{}, &entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.ForkObjectInventory{}, &entity.ForkEnrichmentDecision{},
		&entity.Document{}, &entity.Task{}, &entity.File{}, &entity.File2Document{},
		&entity.Chat{}, &entity.ChatSession{}, &entity.ConversationMessage{}, &entity.ConversationReference{},
		&entity.API4Conversation{}, &entity.API4ConversationMessage{}, &entity.API4ConversationReference{},
		&entity.ChatChannel{}, &entity.UserCanvas{}, &entity.UserCanvasVersion{},
		&entity.Search{}, &entity.Memory{}, &entity.MemoryTask{}, &entity.MCPServer{},
		&entity.SkillSearchConfig{},
		&entity.CompilationTemplate{}, &entity.CompilationTemplateGroup{},
		&entity.Connector{}, &entity.Connector2Kb{}, &entity.SyncLogs{},
		&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{}, &entity.WikiDocumentDirty{}, &entity.PipelineOperationLog{},
		&entity.IngestionTask{}, &entity.IngestionTaskLog{}, &entity.FileCommit{}, &entity.FileCommitItem{},
		&entity.TenantModelProvider{}, &entity.TenantModelInstance{}, &entity.TenantModel{},
		&entity.TenantLangfuse{}, &entity.APIToken{}, &entity.InvitationCode{},
	}
}

// u7e2Recorder keeps the MySQL error number of every statement error that is a
// lock conflict.
type u7e2Recorder struct {
	mu      sync.Mutex
	entries []string
	numbers []uint16
}

func (r *u7e2Recorder) record(tx *gorm.DB) {
	if tx.Error == nil || !dao.IsLockConflict(tx.Error) {
		return
	}
	var number uint16
	var mysqlErr *mysqldriver.MySQLError
	if errors.As(tx.Error, &mysqlErr) {
		number = mysqlErr.Number
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	r.numbers = append(r.numbers, number)
	r.entries = append(r.entries, fmt.Sprintf("recorder: mysql error %d: %s", number, tx.Statement.SQL.String()))
}

func (r *u7e2Recorder) snapshot() []string {
	r.mu.Lock()
	defer r.mu.Unlock()
	return slices.Clone(r.entries)
}

// u7e2Race runs the interleaving. lateRow commits the out-of-snapshot row at
// P-A; start runs M6 or M1 once the delete is paused at P-B and returns the
// goroutine's error through the channel. Both actors share one context that the
// cleanup cancels before it waits for them. heldTable and waitMode are the wait
// check's expectations. It returns the database and M's error.
func u7e2Race(t *testing.T, cell string, lateRow func(db *gorm.DB), start func(ctx context.Context) error, heldTable, waitMode string) (*gorm.DB, error) {
	t.Helper()
	const tenant, kb = "tenant-1", "kb-1"
	db := mysqltest.Open(t, "rc649_u7e2_"+strings.ToLower(cell), "")
	if err := db.AutoMigrate(u7e2Tables()...); err != nil {
		t.Fatal(err)
	}
	pushServiceDB(t, db)
	factory := storage.GetStorageFactory()
	previousStorage := factory.GetStorage()
	factory.SetStorage(storage.NewMemoryStorage())
	t.Cleanup(func() { factory.SetStorage(previousStorage) })

	insertTestKB(t, kb, tenant, 1, 10, 5)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", kb).Update("vision_generation", 4).Error; err != nil {
		t.Fatal(err)
	}
	previous := knowledge_compile.DefaultPublisher()
	t.Cleanup(func() { knowledge_compile.SetScheduler(previous) })
	knowledge_compile.SetScheduler(nil)
	knowledge_compile.InitializePublisher(db, nil)
	if err := knowledge_compile.EnsureScheduled(context.Background(), tenant, kb); err != nil {
		t.Fatal(err)
	}
	for _, row := range []entity.KnowledgeCompileDataset{{DatasetID: "aaa-old-kb", TenantID: tenant}, {DatasetID: "team-kb", TenantID: "team"}} {
		if err := db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}

	var (
		heldA, releaseA = make(chan struct{}), make(chan struct{})
		heldB, releaseB = make(chan struct{}), make(chan struct{})
		onceA, onceB    sync.Once
		relA, relB      sync.Once
		recorder        = &u7e2Recorder{}
		pauseTimeout    = make(chan string, 2)
	)
	release := func() { relA.Do(func() { close(releaseA) }); relB.Do(func() { close(releaseB) }) }
	inMarkedTx := func(tx *gorm.DB) bool {
		if tx.Statement.Context == nil || tx.Statement.Context.Value(u7e2Marker{}) == nil {
			return false
		}
		_, inTx := tx.Statement.ConnPool.(gorm.TxCommitter)
		return inTx
	}
	pause := func(name string, once *sync.Once, held, rel chan struct{}, tx *gorm.DB) {
		once.Do(func() {
			t.Logf("delete paused at %s after %q", name, tx.Statement.SQL.String())
			close(held)
			select {
			case <-rel:
			case <-time.After(60 * time.Second):
				pauseTimeout <- name
			}
		})
	}
	pauseA := func(tx *gorm.DB) {
		// P-A is the row transaction's first query, on dialog. The delete lease and
		// the dirty-claim revoke run in transactions of their own on the same
		// marked context before it, so a bare "first query in a marked
		// transaction" would fire there.
		if tx.Error == nil && inMarkedTx(tx) && tx.Statement.Table == "dialog" {
			pause("P-A", &onceA, heldA, releaseA, tx)
		}
	}
	pauseB := func(tx *gorm.DB) {
		if tx.Error == nil && inMarkedTx(tx) && tx.Statement.Table == "knowledge_compile_docs" {
			pause("P-B", &onceB, heldB, releaseB, tx)
		}
	}
	const pauseName, recordName = "it:u7e2-pause", "it:u7e2-record"
	cb := db.Callback()
	for _, err := range []error{
		cb.Query().After("gorm:query").Register(pauseName, pauseA),
		cb.Delete().After("gorm:delete").Register(pauseName, pauseB),
		cb.Create().After("gorm:create").Register(recordName, recorder.record),
		cb.Update().After("gorm:update").Register(recordName, recorder.record),
		cb.Delete().After("gorm:delete").Register(recordName, recorder.record),
		cb.Query().After("gorm:query").Register(recordName, recorder.record),
		cb.Row().After("gorm:row").Register(recordName, recorder.record),
		cb.Raw().After("gorm:raw").Register(recordName, recorder.record),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}

	var user entity.User
	if err := db.Take(&user, "id = ?", "user-1").Error; err != nil {
		t.Fatal(err)
	}
	actorCtx, cancelActors := context.WithCancel(context.Background())
	var wg sync.WaitGroup
	deleteResult := make(chan error, 1)
	wg.Add(1)
	go func() {
		defer wg.Done()
		_, _, err := service.UserDeletionService{}.DeleteTx(context.WithValue(actorCtx, u7e2Marker{}, true), db, &user)
		deleteResult <- err
	}()
	mResult := make(chan error, 1)
	mDone := make(chan struct{})
	t.Cleanup(func() {
		release()
		cancelActors()
		finished := make(chan struct{})
		go func() { wg.Wait(); close(finished) }()
		select {
		case <-finished:
		case <-time.After(60 * time.Second):
			t.Error("a goroutine did not return within 60 s of the test's end")
		}
		for _, entry := range recorder.snapshot() {
			t.Log(entry)
		}
	})

	select {
	case <-heldA:
	case err := <-deleteResult:
		t.Fatalf("the user delete ended (%v) before it reached P-A", err)
	case <-time.After(60 * time.Second):
		t.Fatal("the user delete never reached P-A")
	}
	lateRow(db)
	relA.Do(func() { close(releaseA) })

	select {
	case <-heldB:
	case err := <-deleteResult:
		t.Fatalf("the user delete ended (%v) before it reached P-B", err)
	case <-time.After(60 * time.Second):
		t.Fatal("the user delete never reached P-B")
	}
	wg.Add(1)
	go func() {
		defer wg.Done()
		defer close(mDone)
		mResult <- start(actorCtx)
	}()
	if !mysqltest.AwaitLockWait(t, db, mDone) {
		t.Errorf("%s never waited while the user delete was paused at P-B", cell)
	} else {
		u7e2WaitCheck(t, db, heldTable, waitMode)
	}
	release()

	var deleteErr, mErr error
	resultsDeadline := time.After(60 * time.Second)
	for got := 0; got < 2; got++ {
		select {
		case deleteErr = <-deleteResult:
		case mErr = <-mResult:
		case <-resultsDeadline:
			mysqltest.DumpLockState(t, db)
			t.Fatalf("%s: %d of 2 results within 60 s of the release", cell, got)
		}
	}
	select {
	case name := <-pauseTimeout:
		t.Errorf("pause %s timed out instead of being released", name)
	default:
	}
	t.Logf("user delete returned %v; %s returned %v", deleteErr, cell, mErr)
	if deleteErr != nil {
		t.Errorf("DeleteTx = %v, want nil", deleteErr)
	}
	for _, entry := range recorder.snapshot() {
		t.Log(entry)
	}
	if len(recorder.snapshot()) > 0 {
		t.Errorf("the recorder holds lock conflicts %v (1213 = deadlock, 1205 = lock wait timeout), want none", recorder.numbers)
	}
	return db, mErr
}

// u7e2WaitCheck requires the lock wait to be M's: on the knowledgebase row in
// waitMode, by a transaction that holds a granted record X lock on heldTable.
func u7e2WaitCheck(t *testing.T, db *gorm.DB, heldTable, waitMode string) {
	t.Helper()
	var waiting int64
	if err := db.Raw(`SELECT COUNT(*) FROM performance_schema.data_lock_waits w
		JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID = w.REQUESTING_ENGINE_LOCK_ID
		WHERE l.OBJECT_SCHEMA = DATABASE() AND l.OBJECT_NAME = 'knowledgebase' AND l.LOCK_TYPE = 'RECORD'
		AND l.LOCK_STATUS = 'WAITING' AND l.LOCK_MODE LIKE ?`, waitMode+"%").Scan(&waiting).Error; err != nil {
		t.Fatal(err)
	}
	var held int64
	if err := db.Raw(`SELECT COUNT(*) FROM performance_schema.data_lock_waits w
		JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID = w.REQUESTING_ENGINE_LOCK_ID
		JOIN performance_schema.data_locks h ON h.ENGINE_TRANSACTION_ID = w.REQUESTING_ENGINE_TRANSACTION_ID
		WHERE l.OBJECT_SCHEMA = DATABASE() AND l.OBJECT_NAME = 'knowledgebase' AND l.LOCK_TYPE = 'RECORD' AND l.LOCK_MODE LIKE ?
		AND h.OBJECT_SCHEMA = DATABASE() AND h.OBJECT_NAME = ? AND h.LOCK_TYPE = 'RECORD'
		AND h.LOCK_MODE LIKE 'X%' AND h.LOCK_STATUS = 'GRANTED'`, waitMode+"%", heldTable).Scan(&held).Error; err != nil {
		t.Fatal(err)
	}
	if waiting == 0 || held == 0 {
		mysqltest.DumpLockState(t, db)
		t.Errorf("wait check: knowledgebase %s waits = %d, waiting transactions holding an X lock on %s = %d; want the waiter on the knowledgebase row holding the %s row",
			waitMode, waiting, heldTable, held, heldTable)
	}
}

func u7e2Count(t *testing.T, db *gorm.DB, model any, where string, args ...any) int64 {
	t.Helper()
	var n int64
	if err := db.Model(model).Where(where, args...).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	return n
}

// u7e2AfterBoth checks the state both sides leave: the dataset and its kc and
// backlog rows are gone, the earlier dataset's kc row of the owner too, and
// the other tenant's kc row stays.
func u7e2AfterBoth(t *testing.T, db *gorm.DB) {
	t.Helper()
	if n := u7e2Count(t, db, &entity.Knowledgebase{}, "id = ?", "kb-1"); n != 0 {
		t.Errorf("knowledgebase row kb-1 remains (%d)", n)
	}
	var kc []string
	if err := db.Model(&entity.KnowledgeCompileDataset{}).Order("dataset_id").Pluck("dataset_id", &kc).Error; err != nil {
		t.Fatal(err)
	}
	if !slices.Equal(kc, []string{"team-kb"}) {
		t.Errorf("kc rows = %v, want only team-kb (kb-1 and the owner's aaa-old-kb gone)", kc)
	}
	if n := u7e2Count(t, db, &entity.KnowledgeCompileBacklog{}, "dataset_id = ?", "kb-1"); n != 0 {
		t.Errorf("%d backlog rows for kb-1, want none", n)
	}
}

func TestRC649U7e2P7bd_UserDeleteRacingADocumentDeleteOnMySQL(t *testing.T) {
	svc := testDocumentService(t)
	db, mErr := u7e2Race(t, "P7bd",
		func(db *gorm.DB) { insertTestDoc(t, "doc-late", "kb-1", 10, 5) },
		func(ctx context.Context) error { return svc.deleteDocumentFull(ctx, "doc-late") },
		"document", "X")
	if mErr == nil {
		t.Error("deleteDocumentFull(doc-late) = nil, want the missing-knowledgebase error")
	} else if dao.IsLockConflict(mErr) || !strings.Contains(mErr.Error(), "knowledgebase kb-1 not found") {
		t.Errorf("deleteDocumentFull(doc-late) = %v, want a non-conflict error containing %q", mErr, "knowledgebase kb-1 not found")
	}
	u7e2AfterBoth(t, db)
	if n := u7e2Count(t, db, &entity.Document{}, "id = ?", "doc-late"); n != 1 {
		t.Errorf("document row doc-late count = %d, want 1 (the delete rolled back; the user delete never saw it)", n)
	}
}

func TestRC649U7e2P7bc_UserDeleteRacingACompletionOnMySQL(t *testing.T) {
	hook := func(tx *gorm.DB) (func(), error) {
		return knowledge_compile.EnqueueTx(tx, "tenant-1", "kb-1", []knowledge_compile.BacklogEntry{{
			DocID: "doc-task-late", EventType: string(knowledge_compile.EventTypeCompleted), Variants: []string{"tree"},
		}}, knowledge_compile.EnqueueOptions{})
	}
	db, mErr := u7e2Race(t, "P7bc",
		func(db *gorm.DB) {
			if err := db.Create(&entity.IngestionTask{ID: "task-late", UserID: "user-1", DocumentID: "doc-task-late", DatasetID: "kb-1",
				Schema: entity.JSONMap{}, Status: common.RUNNING}).Error; err != nil {
				t.Errorf("insert task-late: %v", err)
			}
		},
		func(ctx context.Context) error {
			_, _, err := service.NewIngestionTaskService().MarkCompletedIfGeneration(ctx, "task-late", 4, hook)
			return err
		},
		"ingestion_task", "S")
	if !errors.Is(mErr, service.ErrVisionGenerationChanged) {
		t.Errorf("MarkCompletedIfGeneration(task-late) = %v, want ErrVisionGenerationChanged (the knowledgebase row is gone)", mErr)
	}
	u7e2AfterBoth(t, db)
	var status []string
	if err := db.Model(&entity.IngestionTask{}).Where("id = ?", "task-late").Pluck("status", &status).Error; err != nil {
		t.Fatal(err)
	}
	if len(status) != 1 || status[0] != common.RUNNING {
		t.Errorf("task-late status = %v, want RUNNING (the completion did not commit)", status)
	}
}
