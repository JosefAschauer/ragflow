//go:build integration

package file

import (
	"context"
	"sync"
	"testing"
	"time"

	"ragflow/internal/entity"

	"gorm.io/gorm"
)

type headPauseKey struct{}

// headPause stops the commit whose context carries it after its second
// file_commit read (the in-transaction head), also when that read found no
// commit (the shared pause points skip statements that end in an error, and
// a folder without history answers record-not-found).
type headPause struct {
	mu      sync.Mutex
	reads   int
	held    chan struct{}
	release chan struct{}
}

// TestCommitsOnTwoEmptyFoldersBothSucceedOnMySQL pins RC-158's head read
// (docs/develop/audits/rc158_171_172_tx_20261127/design.md U1, sol r2 R2-1):
// two commits on two different folders without history are each paused right
// after their in-transaction head read, then go on to insert their commit
// rows. The head read is a plain read, so it holds no gap lock on the
// file_commit folder_id index and neither insert waits for the other: both
// succeed (a locking head read deadlocked them at their inserts).
func TestCommitsOnTwoEmptyFoldersBothSucceedOnMySQL(t *testing.T) {
	f := moveMySQL(t, "rc158_two_folders_it", "")
	if err := f.db.Callback().Query().After("gorm:query").Register("test:rc158-head-pause", func(tx *gorm.DB) {
		p, ok := tx.Statement.Context.Value(headPauseKey{}).(*headPause)
		if !ok || tx.Statement.Table != "file_commit" {
			return
		}
		p.mu.Lock()
		p.reads++
		second := p.reads == 2
		p.mu.Unlock()
		if !second {
			return
		}
		close(p.held)
		select {
		case <-p.release:
		case <-time.After(60 * time.Second):
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = f.db.Callback().Query().Remove("test:rc158-head-pause") })

	pauseO := &headPause{held: make(chan struct{}), release: make(chan struct{})}
	pauseM := &headPause{held: make(chan struct{}), release: make(chan struct{})}
	releaseAll := sync.OnceFunc(func() { close(pauseO.release); close(pauseM.release) })
	t.Cleanup(releaseAll)
	var errO, errM error
	doneO, doneM := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(doneO)
		ctx := context.WithValue(guardCtx(t, guardOwner), headPauseKey{}, pauseO)
		_, errO = f.svc.CreateCommit(ctx, guardFO, guardOwner, "rc158 o", []entity.FileChange{guardModify("fo")})
	}()
	go func() {
		defer close(doneM)
		ctx := context.WithValue(guardCtx(t, guardMember), headPauseKey{}, pauseM)
		_, errM = f.svc.CreateCommit(ctx, guardFM, guardMember, "rc158 m", []entity.FileChange{guardModify("fm")})
	}()
	for _, w := range []struct {
		name string
		held <-chan struct{}
		done <-chan struct{}
		err  *error
	}{{"folder-o", pauseO.held, doneO, &errO}, {"folder-m", pauseM.held, doneM, &errM}} {
		select {
		case <-w.held:
		case <-w.done:
			t.Fatalf("the commit on %s ended before its head read: %v", w.name, *w.err)
		case <-time.After(30 * time.Second):
			t.Fatalf("the commit on %s never reached its head read", w.name)
		}
	}
	releaseAll()
	<-doneO
	<-doneM
	if errO != nil || errM != nil {
		t.Fatalf("commit on folder-o = %v, on folder-m = %v; want both to succeed", errO, errM)
	}
	for _, folder := range []string{guardFO, guardFM} {
		var n int64
		if err := f.db.Model(&entity.FileCommit{}).Where("folder_id = ?", folder).Count(&n).Error; err != nil || n != 1 {
			t.Fatalf("commits of %s = %d, %v; want 1", folder, n, err)
		}
	}
}
