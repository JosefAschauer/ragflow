package knowledge_compile

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/entity"
)

// RC-650 R713: what processWikiDirty does with the row once the compiler answers. A
// compiler that returns nil ends the row; an error re-pends it one debounce ahead, which
// is the loop RC-713 named when the unbound dirty compile errored on every run.

func r713ClaimedRow(t *testing.T) (*gorm.DB, entity.WikiDocumentDirty) {
	t.Helper()
	db, err := gorm.Open(sqlite.Open("file:"+t.Name()+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatalf("open sqlite: %v", err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = sqlDB.Close() })
	if err := db.AutoMigrate(&entity.WikiDocumentDirty{}); err != nil {
		t.Fatalf("migrate: %v", err)
	}
	expires := time.Now().Add(time.Minute)
	row := entity.WikiDocumentDirty{DocumentID: "r713-doc", DatasetID: "r713-kb", TenantID: "r713-tenant", Revision: 2,
		State: entity.WikiDirtyStateRunning, ClaimOwner: "worker", ClaimExpiresAt: &expires}
	if err := db.Create(&row).Error; err != nil {
		t.Fatalf("create dirty row: %v", err)
	}
	return db, row
}

func r713SetCompiler(t *testing.T, compiler WikiDirtyCompiler) {
	t.Helper()
	wikiDirtyCompilerState.Lock()
	previous := wikiDirtyCompilerState.compiler
	wikiDirtyCompilerState.compiler = compiler
	wikiDirtyCompilerState.Unlock()
	t.Cleanup(func() { SetWikiDirtyCompiler(previous) })
}

func TestRC650R713U1_NilFromTheCompilerDeletesTheRow(t *testing.T) {
	db, row := r713ClaimedRow(t)
	calls := 0
	r713SetCompiler(t, func(_ context.Context, request WikiDirtyRequest) error {
		calls++
		if request.DocumentID != row.DocumentID || request.Revision != row.Revision || request.Owner != "worker" {
			t.Errorf("compiler request = %+v, want the claimed row's document, revision and the claiming owner", request)
		}
		return nil
	})

	processWikiDirty(t.Context(), db, "worker", row)

	if calls != 1 {
		t.Fatalf("compiler calls = %d, want 1", calls)
	}
	var n int64
	if err := db.Model(&entity.WikiDocumentDirty{}).Where("document_id = ?", row.DocumentID).Count(&n).Error; err != nil {
		t.Fatal(err)
	}
	if n != 0 {
		t.Fatalf("%d dirty rows left after a nil compile, want 0", n)
	}
}

func TestRC650R713U2_AnErrorFromTheCompilerRePendsTheRow(t *testing.T) {
	db, row := r713ClaimedRow(t)
	r713SetCompiler(t, func(context.Context, WikiDirtyRequest) error { return errors.New("r713 compile refused") })

	before := time.Now()
	processWikiDirty(t.Context(), db, "worker", row)

	var got entity.WikiDocumentDirty
	if err := db.First(&got, "document_id = ?", row.DocumentID).Error; err != nil {
		t.Fatalf("the row is gone after a failed compile: %v", err)
	}
	if got.State != entity.WikiDirtyStatePending {
		t.Errorf("state = %q, want %q", got.State, entity.WikiDirtyStatePending)
	}
	if got.ClaimOwner != "" || got.ClaimExpiresAt != nil {
		t.Errorf("claim not cleared: owner %q expires %v", got.ClaimOwner, got.ClaimExpiresAt)
	}
	if !strings.Contains(got.ErrorMsg, "r713 compile refused") {
		t.Errorf("error_msg = %q, want the compiler's error", got.ErrorMsg)
	}
	if got.Revision != row.Revision {
		t.Errorf("revision = %d, want %d", got.Revision, row.Revision)
	}
	if lead := got.RunAfter.Sub(before); lead < wikiDirtyDebounce-2*time.Second || lead > wikiDirtyDebounce+5*time.Second {
		t.Errorf("run_after is %v ahead, want about %v", lead, wikiDirtyDebounce)
	}
}
