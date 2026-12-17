//go:build integration

package knowledge_compile

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"sync"
	"testing"
	"time"

	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
)

// RC-787 U1 pins on real MySQL, on the throwaway database of
// docker/go-lab-mysql-it.sh through mysqltest.Open. Each pin owns its hook; every
// wait is bounded.

func rc787OpenMySQL(t *testing.T, params string) *gorm.DB {
	t.Helper()
	db := mysqltest.Open(t, "rc787_it", params)
	if err := db.AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{},
		&entity.WikiDocumentDirty{}); err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	return db
}

func rc787Await(t *testing.T, ch <-chan struct{}, within time.Duration, what string) {
	t.Helper()
	select {
	case <-ch:
	case <-time.After(within):
		t.Fatalf("%s: not reached within %v", what, within)
	}
}

func rc787SeedDirty(t *testing.T, db *gorm.DB, doc, dataset, state, owner string, expires *time.Time) {
	t.Helper()
	if err := db.Create(&entity.WikiDocumentDirty{DocumentID: doc, DatasetID: dataset, TenantID: "tenant", Revision: 1,
		AffectedChunkIDs: "[]", RunAfter: time.Now().Add(-time.Minute), State: state, ClaimOwner: owner, ClaimExpiresAt: expires}).Error; err != nil {
		t.Fatal(err)
	}
}

func rc787DirtyRow(t *testing.T, db *gorm.DB, doc string) entity.WikiDocumentDirty {
	t.Helper()
	var row entity.WikiDocumentDirty
	if err := db.Where("document_id = ?", doc).First(&row).Error; err != nil {
		t.Fatalf("load the dirty row %s: %v", doc, err)
	}
	return row
}

// L4m: L4 on MySQL.
func TestRC787L4m_WithDatasetLockOnAMissingRowLeavesNoRow(t *testing.T) {
	db := rc787OpenMySQL(t, "")
	s := newScheduler(db, nil, "worker", time.Minute)
	const missing = "kb-l4m"
	err := s.WithDatasetLock(t.Context(), missing, func(string) error { return errClaimSuperseded })
	if !errors.Is(err, errClaimSuperseded) {
		t.Fatalf("WithDatasetLock = %v, want the refusal of fn", err)
	}
	if n := rc787Count(t, db, &entity.KnowledgeCompileDataset{}, missing); n != 0 {
		t.Fatalf("scheduling rows after a refused WithDatasetLock = %d, want 0", n)
	}
}

// K1: a take and a Finish in the same wall-clock second give no false "lost".
// The lease clock is frozen on a whole second, so the touch writes the value
// the take wrote; a touch that decided by RowsAffected would read 0 changed rows
// (MySQL reports changed rows, not matched rows).
func TestRC787K1_TakeThenFinishInOneSecondIsNotLost(t *testing.T) {
	db := rc787OpenMySQL(t, "")
	seedKnowledgebases(t, db, "kb-k1")
	fixed := time.Now().Truncate(time.Second)
	previous := leaseNow
	leaseNow = func() time.Time { return fixed }
	t.Cleanup(func() { leaseNow = previous })
	token, err := BeginDeleteLease(t.Context(), "kb-k1")
	if err != nil || token == "" {
		t.Fatalf("BeginDeleteLease = %q, %v", token, err)
	}
	before := rc787Row(t, db, "kb-k1")
	k, _ := NewDeleteLeaseKeeper(t.Context())
	t.Cleanup(func() { _ = k.Release(context.Background()) })
	k.Add("kb-k1", token)
	if err := k.Finish(t.Context()); err != nil {
		t.Fatalf("Finish in the second of the take = %v, want nil", err)
	}
	after := rc787Row(t, db, "kb-k1")
	if after.ClaimToken != token || after.ClaimExpiresAt == nil || !after.ClaimExpiresAt.Equal(*before.ClaimExpiresAt) {
		t.Fatalf("fixture: the touch changed the row (%v -> %v); it must write the value the take wrote", before.ClaimExpiresAt, after.ClaimExpiresAt)
	}
}

// W6: a revoke against a transaction holding the dataset's dirty rows in the
// opposite order ends in a lock conflict mapped to ErrDatasetLeaseBusy, bounded.
func TestRC787W6_RevokeLockConflictIsBusy(t *testing.T) {
	const dataset = "ds-w6"
	seed := func(t *testing.T, db *gorm.DB) {
		live := time.Now().Add(time.Hour)
		rc787SeedDirty(t, db, "doc-a", dataset, entity.WikiDirtyStateRunning, "worker", &live)
		rc787SeedDirty(t, db, "doc-b", dataset, entity.WikiDirtyStatePending, "", nil)
	}
	requireUntouched := func(t *testing.T, db *gorm.DB) {
		t.Helper()
		if row := rc787DirtyRow(t, db, "doc-a"); row.State != entity.WikiDirtyStateRunning || row.ClaimOwner != "worker" {
			t.Errorf("a failed revoke changed doc-a: %s/%q, want running/worker", row.State, row.ClaimOwner)
		}
	}

	t.Run("deadlock", func(t *testing.T) {
		db := rc787OpenMySQL(t, "")
		seed(t, db)
		if err := db.Exec("CREATE TABLE rc787_scratch (id INT PRIMARY KEY)").Error; err != nil {
			t.Fatal(err)
		}
		// The holder is the heavier transaction (many undo records), so the engine
		// rolls the revoke back as the deadlock victim.
		var values []string
		for i := 1; i <= 300; i++ {
			values = append(values, fmt.Sprintf("(%d)", i))
		}
		holder := db.Begin()
		t.Cleanup(func() { holder.Rollback() })
		if err := holder.Exec("INSERT INTO rc787_scratch VALUES " + strings.Join(values, ",")).Error; err != nil {
			t.Fatal(err)
		}
		if err := holder.Exec("UPDATE wiki_document_dirty SET error_msg = 'held' WHERE document_id = 'doc-b'").Error; err != nil {
			t.Fatal(err)
		}
		ctx, cancel := context.WithTimeout(t.Context(), 30*time.Second)
		defer cancel()
		revoked := make(chan error, 1)
		revokeDone := make(chan struct{})
		go func() {
			defer close(revokeDone)
			revoked <- RevokeWikiDirtyClaims(ctx, dataset)
		}()
		if !mysqltest.AwaitLockWait(t, db, revokeDone) {
			t.Fatal("the revoke did not wait for the row the holder keeps")
		}
		var locked []string
		if err := holder.Raw("SELECT document_id FROM wiki_document_dirty WHERE document_id = 'doc-a' FOR UPDATE").Scan(&locked).Error; err != nil {
			t.Fatalf("the holder was chosen as the deadlock victim (%v): the fixture cannot force the revoke to lose", err)
		}
		rc787Await(t, revokeDone, 20*time.Second, "the revoke after the deadlock")
		if err := <-revoked; !errors.Is(err, ErrDatasetLeaseBusy) {
			t.Fatalf("RevokeWikiDirtyClaims against a deadlock = %v, want ErrDatasetLeaseBusy", err)
		}
		holder.Rollback()
		requireUntouched(t, db)
	})

	t.Run("lock wait timeout", func(t *testing.T) {
		db := rc787OpenMySQL(t, "&innodb_lock_wait_timeout=1")
		seed(t, db)
		holder := db.Begin()
		t.Cleanup(func() { holder.Rollback() })
		if err := holder.Exec("UPDATE wiki_document_dirty SET error_msg = 'held' WHERE document_id = 'doc-b'").Error; err != nil {
			t.Fatal(err)
		}
		ctx, cancel := context.WithTimeout(t.Context(), 20*time.Second)
		defer cancel()
		started := time.Now()
		err := RevokeWikiDirtyClaims(ctx, dataset)
		if !errors.Is(err, ErrDatasetLeaseBusy) {
			t.Fatalf("RevokeWikiDirtyClaims against a held row = %v, want ErrDatasetLeaseBusy", err)
		}
		if elapsed := time.Since(started); elapsed > 15*time.Second {
			t.Errorf("the revoke took %v, want a bounded wait", elapsed)
		}
		holder.Rollback()
		requireUntouched(t, db)
	})
}

// W7: the claim holds a pending row FOR UPDATE when the revoke starts. The revoke
// waits, then resets the row the claim just marked running, so the claimed
// worker's owner check (running, under its owner) refuses its write and publish.
func TestRC787W7_RevokeWaitsForTheClaimAndResetsTheRow(t *testing.T) {
	const dataset = "ds-w7"
	db := rc787OpenMySQL(t, "")
	seedKnowledgebases(t, db, dataset)
	rc787SeedDirty(t, db, "doc-a", dataset, entity.WikiDirtyStatePending, "", nil)

	locked, proceed := make(chan struct{}), make(chan struct{})
	var lockedOnce, proceedOnce sync.Once
	openProceed := func() { proceedOnce.Do(func() { close(proceed) }) }
	wikiDirtyClaimHook = func() {
		lockedOnce.Do(func() { close(locked) })
		<-proceed
	}
	t.Cleanup(func() { openProceed(); wikiDirtyClaimHook = nil })

	var claimed entity.WikiDocumentDirty
	var claimOK bool
	var claimErr error
	claimDone := make(chan struct{})
	go func() {
		defer close(claimDone)
		claimed, claimOK, claimErr = claimWikiDirty(t.Context(), db, "worker")
	}()
	rc787Await(t, locked, 15*time.Second, "the claim holding the pending row")

	// The lease commits after the claim's lease read: the claim missed it.
	if token, err := BeginDeleteLease(t.Context(), dataset); err != nil || token == "" {
		t.Fatalf("BeginDeleteLease = %q, %v", token, err)
	}
	revokeDone := make(chan struct{})
	var revokeErr error
	go func() {
		defer close(revokeDone)
		revokeErr = RevokeWikiDirtyClaims(t.Context(), dataset)
	}()
	if !mysqltest.AwaitLockWait(t, db, revokeDone) {
		t.Fatal("the revoke did not wait for the row the claim holds")
	}
	openProceed()
	rc787Await(t, claimDone, 15*time.Second, "the claim finishing")
	rc787Await(t, revokeDone, 15*time.Second, "the revoke finishing")
	if claimErr != nil || !claimOK || claimed.DocumentID != "doc-a" {
		t.Fatalf("claim = %q ok %v err %v, want doc-a claimed", claimed.DocumentID, claimOK, claimErr)
	}
	if revokeErr != nil {
		t.Fatalf("RevokeWikiDirtyClaims = %v", revokeErr)
	}
	row := rc787DirtyRow(t, db, "doc-a")
	if row.State != entity.WikiDirtyStatePending || row.ClaimOwner != "" || row.ClaimExpiresAt != nil {
		t.Fatalf("row after the claim and the revoke = %s/%q/%v, want pending with no claim: the claimed worker's owner check refuses its write",
			row.State, row.ClaimOwner, row.ClaimExpiresAt)
	}
}

// G3: a transaction holds the knowledgebase delete uncommitted; a publish to a
// dataset without a scheduling row waits on it, then creates nothing.
func TestRC787G3_PublishWaitsForTheKnowledgebaseDelete(t *testing.T) {
	const dataset = "kb-g3"
	db := rc787OpenMySQL(t, "")
	seedKnowledgebases(t, db, dataset)
	s := newScheduler(db, nil, "worker", time.Minute)
	del := db.Begin()
	t.Cleanup(func() { del.Rollback() })
	if err := del.Exec("DELETE FROM knowledgebase WHERE id = ?", dataset).Error; err != nil {
		t.Fatal(err)
	}
	var pubErr error
	pubDone := make(chan struct{})
	go func() {
		defer close(pubDone)
		pubErr = s.Publish(t.Context(), "tenant", dataset, "d1", string(EventTypeCompleted), []string{"wiki"}, nil)
	}()
	if !mysqltest.AwaitLockWait(t, db, pubDone) {
		t.Fatal("the publish did not wait for the uncommitted knowledgebase delete")
	}
	if err := del.Commit().Error; err != nil {
		t.Fatal(err)
	}
	rc787Await(t, pubDone, 15*time.Second, "the publish after the delete commits")
	if pubErr != nil {
		t.Fatalf("Publish after the knowledgebase delete = %v, want nil", pubErr)
	}
	if n := rc787Count(t, db, &entity.KnowledgeCompileDataset{}, dataset); n != 0 {
		t.Errorf("scheduling rows = %d, want 0", n)
	}
	if n := rc787Count(t, db, &entity.KnowledgeCompileBacklog{}, dataset); n != 0 {
		t.Errorf("backlog entries = %d, want 0", n)
	}
}

// G5: a phase-1 publish to an existing scheduling row, waiting on a held row,
// takes no knowledgebase lock: a counter update on the knowledgebase row commits
// while the publish waits.
func TestRC787G5_PhaseOnePublishTakesNoKnowledgebaseLock(t *testing.T) {
	const dataset = "kb-g5"
	db := rc787OpenMySQL(t, "")
	seedKnowledgebases(t, db, dataset)
	if err := db.Create(&entity.KnowledgeCompileDataset{DatasetID: dataset, TenantID: "tenant"}).Error; err != nil {
		t.Fatal(err)
	}
	s := newScheduler(db, nil, "worker", time.Minute)
	holder := db.Begin()
	t.Cleanup(func() { holder.Rollback() })
	var held []string
	if err := holder.Raw("SELECT dataset_id FROM knowledge_compile_docs WHERE dataset_id = ? FOR UPDATE", dataset).Scan(&held).Error; err != nil {
		t.Fatal(err)
	}
	var pubErr error
	pubDone := make(chan struct{})
	go func() {
		defer close(pubDone)
		pubErr = s.Publish(t.Context(), "tenant", dataset, "d1", string(EventTypeCompleted), []string{"wiki"}, nil)
	}()
	if !mysqltest.AwaitLockWait(t, db, pubDone) {
		t.Fatal("the publish did not wait for the held scheduling row")
	}
	counter := db.Connection(func(conn *gorm.DB) error {
		if err := conn.Exec("SET SESSION innodb_lock_wait_timeout = 3").Error; err != nil {
			return err
		}
		defer conn.Exec("SET SESSION innodb_lock_wait_timeout = DEFAULT")
		return conn.Exec("UPDATE knowledgebase SET doc_num = doc_num + 1 WHERE id = ?", dataset).Error
	})
	if counter != nil {
		t.Errorf("the knowledgebase counter update was blocked by the waiting publish: %v", counter)
	}
	if err := holder.Commit().Error; err != nil {
		t.Fatal(err)
	}
	rc787Await(t, pubDone, 15*time.Second, "the publish after the holder commits")
	if pubErr != nil {
		t.Fatalf("Publish = %v", pubErr)
	}
	if n := rc787Count(t, db, &entity.KnowledgeCompileBacklog{}, dataset); n != 1 {
		t.Errorf("backlog entries = %d, want 1", n)
	}
}

// G6: two concurrent first publishes for one dataset give one scheduling row and
// two backlog entries, with nil errors. A third transaction forces a deadlock the
// engine detects between the phase-2 steps of the first publisher to get there:
// it keeps the gap of the missing row and waits for the knowledgebase row the
// publisher holds shared, while the publisher's insert waits for the gap. The
// publisher is the victim; the retry of the whole publish absorbs it.
func TestRC787G6_ConcurrentFirstPublishesRetryADeadlock(t *testing.T) {
	const dataset = "kb-g6"
	db := rc787OpenMySQL(t, "")
	seedKnowledgebases(t, db, dataset)
	if err := db.Exec("CREATE TABLE rc787_scratch (id INT PRIMARY KEY)").Error; err != nil {
		t.Fatal(err)
	}
	var values []string
	for i := 1; i <= 300; i++ {
		values = append(values, fmt.Sprintf("(%d)", i))
	}
	rival := db.Begin()
	t.Cleanup(func() { rival.Rollback() })
	if err := rival.Exec("INSERT INTO rc787_scratch VALUES " + strings.Join(values, ",")).Error; err != nil {
		t.Fatal(err)
	}
	var gap []string
	if err := rival.Raw("SELECT dataset_id FROM knowledge_compile_docs WHERE dataset_id = ? FOR UPDATE", dataset).Scan(&gap).Error; err != nil {
		t.Fatal(err)
	}

	var hookOnce sync.Once
	hookRan := make(chan struct{})
	rivalDone := make(chan struct{})
	rivalErrs := make(chan error, 2)
	publishPhase2Hook = func() {
		hookOnce.Do(func() {
			close(hookRan)
			go func() {
				defer close(rivalDone)
				rivalErrs <- rival.Exec("UPDATE knowledgebase SET doc_num = doc_num + 1 WHERE id = ?", dataset).Error
				rivalErrs <- rival.Commit().Error
			}()
			if !mysqltest.AwaitLockWait(t, db, rivalDone) {
				t.Error("the rival did not wait for the knowledgebase row the publisher holds shared")
			}
		})
	}
	t.Cleanup(func() { publishPhase2Hook = nil })

	s := newScheduler(db, nil, "worker", time.Minute)
	errs := make(chan error, 2)
	for i := range 2 {
		go func() {
			errs <- s.Publish(t.Context(), "tenant", dataset, fmt.Sprintf("d%d", i), string(EventTypeCompleted), []string{"wiki"}, nil)
		}()
	}
	for range 2 {
		select {
		case err := <-errs:
			if err != nil {
				t.Errorf("Publish = %v, want nil", err)
			}
		case <-time.After(60 * time.Second):
			t.Fatal("a publish did not return within 60s")
		}
	}
	select {
	case <-hookRan:
	default:
		t.Fatal("fixture: the phase-2 hook never ran")
	}
	rc787Await(t, rivalDone, 20*time.Second, "the rival finishing")
	for _, what := range []string{"Exec", "Commit"} {
		if err := <-rivalErrs; err != nil {
			t.Errorf("the rival's %s failed (a deadlock victim would pass without any retry): %v", what, err)
		}
	}
	if n := rc787Count(t, db, &entity.KnowledgeCompileDataset{}, dataset); n != 1 {
		t.Errorf("scheduling rows = %d, want 1", n)
	}
	if n := rc787Count(t, db, &entity.KnowledgeCompileBacklog{}, dataset); n != 2 {
		t.Errorf("backlog entries = %d, want 2", n)
	}
}

// L6m: a take for a dataset with no scheduling row waits for an uncommitted
// knowledgebase delete (phase 2 reads the row under a lock), then answers
// ErrDatasetGone and creates no scheduling row.
func TestRC787L6m_TakeWaitsForTheKnowledgebaseDelete(t *testing.T) {
	const dataset = "kb-l6m"
	db := rc787OpenMySQL(t, "")
	seedKnowledgebases(t, db, dataset)
	del := db.Begin()
	t.Cleanup(func() { del.Rollback() })
	if err := del.Exec("DELETE FROM knowledgebase WHERE id = ?", dataset).Error; err != nil {
		t.Fatal(err)
	}
	var token string
	var takeErr error
	takeDone := make(chan struct{})
	go func() {
		defer close(takeDone)
		token, takeErr = BeginDeleteLease(t.Context(), dataset)
	}()
	if !mysqltest.AwaitLockWait(t, db, takeDone) {
		t.Fatal("the take did not wait for the uncommitted knowledgebase delete")
	}
	if err := del.Commit().Error; err != nil {
		t.Fatal(err)
	}
	rc787Await(t, takeDone, 15*time.Second, "the take after the delete commits")
	if !errors.Is(takeErr, ErrDatasetGone) || token != "" {
		t.Fatalf("BeginDeleteLease after the knowledgebase delete = %q, %v; want an empty token and ErrDatasetGone", token, takeErr)
	}
	if n := rc787Count(t, db, &entity.KnowledgeCompileDataset{}, dataset); n != 0 {
		t.Errorf("scheduling rows = %d, want 0", n)
	}
}

// L7m: another delete takes the dataset between the two phases of a first take.
// Phase 2 checks the row it reads back: the take is busy and the other lease is
// not overwritten.
func TestRC787L7m_PhaseTwoRefusesALeaseTakenBetweenThePhases(t *testing.T) {
	const dataset = "kb-l7m"
	db := rc787OpenMySQL(t, "")
	seedKnowledgebases(t, db, dataset)
	expires := time.Now().Add(time.Hour).Truncate(time.Second)
	const otherToken = "other-token"
	runs := 0
	beginLeasePhase2Hook = func() {
		runs++
		if runs > 1 {
			return
		}
		if err := db.Create(&entity.KnowledgeCompileDataset{DatasetID: dataset, TenantID: "tenant",
			ClaimOwner: DeleteLeaseOwnerPrefix + "other", ClaimToken: otherToken, ClaimExpiresAt: &expires}).Error; err != nil {
			t.Errorf("commit the other lease between the phases: %v", err)
		}
	}
	t.Cleanup(func() { beginLeasePhase2Hook = nil })
	token, err := BeginDeleteLease(t.Context(), dataset)
	if !errors.Is(err, ErrDatasetLeaseBusy) || token != "" {
		t.Fatalf("BeginDeleteLease over a lease taken between the phases = %q, %v; want an empty token and ErrDatasetLeaseBusy", token, err)
	}
	row := rc787Row(t, db, dataset)
	if row.ClaimOwner != DeleteLeaseOwnerPrefix+"other" || row.ClaimToken != otherToken ||
		row.ClaimExpiresAt == nil || !row.ClaimExpiresAt.Equal(expires) {
		t.Fatalf("the other lease changed: %q/%q/%v, want delete:other/%s/%v", row.ClaimOwner, row.ClaimToken, row.ClaimExpiresAt, otherToken, expires)
	}
}
