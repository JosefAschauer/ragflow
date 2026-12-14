package document

import (
	"bytes"
	"context"
	"errors"
	"reflect"
	"strings"
	"testing"

	enginetypes "ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/service"
)

// ownerEngine has the named image owner read; it answers owner and served as
// set and records every request.
type ownerEngine struct {
	imageOwnershipEngine
	owner string
	calls []enginetypes.DocumentImageOwner
}

func (e *ownerEngine) FindDocumentImageOwner(_ context.Context, q enginetypes.DocumentImageOwner) (string, bool, error) {
	e.calls = append(e.calls, q)
	return e.owner, true, nil
}

func (e *ownerEngine) ListDocumentChunks(context.Context, enginetypes.DocumentChunkList) (*enginetypes.SearchResult, bool, error) {
	return nil, false, nil
}

func (e *ownerEngine) DatasetGraph(context.Context, enginetypes.DatasetGraphRow) (*enginetypes.SearchResult, bool, error) {
	return nil, false, nil
}

// imageFixture is a dataset (a 32-hex id, as the legacy route requires), one
// document and one stored image of the dataset's bucket.
func imageFixture(t *testing.T) (ctx context.Context, kbID, imageID string, image []byte, store *fakeUploadStorage) {
	t.Helper()
	ctx = documentTestContextFor(t.Context(), "user-1")
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	kbID = strings.Repeat("b", 32)
	status := string(entity.StatusValid)
	ensureTestTenantOwner(t, "user-1", "user-1")
	if err := db.Create(&entity.Knowledgebase{ID: kbID, UserID: "user-1", TenantID: "user-1", Name: "kb", EmbdID: "embd", Status: &status}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.Document{ID: "doc-1", KbID: kbID, UserID: "user-1", CreatedBy: "user-1", ParserConfig: entity.JSONMap{}}).Error; err != nil {
		t.Fatal(err)
	}
	imageID = kbID + "-page-1.png"
	store = useFakeStorage(t)
	image = []byte("\x89PNG\r\n\x1a\nimage")
	if err := store.Put(ctx, kbID, "page-1.png", image); err != nil {
		t.Fatal(err)
	}
	return ctx, kbID, imageID, image, store
}

// I3: a fork dataset whose named read finds no owner answers
// ErrDocumentImageNotFound on both routes (a 404, not "Failed to find document
// image"), and no image byte is read.
func TestRC736I3_MissIsNotFound(t *testing.T) {
	ctx, kbID, imageID, image, store := imageFixture(t)
	engine := &ownerEngine{}
	svc := NewDocumentService()
	svc.docEngine = engine

	if _, err := svc.GetDocumentImageForDocument(ctx, "doc-1", imageID); !errors.Is(err, ErrDocumentImageNotFound) {
		t.Fatalf("document route = %v; want ErrDocumentImageNotFound", err)
	}
	if _, err := svc.GetDocumentImage(ctx, imageID); err != ErrDocumentImageNotFound {
		t.Fatalf("legacy route = %v; want ErrDocumentImageNotFound itself", err)
	}
	if store.getCalls != 0 {
		t.Fatalf("storage Get called %d times for an unproven image", store.getCalls)
	}
	want := []enginetypes.DocumentImageOwner{
		{IndexName: service.IndexName("user-1"), DatasetID: kbID, ImageID: imageID, DocID: "doc-1"},
		{IndexName: service.IndexName("user-1"), DatasetID: kbID, ImageID: imageID},
	}
	if !reflect.DeepEqual(engine.calls, want) {
		t.Fatalf("named reads %+v; want %+v", engine.calls, want)
	}
	// A found owner is served.
	engine.owner = "doc-1"
	got, err := svc.GetDocumentImageForDocument(ctx, "doc-1", imageID)
	if err != nil || !bytes.Equal(got, image) {
		t.Fatalf("proven image = %q, %v", got, err)
	}
}

// I5u: an upstream dataset (an engine without the named read) keeps serving a
// shared-bucket image id that an indexed chunk of the document proves.
func TestRC736I5u_UpstreamSharedBucketImageIsServed(t *testing.T) {
	ctx, _, _, _, store := imageFixture(t)
	imageID := "imagetemps-shared-1.png"
	image := []byte("\x89PNG\r\n\x1a\nshared")
	if err := store.Put(ctx, "imagetemps", "shared-1.png", image); err != nil {
		t.Fatal(err)
	}
	engine := &imageOwnershipEngine{result: &enginetypes.SearchResult{Total: 1, Chunks: []map[string]any{{"doc_id": "doc-1", "img_id": imageID}}}}
	svc := NewDocumentService()
	svc.docEngine = engine
	got, err := svc.GetDocumentImageForDocument(ctx, "doc-1", imageID)
	if err != nil || !bytes.Equal(got, image) {
		t.Fatalf("GetDocumentImageForDocument() = %q, %v", got, err)
	}
	if engine.request == nil || engine.request.Filter["doc_id"] != "doc-1" || engine.request.Filter["img_id"] != imageID {
		t.Fatalf("ownership search = %#v", engine.request)
	}
}
