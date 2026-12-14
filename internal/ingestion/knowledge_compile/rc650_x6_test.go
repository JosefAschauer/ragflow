package knowledge_compile

import (
	"context"
	"testing"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
)

// RC-650 X6 P6.14 (I8): a mark that lands after the compiler's write window but
// before the worker settles the claim raises the revision, so the settle's
// delete at the claimed revision does not match and the row stays pending.
func TestRC650X6P14_LateMarkKeepsTheRowPending(t *testing.T) {
	db, err := gorm.Open(sqlite.Open("file:"+t.Name()+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.WikiDocumentDirty{}); err != nil {
		t.Fatal(err)
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })
	if err := db.Create(&entity.WikiDocumentDirty{DocumentID: "document", DatasetID: "dataset", TenantID: "tenant", Revision: 5,
		State: entity.WikiDirtyStateRunning, ClaimOwner: "worker"}).Error; err != nil {
		t.Fatal(err)
	}
	var claimed entity.WikiDocumentDirty
	if err := db.First(&claimed, "document_id = ?", "document").Error; err != nil {
		t.Fatal(err)
	}
	wikiDirtyCompilerState.Lock()
	previousCompiler := wikiDirtyCompilerState.compiler
	wikiDirtyCompilerState.Unlock()
	t.Cleanup(func() { SetWikiDirtyCompiler(previousCompiler) })
	marked := false
	SetWikiDirtyCompiler(func(ctx context.Context, _ WikiDirtyRequest) error {
		marked = true
		return MarkWikiDocumentDirty(ctx, "tenant", "dataset", "document", []string{"late-chunk"}, 0)
	})
	processWikiDirty(t.Context(), db, "worker", claimed)
	if !marked {
		t.Fatal("the compiler did not run")
	}
	var row entity.WikiDocumentDirty
	if err := db.First(&row, "document_id = ?", "document").Error; err != nil {
		t.Fatalf("the late mark was dropped: %v", err)
	}
	if row.Revision != 6 || row.State != entity.WikiDirtyStatePending {
		t.Fatalf("row = %+v, want pending at revision 6", row)
	}
}
