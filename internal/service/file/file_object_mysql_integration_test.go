//go:build integration

package file

import (
	"context"
	"errors"
	"mime/multipart"
	"strings"
	"sync"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

// Lock pins of RC-153 unit 3 on MySQL (design §7: M11, M16, D12, UP3, DD3,
// X1). They run on the MySQL server of FORKQUERY_TEST_MYSQL_DSN (a server DSN
// ending in "/", never the lab's database) in their own database, on the
// guard fixture. Each interleaving is driven by a pause inside one request
// (a GORM callback keyed on the request context) and an InnoDB lock wait, not
// by sleeps.

type pauseKey struct{}

// pausePoint stops the request whose context carries it at the first
// statement match accepts, until release closes. kind is the callback:
// "query", "create", "update" or "delete".
type pausePoint struct {
	match   func(kind string, tx *gorm.DB) bool
	once    sync.Once
	held    chan struct{}
	release chan struct{}
}

func newPausePoint(match func(kind string, tx *gorm.DB) bool) *pausePoint {
	return &pausePoint{match: match, held: make(chan struct{}), release: make(chan struct{})}
}

func (p *pausePoint) ctx(ctx context.Context) context.Context {
	return context.WithValue(ctx, pauseKey{}, p)
}

func registerPauses(t *testing.T, db *gorm.DB) {
	t.Helper()
	pause := func(kind string) func(tx *gorm.DB) {
		return func(tx *gorm.DB) {
			p, ok := tx.Statement.Context.Value(pauseKey{}).(*pausePoint)
			if !ok || tx.Error != nil || !p.match(kind, tx) {
				return
			}
			p.once.Do(func() {
				close(p.held)
				select {
				case <-p.release:
				case <-time.After(60 * time.Second):
				}
			})
		}
	}
	for _, err := range []error{
		db.Callback().Query().After("gorm:query").Register("test:pause-query", pause("query")),
		db.Callback().Create().After("gorm:create").Register("test:pause-create", pause("create")),
		db.Callback().Update().Before("gorm:update").Register("test:pause-update", pause("update")),
		db.Callback().Delete().Before("gorm:delete").Register("test:pause-delete", pause("delete")),
	} {
		if err != nil {
			t.Fatal(err)
		}
	}
}

// nth matches the n-th (1-based) statement of kind on table whose SQL holds
// fragment ("" matches any).
func nth(kind, table, fragment string, n int) func(string, *gorm.DB) bool {
	seen := 0
	var mu sync.Mutex
	return func(k string, tx *gorm.DB) bool {
		if k != kind || tx.Statement.Table != table || !strings.Contains(tx.Statement.SQL.String(), fragment) {
			return false
		}
		mu.Lock()
		defer mu.Unlock()
		seen++
		return seen == n
	}
}

// moveMySQL opens a fresh database with the tables of the guard and move
// fixtures, points dao.DB at it and seeds the move fixture. params are extra
// DSN parameters (for example a session lock-wait timeout).
func moveMySQL(t *testing.T, database, params string) *moveFixture {
	t.Helper()
	db := mysqltest.Open(t, database, params)
	if err := db.AutoMigrate(&entity.FileCommit{}, &entity.FileCommitItem{}, &entity.File{}, &entity.File2Document{},
		&entity.Document{}, &entity.Knowledgebase{}, &entity.UserTenant{}, &entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	registerPauses(t, db)
	f := newCommitGuardFixtureOn(t, db)
	f.addBucketRows(t)
	mover := &movingStorage{Storage: f.store}
	storage.GetStorageFactory().SetStorage(mover)
	return &moveFixture{commitGuardFixture: f, files: testFileService(), mover: mover}
}

// awaitLockWait reports whether some transaction waits for a row lock before
// done closes or the deadline passes.
func awaitLockWait(t *testing.T, db *gorm.DB, done <-chan struct{}) bool {
	t.Helper()
	deadline := time.After(20 * time.Second)
	for {
		var waiting int64
		if err := db.Raw("SELECT COUNT(*) FROM information_schema.innodb_trx WHERE trx_state = 'LOCK WAIT'").Scan(&waiting).Error; err != nil {
			t.Fatal(err)
		}
		if waiting > 0 {
			return true
		}
		select {
		case <-done:
			return false
		case <-deadline:
			return false
		case <-time.After(20 * time.Millisecond):
		}
	}
}

// TestMoveWaitsForACommitOfTheSameFileOnMySQL pins M11 (S29): a commit holds
// X's row; a move of X waits for it and moves the committed bytes.
func TestMoveWaitsForACommitOfTheSameFileOnMySQL(t *testing.T) {
	f := moveMySQL(t, "rc153u3_m11_it", "")
	change := guardModify("fo")
	pause := newPausePoint(nth("create", "file_commit_item", "", 1))
	var commitErr, moveErr error
	commitDone, moveDone := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(commitDone)
		_, commitErr = f.svc.CreateCommit(pause.ctx(guardCtx(t, guardOwner)), guardFO, guardOwner, "m11", []entity.FileChange{change})
	}()
	<-pause.held
	go func() {
		defer close(moveDone)
		moveErr = f.files.MoveFiles(guardCtx(t, guardOwner), []string{"fo"}, bucketG, "")
	}()
	waited := awaitLockWait(t, f.db, moveDone)
	close(pause.release)
	<-commitDone
	<-moveDone
	if commitErr != nil || moveErr != nil || !waited {
		t.Fatalf("commit %v, move %v, move waited %v; want both to succeed, the move after waiting", commitErr, moveErr, waited)
	}
	if row := f.loadFile(t, "fo"); row.ParentID != bucketG {
		t.Fatalf("fo parent %s, want folder-g", row.ParentID)
	}
	if got := f.readThroughFile(t, "fo"); got != change.Content {
		t.Fatalf("moved File reads %q, want the committed content", got)
	}
}

// TestCrossingFolderMovesLeaveNoCycleOnMySQL pins M16: P1 into C2 and P2
// into C1 at once, with disjoint row lock sets. Move 1 pauses after its cycle
// check; move 2 must wait on the tenant root row and then refuse.
func TestCrossingFolderMovesLeaveNoCycleOnMySQL(t *testing.T) {
	f := moveMySQL(t, "rc153u3_m16_it", "")
	local := string(entity.FileSourceLocal)
	for _, row := range []entity.File{
		guardFile("m16-p1", guardFO, guardTenant, guardOwner, "p1", FileTypeFolder, local),
		guardFile("m16-c1", "m16-p1", guardTenant, guardOwner, "c1", FileTypeFolder, local),
		guardFile("m16-p2", bucketG, guardTenant, guardOwner, "p2", FileTypeFolder, local),
		guardFile("m16-c2", "m16-p2", guardTenant, guardOwner, "c2", FileTypeFolder, local),
	} {
		if err := f.db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	pause := newPausePoint(nth("update", "file", "", 1))
	var err1, err2 error
	done1, done2 := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(done1)
		err1 = f.files.MoveFiles(pause.ctx(guardCtx(t, guardOwner)), []string{"m16-p1"}, "m16-c2", "")
	}()
	<-pause.held
	go func() {
		defer close(done2)
		err2 = f.files.MoveFiles(guardCtx(t, guardOwner), []string{"m16-p2"}, "m16-c1", "")
	}()
	waited := awaitLockWait(t, f.db, done2)
	close(pause.release)
	<-done1
	<-done2
	if (err1 == nil) == (err2 == nil) || !waited {
		t.Fatalf("move 1 %v, move 2 %v, move 2 waited %v; want exactly one to succeed after a wait", err1, err2, waited)
	}
	for _, start := range []string{"m16-p1", "m16-p2"} {
		seen := map[string]bool{}
		for current := start; ; {
			if seen[current] {
				t.Fatalf("parent_id cycle through %s", current)
			}
			seen[current] = true
			row := f.loadFile(t, current)
			if row.ParentID == row.ID {
				break
			}
			current = row.ParentID
		}
	}
}

// TestCommitAndMoveDeadlockAnswersConflictOnMySQL pins X1 (deadlock cell):
// a commit through F holds target X and next wants its ancestor W; a move of
// X locks G, W, then waits for X. One side is the deadlock victim: it answers
// a lock conflict and leaves nothing named or stored; the other completes.
func TestCommitAndMoveDeadlockAnswersConflictOnMySQL(t *testing.T) {
	f := moveMySQL(t, "rc153u3_x1_deadlock_it", "")
	local := string(entity.FileSourceLocal)
	for _, row := range []entity.File{
		guardFile("x1-w", guardFO, guardTenant, guardOwner, "w", FileTypeFolder, local),
		guardFile("x1-x", "x1-w", guardTenant, guardOwner, "x.txt", "txt", local),
	} {
		if err := f.db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	f.putObject(t, "x1-w", "live/x1-x", "upload bytes")
	change := entity.FileChange{FileID: "x1-x", FileName: "x.txt", Operation: "modify", Content: "x1 content"}
	// The commit's second FOR UPDATE on file locks the targets.
	pause := newPausePoint(nth("query", "file", "FOR UPDATE", 2))
	var commitErr, moveErr error
	commitDone, moveDone := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(commitDone)
		_, commitErr = f.svc.CreateCommit(pause.ctx(guardCtx(t, guardOwner)), guardFO, guardOwner, "x1", []entity.FileChange{change})
	}()
	<-pause.held
	go func() {
		defer close(moveDone)
		moveErr = f.files.MoveFiles(guardCtx(t, guardOwner), []string{"x1-x"}, bucketG, "")
	}()
	if !awaitLockWait(t, f.db, moveDone) {
		t.Fatalf("the move did not wait for the commit's lock: %v", moveErr)
	}
	close(pause.release)
	<-commitDone
	<-moveDone
	switch {
	case commitErr != nil && moveErr == nil:
		if !dao.IsLockConflict(commitErr) {
			t.Fatalf("commit failed with %v, want a lock conflict", commitErr)
		}
		if _, ok := f.objectBytes(t, "x1-w", objectKeyOf(change.Content)); ok {
			t.Fatal("the victim commit's object stays")
		}
	case moveErr != nil && commitErr == nil:
		if !dao.IsLockConflict(moveErr) {
			t.Fatalf("move failed with %v, want a lock conflict", moveErr)
		}
		if keys, _ := f.store.Storage.ListObjects(context.Background(), bucketG); len(keys) != 0 {
			t.Fatalf("the victim move's copy stays: %v", keys)
		}
		if row := f.loadFile(t, "x1-x"); row.ParentID != "x1-w" {
			t.Fatalf("the victim move changed the row: %+v", row)
		}
	default:
		t.Fatalf("commit %v, move %v; want exactly one deadlock victim", commitErr, moveErr)
	}
}

// TestMoveLockWaitTimeoutAnswersConflictOnMySQL pins X1 (lock-wait timeout
// cell, review F6): with a one-second session timeout, a move waiting on a
// commit's row lock fails with 1205, as a lock conflict, and leaves no row
// change and no copy; the commit then completes.
func TestMoveLockWaitTimeoutAnswersConflictOnMySQL(t *testing.T) {
	f := moveMySQL(t, "rc153u3_x1_timeout_it", "&innodb_lock_wait_timeout=1")
	f.putObject(t, guardFO, "live/fo", "upload bytes")
	change := guardModify("fo")
	pause := newPausePoint(nth("create", "file_commit_item", "", 1))
	var commitErr error
	commitDone := make(chan struct{})
	go func() {
		defer close(commitDone)
		_, commitErr = f.svc.CreateCommit(pause.ctx(guardCtx(t, guardOwner)), guardFO, guardOwner, "x1", []entity.FileChange{change})
	}()
	<-pause.held
	moveErr := f.files.MoveFiles(guardCtx(t, guardOwner), []string{"fo"}, bucketG, "")
	close(pause.release)
	<-commitDone
	if !dao.IsLockConflict(moveErr) || commitErr != nil {
		t.Fatalf("move %v, commit %v; want the move to time out as a lock conflict and the commit to complete", moveErr, commitErr)
	}
	if keys, _ := f.store.Storage.ListObjects(context.Background(), bucketG); len(keys) != 0 {
		t.Fatalf("the timed-out move left %v", keys)
	}
	if row := f.loadFile(t, "fo"); row.ParentID != guardFO {
		t.Fatalf("the timed-out move changed the row: %+v", row)
	}
}

type failInsertKey struct{}

// TestUploadAndMoveOfOneNameKeepEachOthersBytesOnMySQL pins UP3 (review F3):
// an upload into G holds G's row from its key choice to its insert; a move of
// a File with the same name into G waits for it. The upload's insert fails
// and its rollback releases its own key; the moved File reads its own bytes.
func TestUploadAndMoveOfOneNameKeepEachOthersBytesOnMySQL(t *testing.T) {
	f := moveMySQL(t, "rc153u3_up3_it", "")
	f.putObject(t, guardFO, "live/fo", "moved bytes")
	if err := f.db.Callback().Create().Before("gorm:create").Register("test:fail-insert", func(tx *gorm.DB) {
		if tx.Statement.Context.Value(failInsertKey{}) != nil && tx.Statement.Table == "file" {
			_ = tx.AddError(errInjectedInsert)
		}
	}); err != nil {
		t.Fatal(err)
	}
	// The upload pauses at its insert, after its Put, holding G's row.
	pause := newPausePoint(func(kind string, tx *gorm.DB) bool {
		return kind == "query" && tx.Statement.Table == "file" && strings.Contains(tx.Statement.SQL.String(), "location = ?")
	})
	uploadCtx := context.WithValue(pause.ctx(guardCtx(t, guardOwner)), failInsertKey{}, true)
	var uploadErr, moveErr error
	uploadDone, moveDone := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(uploadDone)
		fh := makeUploadInfoHeader(t, "fo.txt", []byte("upload bytes"))
		_, uploadErr = f.files.UploadFile(uploadCtx, bucketG, []*multipart.FileHeader{fh}, 1<<20)
	}()
	<-pause.held
	go func() {
		defer close(moveDone)
		moveErr = f.files.MoveFiles(guardCtx(t, guardOwner), []string{"fo"}, bucketG, "")
	}()
	waited := awaitLockWait(t, f.db, moveDone)
	close(pause.release)
	<-uploadDone
	<-moveDone
	if !errors.Is(uploadErr, errInjectedInsert) || moveErr != nil || !waited {
		t.Fatalf("upload %v, move %v, move waited %v; want the injected upload failure and the move to succeed after waiting", uploadErr, moveErr, waited)
	}
	if got := f.readThroughFile(t, "fo"); got != "moved bytes" {
		t.Fatalf("moved File reads %q", got)
	}
}

var errInjectedInsert = errors.New("injected upload insert failure")

// TestDedupAndFolderMoveSerialiseOnTheRootOnMySQL pins DD3 (review F4, r2
// R2-1): duplicate "skills" folders K and D under the root, C under D; a move
// of K under C and the dedup run at once, in both orders. The second waits on
// the tenant root row; no parent_id cycle results.
func TestDedupAndFolderMoveSerialiseOnTheRootOnMySQL(t *testing.T) {
	for _, moveFirst := range []bool{true, false} {
		t.Run(map[bool]string{true: "move first", false: "dedup first"}[moveFirst], func(t *testing.T) {
			f := moveMySQL(t, "rc153u3_dd3_it", "")
			local := string(entity.FileSourceLocal)
			for _, row := range []entity.File{
				guardFile("dd3-k", guardRoot, guardTenant, guardOwner, SkillsFolderName, FileTypeFolder, local),
				guardFile("dd3-l", guardRoot, guardTenant, guardOwner, SkillsFolderName, FileTypeFolder, local),
				guardFile("dd3-c", "dd3-l", guardTenant, guardOwner, "c", FileTypeFolder, local),
			} {
				if err := f.db.Create(&row).Error; err != nil {
					t.Fatal(err)
				}
			}
			existing, err := f.files.fileDAO.Query(context.Background(), dao.DB, SkillsFolderName, guardRoot, guardTenant)
			if err != nil || len(existing) != 2 {
				t.Fatalf("precondition: %v, %v", existing, err)
			}
			keep, dup := existing[0].ID, existing[1].ID
			child := "dd3-c"
			if dup != "dd3-l" {
				// Keep the scenario: the kept folder moves under the
				// duplicate's child.
				if err := f.db.Model(&entity.File{}).Where("id = ?", child).Update("parent_id", dup).Error; err != nil {
					t.Fatal(err)
				}
			}
			// The first request pauses right after its root lock.
			pause := newPausePoint(nth("query", "file", "FOR UPDATE", 1))
			move := func(ctx context.Context) error {
				return f.files.MoveFiles(ctx, []string{keep}, child, "")
			}
			dedup := func(ctx context.Context) error {
				return f.files.initSkillsFolder(ctx, guardRoot, guardTenant)
			}
			first, second := move, dedup
			if !moveFirst {
				first, second = dedup, move
			}
			var firstErr, secondErr error
			firstDone, secondDone := make(chan struct{}), make(chan struct{})
			go func() {
				defer close(firstDone)
				firstErr = first(pause.ctx(guardCtx(t, guardOwner)))
			}()
			<-pause.held
			go func() {
				defer close(secondDone)
				secondErr = second(guardCtx(t, guardOwner))
			}()
			waited := awaitLockWait(t, f.db, secondDone)
			close(pause.release)
			<-firstDone
			<-secondDone
			if !waited || firstErr != nil {
				t.Fatalf("first %v, second %v, second waited %v; want the second to wait and the first to succeed", firstErr, secondErr, waited)
			}
			for _, start := range []string{keep, dup, child} {
				var rows []entity.File
				seen := map[string]bool{}
				for current := start; current != ""; {
					if seen[current] {
						t.Fatalf("parent_id cycle through %s", current)
					}
					seen[current] = true
					if err := f.db.Where("id = ?", current).Find(&rows).Error; err != nil {
						t.Fatal(err)
					}
					if len(rows) == 0 || rows[0].ParentID == rows[0].ID {
						break
					}
					current = rows[0].ParentID
				}
			}
		})
	}
}

// TestMoveIntoAFolderDuringItsDeleteOnMySQL pins D12 (review F5): a move of
// fo into G and the delete of G at once, in both orders. Delete first: the
// move waits on G's row and then fails with the folder gone, nothing copied.
// Move first: the delete waits on G's row and then answers folder-not-empty.
// Never a File whose parent row is missing.
func TestMoveIntoAFolderDuringItsDeleteOnMySQL(t *testing.T) {
	for _, deleteFirst := range []bool{true, false} {
		t.Run(map[bool]string{true: "delete first", false: "move first"}[deleteFirst], func(t *testing.T) {
			f := moveMySQL(t, "rc153u3_d12_it", "")
			f.putObject(t, guardFO, "live/fo", "fo bytes")
			// Each side pauses right after its first locking statement on
			// file: the delete's lock of G, the move's lock of its rows.
			pause := newPausePoint(nth("query", "file", "FOR UPDATE", 1))
			move := func(ctx context.Context) error { return f.files.MoveFiles(ctx, []string{"fo"}, bucketG, "") }
			del := func(ctx context.Context) error { return f.files.DeleteFiles(ctx, []string{bucketG}) }
			first, second := move, del
			if deleteFirst {
				first, second = del, move
			}
			var firstErr, secondErr error
			firstDone, secondDone := make(chan struct{}), make(chan struct{})
			go func() {
				defer close(firstDone)
				firstErr = first(pause.ctx(guardCtx(t, guardOwner)))
			}()
			<-pause.held
			f.mover.copies = 0
			go func() {
				defer close(secondDone)
				secondErr = second(guardCtx(t, guardOwner))
			}()
			waited := awaitLockWait(t, f.db, secondDone)
			close(pause.release)
			<-firstDone
			<-secondDone
			if firstErr != nil || secondErr == nil || !waited {
				t.Fatalf("first %v, second %v, second waited %v; want the first to succeed and the second to fail after waiting", firstErr, secondErr, waited)
			}
			if deleteFirst {
				if f.mover.copies != 0 || f.loadFile(t, "fo").ParentID != guardFO {
					t.Fatal("the move into the deleted folder changed something")
				}
			} else if !errors.Is(secondErr, ErrFolderNotEmpty) {
				t.Fatalf("delete err %v, want ErrFolderNotEmpty", secondErr)
			}
			var orphans int64
			if err := f.db.Raw("SELECT COUNT(*) FROM file c LEFT JOIN file p ON p.id = c.parent_id WHERE p.id IS NULL").Scan(&orphans).Error; err != nil {
				t.Fatal(err)
			}
			if orphans != 0 {
				t.Fatalf("%d File rows lost their parent", orphans)
			}
		})
	}
}

// TestCommitAndHistoryDeleteDeadlockAnswersConflictOnMySQL pins the X1 cell
// "commit against folder-history delete" (review r2 R2-1): F's last tree names
// the old sides of X1 and X2 in G's bucket, and only G's own history (items I
// and J) names them. A commit through F share-locks I (X1's old side) and then
// wants J (X2's); the delete of G, paused commit first, deletes its items in
// commit-id order: J, then I. InnoDB aborts one side. A commit victim answers
// a lock conflict and leaves no commit and no object; a delete victim keeps G
// with its history and the commit records both old sides.
func TestCommitAndHistoryDeleteDeadlockAnswersConflictOnMySQL(t *testing.T) {
	f := moveMySQL(t, "rc153u3_x1_history_it", "")
	local := string(entity.FileSourceLocal)
	for _, row := range []entity.File{
		guardFile("x1h-1", guardFO, guardTenant, guardOwner, "x1.txt", "txt", local),
		guardFile("x1h-2", guardFO, guardTenant, guardOwner, "x2.txt", "txt", local),
	} {
		if err := f.db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
	}
	h1, h2 := contentHash("old one"), contentHash("old two")
	f.putObject(t, bucketG, objectKeyOf("old one"), "old one")
	f.putObject(t, bucketG, objectKeyOf("old two"), "old two")
	f.seedCommit(t, "x1h-f", guardFO, `{"x1h-1":{"hash":"`+h1+`","location":".objects/`+h1+`","bucket":"folder-g","name":"x1.txt","status":"1","parent_id":"folder-o"},`+
		`"x1h-2":{"hash":"`+h2+`","location":".objects/`+h2+`","bucket":"folder-g","name":"x2.txt","status":"1","parent_id":"folder-o"}}`)
	g := bucketG
	// J's commit sorts before I's, so the delete locks J first.
	f.seedCommit(t, "c-g-a", bucketG, `{}`)
	f.seedCommit(t, "c-g-b", bucketG, `{}`)
	for _, item := range []entity.FileCommitItem{
		{ID: "item-j", CommitID: "c-g-a", FileID: "gj", Operation: "add", NewHash: &h2, NewBucket: &g},
		{ID: "item-i", CommitID: "c-g-b", FileID: "gi", Operation: "add", NewHash: &h1, NewBucket: &g},
	} {
		if err := f.db.Create(&item).Error; err != nil {
			t.Fatal(err)
		}
	}
	changes := []entity.FileChange{
		{FileID: "x1h-1", FileName: "x1.txt", Operation: "modify", Content: "new one"},
		{FileID: "x1h-2", FileName: "x2.txt", Operation: "modify", Content: "new two"},
	}
	// The commit pauses after its first share lock on an item (I).
	pause := newPausePoint(nth("query", "file_commit_item", "FOR SHARE", 1))
	var commitErr, deleteErr error
	commitDone, deleteDone := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(commitDone)
		_, commitErr = f.svc.CreateCommit(pause.ctx(guardCtx(t, guardOwner)), guardFO, guardOwner, "x1 history", changes)
	}()
	<-pause.held
	go func() {
		defer close(deleteDone)
		deleteErr = f.deleteIDs(t, bucketG)
	}()
	if !awaitLockWait(t, f.db, deleteDone) {
		t.Fatalf("the delete did not wait for the commit's share lock: %v", deleteErr)
	}
	close(pause.release)
	<-commitDone
	<-deleteDone
	var newCommits int64
	f.db.Model(&entity.FileCommit{}).Where("folder_id = ? AND id <> ?", guardFO, "x1h-f").Count(&newCommits)
	switch {
	case dao.IsLockConflict(commitErr) && deleteErr == nil:
		if newCommits != 0 {
			t.Fatal("the victim commit left a commit row")
		}
		if _, ok := f.objectBytes(t, guardFO, objectKeyOf("new one")); ok {
			t.Fatal("the victim commit's object stays")
		}
	case dao.IsLockConflict(deleteErr) && commitErr == nil:
		if !f.rowExists(t, bucketG) {
			t.Fatal("the victim delete removed G")
		}
		var items int64
		f.db.Model(&entity.FileCommitItem{}).Where("id IN ?", []string{"item-i", "item-j"}).Count(&items)
		if items != 2 || newCommits != 1 {
			t.Fatalf("G's items %d, new commits %d; want G's history kept and the commit done", items, newCommits)
		}
	default:
		t.Fatalf("commit %v, delete %v; want exactly one lock-conflict victim", commitErr, deleteErr)
	}
}
