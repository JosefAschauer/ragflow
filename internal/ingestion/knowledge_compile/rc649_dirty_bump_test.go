package knowledge_compile

import (
	"context"
	"testing"
	"time"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
)

// U1 step 0 (RC-649, rc649_fix_design_20261211.md §2.1): the re-parse
// cleanup's revision bump raises the revision and leaves state, owner and
// lease alone; the dirty worker's request carries the claimer as its Owner.

func rc649DirtyDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open("file:"+t.Name()+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatalf("open sqlite: %v", err)
	}
	if err := db.AutoMigrate(&entity.WikiDocumentDirty{}, &entity.KnowledgeCompileDataset{}); err != nil {
		t.Fatalf("migrate: %v", err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	return db
}

func rc649LoadDirty(t *testing.T, db *gorm.DB) entity.WikiDocumentDirty {
	t.Helper()
	var row entity.WikiDocumentDirty
	if err := db.Where("document_id = ?", "document").First(&row).Error; err != nil {
		t.Fatalf("load the dirty row: %v", err)
	}
	return row
}

// R8g: a pending row at r; bump, claim, bump. The claim takes revision r+1;
// afterwards the row is at r+2, still running under the claimer.
func TestRC649R8gBumpKeepsTheClaim(t *testing.T) {
	db := rc649DirtyDB(t)
	const r = 4
	if err := db.Create(&entity.WikiDocumentDirty{DocumentID: "document", DatasetID: "dataset", TenantID: "tenant", Revision: r,
		RunAfter: time.Now().Add(-time.Minute), State: entity.WikiDirtyStatePending}).Error; err != nil {
		t.Fatal(err)
	}
	if err := BumpWikiDocumentDirtyRevision(t.Context(), "document"); err != nil {
		t.Fatalf("first bump: %v", err)
	}
	claimed, ok, err := claimWikiDirty(t.Context(), db, "claimer")
	if err != nil || !ok || claimed.Revision != r+1 {
		t.Fatalf("claim = revision %d (ok %v, err %v), want revision %d", claimed.Revision, ok, err, r+1)
	}
	if row := rc649LoadDirty(t, db); row.State != entity.WikiDirtyStateRunning || row.ClaimOwner != "claimer" {
		t.Fatalf("fixture: after the claim the row is %s/%q, want running/claimer", row.State, row.ClaimOwner)
	}
	if err := BumpWikiDocumentDirtyRevision(t.Context(), "document"); err != nil {
		t.Fatalf("second bump: %v", err)
	}
	row := rc649LoadDirty(t, db)
	if row.Revision != r+2 || row.State != entity.WikiDirtyStateRunning || row.ClaimOwner != "claimer" || row.ClaimExpiresAt == nil {
		t.Errorf("after the second bump the row is %d/%s/%q (lease %v), want %d/running/claimer with its lease",
			row.Revision, row.State, row.ClaimOwner, row.ClaimExpiresAt, r+2)
	}
	// No dirty row: nothing to bump, not an error.
	if err := BumpWikiDocumentDirtyRevision(t.Context(), "no-such-document"); err != nil {
		t.Errorf("bump without a dirty row = %v, want nil", err)
	}
}

// R8g (owner): the request processWikiDirty builds carries the claimer, not
// the row's claim_owner as read before the claim (the previous owner).
func TestRC649R8gRequestOwnerIsTheClaimer(t *testing.T) {
	db := rc649DirtyDB(t)
	past := time.Now().Add(-time.Minute)
	if err := db.Create(&entity.WikiDocumentDirty{DocumentID: "document", DatasetID: "dataset", TenantID: "tenant", Revision: 2,
		RunAfter: past, State: entity.WikiDirtyStateRunning, ClaimOwner: "crashed", ClaimExpiresAt: &past}).Error; err != nil {
		t.Fatal(err)
	}
	claimed, ok, err := claimWikiDirty(t.Context(), db, "claimer")
	if err != nil || !ok {
		t.Fatalf("claim ok %v err %v", ok, err)
	}
	if claimed.ClaimOwner != "crashed" {
		t.Fatalf("fixture: the claimed row's claim_owner = %q, want the previous owner %q", claimed.ClaimOwner, "crashed")
	}
	var got WikiDirtyRequest
	wikiDirtyCompilerState.Lock()
	previous := wikiDirtyCompilerState.compiler
	wikiDirtyCompilerState.compiler = func(_ context.Context, request WikiDirtyRequest) error {
		got = request
		return nil
	}
	wikiDirtyCompilerState.Unlock()
	t.Cleanup(func() { SetWikiDirtyCompiler(previous) })
	processWikiDirty(t.Context(), db, "claimer", claimed)
	if got.Owner != "claimer" || got.Revision != 2 {
		t.Errorf("request Owner %q, revision %d; want %q, 2", got.Owner, got.Revision, "claimer")
	}
}
