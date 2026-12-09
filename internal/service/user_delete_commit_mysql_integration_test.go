//go:build integration

// package service_test: the commit side (service/file) imports package service.
package service_test

import (
	"context"
	"sync"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service"
	"ragflow/internal/service/file"
	"ragflow/internal/storage"

	"gorm.io/gorm"
)

type c15PauseKey struct{}

// c15Pause stops the request whose context carries it after its first query
// on table whose SQL holds lock, until release closes.
type c15Pause struct {
	table, lock string
	once        sync.Once
	held        chan struct{}
	release     chan struct{}
}

// TestCommitAdmissionDuringUserDeleteOnMySQL pins C15 (RC-153 unit 3,
// review r1 F2): user-1's commit on user-2's folder F holds the only row that
// names (F, S), item I1; user-2 commits a modify of X through F, whose old
// side is (F, S). Both orders: the commit admits I1 first (the delete waits,
// then its release keeps S for the commit's new item), or the delete locks I1
// first (the commit's admission waits, then finds no namer and records no old
// side, and the delete's release removes S). Never a committed old side for a
// removed object.
func TestCommitAdmissionDuringUserDeleteOnMySQL(t *testing.T) {
	for _, commitFirst := range []bool{true, false} {
		t.Run(map[bool]string{true: "commit first", false: "delete first"}[commitFirst], func(t *testing.T) {
			testCommitAdmissionDuringUserDelete(t, commitFirst)
		})
	}
}

func testCommitAdmissionDuringUserDelete(t *testing.T, commitFirst bool) {
	db := mysqltest.Open(t, "rc153u3_c15_it", "")
	if err := db.AutoMigrate(service.UserDeletionTables()...); err != nil {
		t.Fatal(err)
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })
	pause := func(tx *gorm.DB) {
		p, ok := tx.Statement.Context.Value(c15PauseKey{}).(*c15Pause)
		if !ok || tx.Error != nil || tx.Statement.Table != p.table || !containsFold(tx.Statement.SQL.String(), p.lock) {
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
	if err := db.Callback().Query().After("gorm:query").Register("test:c15-pause", pause); err != nil {
		t.Fatal(err)
	}
	store := storage.NewMemoryStorage()
	factory := storage.GetStorageFactory()
	previousStore := factory.GetStorage()
	factory.SetStorage(store)
	t.Cleanup(func() { factory.SetStorage(previousStore) })

	exec := func(query string, args ...any) {
		t.Helper()
		if err := db.Exec(query, args...).Error; err != nil {
			t.Fatalf("seed: %v", err)
		}
	}
	exec("INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-1", "user@example.com", "User", "0", "1", "0")
	exec("INSERT INTO user (id, email, nickname, is_active, is_authenticated, is_anonymous) VALUES (?, ?, ?, ?, ?, ?)", "user-2", "other@example.com", "Other", "1", "1", "0")
	for _, owner := range [][2]string{{"user-1", "t1"}, {"user-2", "t2"}} {
		exec("INSERT INTO tenant (id, parser_ids) VALUES (?, ?)", owner[1], "general")
		exec("INSERT INTO user_tenant (id, user_id, tenant_id, role, invited_by, status) VALUES (?, ?, ?, ?, ?, ?)", "owner-"+owner[0], owner[0], owner[1], "owner", owner[0], "1")
	}
	exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, type, source_type) VALUES (?, ?, ?, ?, ?, ?, ?)", "R2", "R2", "t2", "user-2", "/", "folder", "")
	exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, type, source_type) VALUES (?, ?, ?, ?, ?, ?, ?)", "F", "R2", "t2", "user-2", "F", "folder", "")
	exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, location, type, source_type, size) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", "X", "F", "t2", "user-2", "x.txt", "live/x", "txt", "", 3)
	const hash = "c150000000000000000000000000000000000000000000000000000000000000"
	key := dao.FileObjectKeyPrefix + hash
	if err := store.Put(t.Context(), "F", key, []byte("old version")); err != nil {
		t.Fatal(err)
	}
	tree := `{"X":{"hash":"` + hash + `","location":"` + key + `","bucket":"F","name":"x.txt","size":11,"status":"1","parent_id":"F"}}`
	exec("INSERT INTO file_commit (id, folder_id, author_id, message, file_count, tree_state, create_time) VALUES (?, ?, ?, ?, ?, ?, ?)", "c1", "F", "user-1", "m", 1, tree, 1)
	exec("INSERT INTO file_commit_item (id, commit_id, file_id, operation, new_hash, new_bucket, new_location) VALUES (?, ?, ?, ?, ?, ?, ?)", "I1", "c1", "X", "add", hash, "F", key)

	commitCtx := permission.WithIdentity(t.Context(), "user-2", "t2")
	change := entity.FileChange{FileID: "X", FileName: "x.txt", Operation: "modify", Content: "new version"}
	runCommit := func(ctx context.Context) (*entity.FileCommit, error) {
		return file.NewFileCommitService().CreateCommit(ctx, "F", "user-2", "c15", []entity.FileChange{change})
	}
	runDelete := func(ctx context.Context) error {
		_, _, err := service.DeleteUserOver(ctx, service.NewDeletionEngine(), store, "user@example.com")
		return err
	}

	var commit *entity.FileCommit
	var commitErr, deleteErr error
	firstDone, secondDone := make(chan struct{}), make(chan struct{})
	var p *c15Pause
	if commitFirst {
		// The commit pauses right after its share lock on I1.
		p = &c15Pause{table: "file_commit_item", lock: "FOR SHARE", held: make(chan struct{}), release: make(chan struct{})}
		go func() {
			defer close(firstDone)
			commit, commitErr = runCommit(context.WithValue(commitCtx, c15PauseKey{}, p))
		}()
		c15AwaitPause(t, p, firstDone, "the commit's share lock on I1")
		go func() {
			defer close(secondDone)
			deleteErr = runDelete(t.Context())
		}()
	} else {
		// The delete pauses right after its exclusive lock on I1.
		p = &c15Pause{table: "file_commit_item", lock: "FOR UPDATE", held: make(chan struct{}), release: make(chan struct{})}
		go func() {
			defer close(firstDone)
			deleteErr = runDelete(context.WithValue(t.Context(), c15PauseKey{}, p))
		}()
		c15AwaitPause(t, p, firstDone, "the delete's exclusive lock on I1")
		go func() {
			defer close(secondDone)
			commit, commitErr = runCommit(commitCtx)
		}()
	}
	waited := mysqltest.AwaitLockWait(t, db, secondDone)
	close(p.release)
	c15AwaitDone(t, firstDone, "the first request")
	c15AwaitDone(t, secondDone, "the second request")
	if commitErr != nil || deleteErr != nil || !waited {
		t.Fatalf("commit %v, delete %v, second waited %v; want both to succeed after a wait", commitErr, deleteErr, waited)
	}
	var item entity.FileCommitItem
	if err := db.Where("commit_id = ? AND file_id = ?", commit.ID, "X").Take(&item).Error; err != nil {
		t.Fatal(err)
	}
	exists, err := store.ObjectExists(t.Context(), "F", key)
	if err != nil {
		t.Fatal(err)
	}
	recorded := item.OldHash != nil && item.OldBucket != nil
	if commitFirst && (!recorded || !exists) {
		t.Fatalf("old side recorded %v, object present %v; want the commit's old side and the object kept", recorded, exists)
	}
	if !commitFirst && (recorded || exists) {
		t.Fatalf("old side recorded %v, object present %v; want no old side and the object released", recorded, exists)
	}
}

func containsFold(s, sub string) bool {
	for i := 0; i+len(sub) <= len(s); i++ {
		if s[i:i+len(sub)] == sub {
			return true
		}
	}
	return false
}

// c15AwaitPause waits until the first request pauses at its lock. A request
// that finishes without taking the lock, or a pause that does not come within
// 60 s, fails the pin with a message (a mutant that drops the lock must fail
// here, not hang until the test binary's timeout).
func c15AwaitPause(t *testing.T, p *c15Pause, done <-chan struct{}, lock string) {
	t.Helper()
	select {
	case <-p.held:
	case <-done:
		t.Fatalf("the first request finished without pausing after %s: it never took that lock", lock)
	case <-time.After(60 * time.Second):
		close(p.release)
		t.Fatalf("the first request did not reach %s within 60 s", lock)
	}
}

// c15AwaitDone waits up to 90 s for a request to finish.
func c15AwaitDone(t *testing.T, done <-chan struct{}, what string) {
	t.Helper()
	select {
	case <-done:
	case <-time.After(90 * time.Second):
		t.Fatalf("%s did not finish within 90 s after the release", what)
	}
}
