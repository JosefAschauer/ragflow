package document

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"mime/multipart"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/engine/types"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service"
	"ragflow/internal/utility"
)

// RC-507 / RC-510 pins: an existence probe that fails never reads as "absent".
// Every probe-error pin occupies the probed key, so a probe read as absent
// would overwrite (or skip) a real object.

var errProbe = errors.New("injected probe failure")

func useUploadProbeStorage(t *testing.T) *fakeUploadStorage {
	t.Helper()
	store := useFakeStorage(t)
	store.existsErr = map[string]error{}
	return store
}

// probeTestKB inserts a dataset of tenant-1 for the upload pins.
func probeTestKB(t *testing.T) *entity.Knowledgebase {
	t.Helper()
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	ensureTestTenantOwner(t, "user-1", "tenant-1")
	pipelineID := "pipe-probe"
	valid := string(entity.StatusValid)
	kb := &entity.Knowledgebase{
		ID:           "kb-probe",
		TenantID:     "tenant-1",
		CreatedBy:    "user-1",
		Name:         "kb-probe",
		ParserID:     "naive",
		PipelineID:   &pipelineID,
		ParserConfig: entity.JSONMap{},
		Status:       &valid,
	}
	if err := dao.DB.Create(kb).Error; err != nil {
		t.Fatalf("insert kb: %v", err)
	}
	return kb
}

func probeDocNames(t *testing.T, kbID string) []string {
	t.Helper()
	var names []string
	if err := dao.DB.Model(&entity.Document{}).Where("kb_id = ?", kbID).Order("name").Pluck("name", &names).Error; err != nil {
		t.Fatalf("list documents: %v", err)
	}
	return names
}

func (f *fakeUploadStorage) mustRead(t *testing.T, bucket, key string) string {
	t.Helper()
	f.mu.Lock()
	defer f.mu.Unlock()
	v, ok := f.objects[f.key(bucket, key)]
	if !ok {
		t.Fatalf("object %s/%s missing", bucket, key)
	}
	return string(v)
}

// P-U1e: one file of a batch whose placement probe fails is refused with the
// probe error in errMsgs; nothing is written for it, the occupant is intact,
// and the other file of the batch is uploaded.
func TestUploadLocalDocumentsRefusesAFileWhoseProbeFails(t *testing.T) {
	kb := probeTestKB(t)
	store := useUploadProbeStorage(t)
	if err := store.Put(t.Context(), kb.ID, "fail.pdf", []byte("occupant")); err != nil {
		t.Fatal(err)
	}
	store.puts = nil
	store.existsErr[kb.ID+"/fail.pdf"] = errProbe

	ctx := permission.WithIdentity(t.Context(), "user-1", "")
	files := []*multipart.FileHeader{
		makeTestFileHeader(t, "file", "fail.pdf", []byte("%PDF-1.7 new")),
		makeTestFileHeader(t, "file", "ok.pdf", []byte("%PDF-1.7 ok")),
	}
	got, errs := testDocumentService(t).UploadLocalDocuments(ctx, kb, files, "", nil)

	if len(errs) != 1 || !strings.HasPrefix(errs[0], "fail.pdf: check storage path fail.pdf: ") || !strings.Contains(errs[0], errProbe.Error()) {
		t.Fatalf("errMsgs = %q, want one for fail.pdf carrying the probe error", errs)
	}
	if !slices.Contains(store.probed, kb.ID+"/fail.pdf") {
		t.Fatalf("probed = %v, want %s/fail.pdf", store.probed, kb.ID)
	}
	if slices.Contains(store.puts, kb.ID+"/fail.pdf") {
		t.Fatal("a Put went to the occupied key whose probe failed")
	}
	if body := store.mustRead(t, kb.ID, "fail.pdf"); body != "occupant" {
		t.Fatalf("occupant = %q, want it unchanged", body)
	}
	if len(got) != 1 || got[0]["name"] != "ok.pdf" {
		t.Fatalf("uploaded = %v, want only ok.pdf", got)
	}
	if names := probeDocNames(t, kb.ID); !slices.Equal(names, []string{"ok.pdf"}) {
		t.Fatalf("document rows = %v, want only ok.pdf", names)
	}
}

// P-U1x: an occupied attempt-0 key moves the upload to attempt 1.
func TestUploadLocalDocumentsPlacesPastAnOccupiedKey(t *testing.T) {
	kb := probeTestKB(t)
	store := useUploadProbeStorage(t)
	if err := store.Put(t.Context(), kb.ID, "x.pdf", []byte("occupant")); err != nil {
		t.Fatal(err)
	}
	ctx := permission.WithIdentity(t.Context(), "user-1", "")
	got, errs := testDocumentService(t).UploadLocalDocuments(ctx, kb,
		[]*multipart.FileHeader{makeTestFileHeader(t, "file", "x.pdf", []byte("%PDF-1.7 new"))}, "", nil)
	if len(errs) != 0 || len(got) != 1 {
		t.Fatalf("upload = %v, %v", got, errs)
	}
	if got[0]["location"] != "x(1).pdf" {
		t.Fatalf("location = %v, want x(1).pdf", got[0]["location"])
	}
	if body := store.mustRead(t, kb.ID, "x.pdf"); body != "occupant" {
		t.Fatalf("occupant = %q, want it unchanged", body)
	}
}

// P-U2e: a failing placement probe of a dataset-file copy returns copy-failed
// with the probe error before any Copy; the occupant, named by no document,
// is unchanged.
func TestCopyDocumentToDatasetFailsWhenTheProbeFails(t *testing.T) {
	f := newLinkFixture(t, "kb-a", "kb-b")
	f.source()
	f.put("kb-b", "a.pdf", "occupant")
	f.store.existsErr = map[string]error{"kb-b/a.pdf": errProbe}

	source, err := dao.NewDocumentDAO().GetByID(f.ctx, f.db, "src-doc")
	if err != nil {
		t.Fatal(err)
	}
	kb, err := dao.NewKnowledgebaseDAO().GetByID(f.ctx, f.db, "kb-b")
	if err != nil {
		t.Fatal(err)
	}
	name := "a.pdf"
	doc := &entity.Document{ID: "copy-doc", KbID: "kb-b", Name: &name}
	state, err := f.svc.documentSvc.copyDocumentToDataset(f.ctx, source, doc, kb, "tenant-1", nil)
	if state != "copy-failed" || !errors.Is(err, errProbe) {
		t.Fatalf("copy = %s, %v; want copy-failed with the probe error", state, err)
	}
	if !slices.Contains(f.store.probed, "kb-b/a.pdf") {
		t.Fatalf("probed = %v, want kb-b/a.pdf", f.store.probed)
	}
	if f.store.copies.Load() != 0 {
		t.Fatalf("copies = %d, want none", f.store.copies.Load())
	}
	if got := f.read("kb-b", "a.pdf"); got != "occupant" {
		t.Fatalf("occupant = %q, want it unchanged", got)
	}
	if docs := f.docsOf("kb-b"); len(docs) != 0 {
		t.Fatalf("documents in the target = %d, want none", len(docs))
	}
}

// serveWebDocument points the web-upload fetch at a local server.
func serveWebDocument(t *testing.T, body string) string {
	t.Helper()
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/pdf")
		_, _ = w.Write([]byte(body))
	}))
	t.Cleanup(server.Close)
	origAssert, origPinned := common.AssertURLSafeWithContext, utility.PinnedHTTPClient
	common.AssertURLSafeWithContext = func(context.Context, string) (string, string, error) {
		return "127.0.0.1", "127.0.0.1", nil
	}
	utility.PinnedHTTPClient = func(string, string, time.Duration) *http.Client { return server.Client() }
	t.Cleanup(func() {
		common.AssertURLSafeWithContext, utility.PinnedHTTPClient = origAssert, origPinned
	})
	return server.URL + "/web.pdf"
}

// P-U3e: a failing placement probe of a web upload answers CodeServerError
// with the probe error; nothing is written and the occupant is intact.
func TestUploadWebDocumentFailsWhenTheProbeFails(t *testing.T) {
	kb := probeTestKB(t)
	store := useUploadProbeStorage(t)
	if err := store.Put(t.Context(), kb.ID, "web.pdf", []byte("occupant")); err != nil {
		t.Fatal(err)
	}
	store.puts = nil
	store.existsErr[kb.ID+"/web.pdf"] = errProbe
	url := serveWebDocument(t, "%PDF-1.7 web")

	ctx := permission.WithIdentity(t.Context(), "user-1", "")
	got, code, err := testDocumentService(t).UploadWebDocument(ctx, kb, "web", url)
	if code != common.CodeServerError || !errors.Is(err, errProbe) || got != nil {
		t.Fatalf("UploadWebDocument = %v, %v, %v; want CodeServerError with the probe error", got, code, err)
	}
	if !slices.Contains(store.probed, kb.ID+"/web.pdf") {
		t.Fatalf("probed = %v, want %s/web.pdf", store.probed, kb.ID)
	}
	if len(store.puts) != 0 {
		t.Fatalf("puts = %v, want none", store.puts)
	}
	if body := store.mustRead(t, kb.ID, "web.pdf"); body != "occupant" {
		t.Fatalf("occupant = %q, want it unchanged", body)
	}
	if names := probeDocNames(t, kb.ID); len(names) != 0 {
		t.Fatalf("document rows = %v, want none", names)
	}
}

// P-U3x: an occupied attempt-0 key moves the web upload to attempt 1.
func TestUploadWebDocumentPlacesPastAnOccupiedKey(t *testing.T) {
	kb := probeTestKB(t)
	store := useUploadProbeStorage(t)
	if err := store.Put(t.Context(), kb.ID, "web.pdf", []byte("occupant")); err != nil {
		t.Fatal(err)
	}
	url := serveWebDocument(t, "%PDF-1.7 web")

	ctx := permission.WithIdentity(t.Context(), "user-1", "")
	got, code, err := testDocumentService(t).UploadWebDocument(ctx, kb, "web", url)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("UploadWebDocument = %v, %v", code, err)
	}
	if got["location"] != "web(1).pdf" {
		t.Fatalf("location = %v, want web(1).pdf", got["location"])
	}
	if body := store.mustRead(t, kb.ID, "web.pdf"); body != "occupant" {
		t.Fatalf("occupant = %q, want it unchanged", body)
	}
}

// twoImageChunkEngine returns two source chunks: the first image is missing
// from storage, the second is stored.
type twoImageChunkEngine struct {
	fakeChatDocEngine
}

func (twoImageChunkEngine) Search(_ context.Context, req *types.SearchRequest) (*types.SearchResult, error) {
	if req.Offset > 0 {
		return &types.SearchResult{Total: 2}, nil
	}
	return &types.SearchResult{Chunks: []map[string]interface{}{
		{"id": "c-1", "img_id": "kb-1-missing"},
		{"id": "c-2", "img_id": "kb-1-image-002"},
	}, Total: 2}, nil
}

// P-P1: chunk-image cleanup removes every image with an unconditional Remove:
// a missing object is no error and the loop goes on, and no probe runs that
// could skip a stored image. A Remove error is returned.
func TestDeleteDocumentChunkImagesRemovesWithoutProbing(t *testing.T) {
	setup := func(t *testing.T) (*DocumentService, *fakeUploadStorage) {
		store := useUploadProbeStorage(t)
		if err := store.Put(t.Context(), "kb-1", "image-002", []byte("png")); err != nil {
			t.Fatal(err)
		}
		// A probe of the stored image would fail; the cleanup must not need one.
		store.existsErr["kb-1/image-002"] = errProbe
		svc := testDocumentService(t)
		svc.docEngine = twoImageChunkEngine{}
		return svc, store
	}
	t.Run("missing then stored", func(t *testing.T) {
		svc, store := setup(t)
		if err := svc.deleteDocumentChunkImages(t.Context(), "ragflow_tenant-1", "kb-1", "doc-1"); err != nil {
			t.Fatalf("deleteDocumentChunkImages: %v", err)
		}
		if store.removeCalls != 2 {
			t.Fatalf("Remove calls = %d, want 2", store.removeCalls)
		}
		store.mu.Lock()
		_, kept := store.objects["kb-1/image-002"]
		store.mu.Unlock()
		if kept {
			t.Fatal("the stored chunk image was kept")
		}
	})
	t.Run("remove error", func(t *testing.T) {
		svc, store := setup(t)
		removeErr := errors.New("remove down")
		store.removeErr = removeErr
		if err := svc.deleteDocumentChunkImages(t.Context(), "ragflow_tenant-1", "kb-1", "doc-1"); !errors.Is(err, removeErr) {
			t.Fatalf("deleteDocumentChunkImages = %v, want the Remove error", err)
		}
		if store.removeCalls != 1 {
			t.Fatalf("Remove calls = %d, want 1", store.removeCalls)
		}
	})
}

// artifactProbeFixture seeds an agent session of user-1 that references
// result.png, so user-1 is authorised for the artifact.
func artifactProbeFixture(t *testing.T) (*DocumentService, context.Context, *fakeUploadStorage) {
	t.Helper()
	db := setupServiceTestDB(t)
	if err := db.AutoMigrate(
		&entity.UserCanvas{},
		&entity.API4Conversation{},
		&entity.API4ConversationMessage{},
		&entity.API4ConversationReference{},
	); err != nil {
		t.Fatalf("migrate: %v", err)
	}
	pushServiceDB(t, db)
	ensureTestTenantOwner(t, "user-1", "tenant-1")
	tenantID := "tenant-1"
	if err := db.Create(&entity.UserCanvas{
		ID: "agent-1", UserID: "user-1", TenantID: &tenantID, Title: sptr("Agent"), CanvasCategory: "agent_canvas",
	}).Error; err != nil {
		t.Fatalf("seed agent: %v", err)
	}
	if err := dao.NewAPI4ConversationDAO().Create(t.Context(), db, &entity.API4Conversation{
		ID: "sess-1", DialogID: "agent-1", UserID: "user-1",
		Message: json.RawMessage(`[{"role":"assistant","content":"saved as documents/artifact/result.png"}]`),
	}); err != nil {
		t.Fatalf("seed conv: %v", err)
	}
	return testDocumentService(t), documentTestContext(t.Context()), useUploadProbeStorage(t)
}

// P-A1e: a failing artifact probe is returned as itself, not as "not found",
// and no Get runs.
func TestGetDocumentArtifactReturnsTheProbeError(t *testing.T) {
	svc, ctx, store := artifactProbeFixture(t)
	bucket := common.SandboxArtifactBucket()
	if err := store.Put(ctx, bucket, "result.png", []byte("artifact")); err != nil {
		t.Fatal(err)
	}
	store.existsErr[bucket+"/result.png"] = errProbe
	_, err := svc.GetDocumentArtifact(ctx, "result.png")
	if !errors.Is(err, errProbe) || errors.Is(err, ErrArtifactNotFound) {
		t.Fatalf("GetDocumentArtifact = %v, want the probe error", err)
	}
	if !slices.Contains(store.probed, bucket+"/result.png") {
		t.Fatalf("probed = %v, want %s/result.png", store.probed, bucket)
	}
	if store.getCalls != 0 {
		t.Fatalf("Get calls = %d, want none", store.getCalls)
	}
}

// P-A1x: an authorised caller asking for a missing artifact gets
// ErrArtifactNotFound.
func TestGetDocumentArtifactMissingIsNotFound(t *testing.T) {
	svc, ctx, _ := artifactProbeFixture(t)
	if _, err := svc.GetDocumentArtifact(ctx, "result.png"); !errors.Is(err, ErrArtifactNotFound) {
		t.Fatalf("GetDocumentArtifact = %v, want ErrArtifactNotFound", err)
	}
}

// probeFaultMetadataEngine fails SearchMetadata from the failFrom-th call
// (1-based) on and counts the record writes.
type probeFaultMetadataEngine struct {
	*metadataDocEngine
	failFrom int
	searches int
	updates  int
	deletes  int
	lookedUp []string // the id filter of every SearchMetadata call
}

func (e *probeFaultMetadataEngine) SearchMetadata(ctx context.Context, req *types.SearchMetadataRequest) (*types.SearchMetadataResult, error) {
	e.searches++
	e.lookedUp = append(e.lookedUp, fmt.Sprint(req.Filter["id"]))
	if e.failFrom > 0 && e.searches >= e.failFrom {
		return nil, errProbe
	}
	return e.metadataDocEngine.SearchMetadata(ctx, req)
}

func (e *probeFaultMetadataEngine) UpdateMetadata(ctx context.Context, docID, datasetID string, meta map[string]interface{}, tenantID string) error {
	e.updates++
	return e.metadataDocEngine.UpdateMetadata(ctx, docID, datasetID, meta, tenantID)
}

func (e *probeFaultMetadataEngine) DeleteMetadata(ctx context.Context, condition map[string]interface{}, tenantID string) (int64, error) {
	e.deletes++
	return e.metadataDocEngine.DeleteMetadata(ctx, condition, tenantID)
}

func metadataProbeFixture(t *testing.T, failFrom int) (*DocumentService, *probeFaultMetadataEngine) {
	t.Helper()
	svc, engine, _ := metadataLockFixture(t, map[string]map[string]interface{}{"doc-1": {"author": "alice"}})
	faulty := &probeFaultMetadataEngine{metadataDocEngine: engine, failFrom: failFrom}
	svc.docEngine = faulty
	svc.metadataSvc = service.NewMetadataServiceForTest(dao.NewKnowledgebaseDAO(), faulty)
	return svc, faulty
}

// P-M1e (RC-510): a failed existence lookup fails SetDocumentMetadata before
// the write, so the lease check cannot be skipped.
func TestSetDocumentMetadataFailsWhenTheLookupFails(t *testing.T) {
	svc, engine := metadataProbeFixture(t, 1)
	err := svc.SetDocumentMetadata(t.Context(), "doc-1", map[string]interface{}{"author": "bob"})
	if !errors.Is(err, errProbe) {
		t.Fatalf("SetDocumentMetadata = %v, want the lookup error", err)
	}
	if !slices.Equal(engine.lookedUp, []string{"[doc-1]"}) {
		t.Fatalf("looked up %v, want doc-1 once", engine.lookedUp)
	}
	if engine.updates != 0 {
		t.Fatalf("UpdateMetadata calls = %d, want none", engine.updates)
	}
	if got := engine.records["doc-1"]["author"]; got != "alice" {
		t.Fatalf("author = %v, want the stored record unchanged", got)
	}
}

// P-M2e (RC-510): a failed first lookup fails replaceDocumentMetadata before
// the delete and the write.
func TestReplaceDocumentMetadataFailsWhenTheLookupFails(t *testing.T) {
	svc, engine := metadataProbeFixture(t, 1)
	err := svc.replaceDocumentMetadata(t.Context(), "doc-1", map[string]any{"author": "bob"})
	if !errors.Is(err, errProbe) {
		t.Fatalf("replaceDocumentMetadata = %v, want the lookup error", err)
	}
	if !slices.Equal(engine.lookedUp, []string{"[doc-1]"}) {
		t.Fatalf("looked up %v, want doc-1 once", engine.lookedUp)
	}
	if engine.deletes != 0 || engine.updates != 0 {
		t.Fatalf("DeleteMetadata %d, UpdateMetadata %d; want neither", engine.deletes, engine.updates)
	}
	if got := engine.records["doc-1"]["author"]; got != "alice" {
		t.Fatalf("author = %v, want the stored record unchanged", got)
	}
}

// P-M3e (RC-510, the named delete-then-write window): the first lookup finds
// the record with the lease held and the delete runs; the second lookup,
// inside SetDocumentMetadata, fails, and the write does not run.
func TestReplaceDocumentMetadataStopsWhenTheSecondLookupFails(t *testing.T) {
	svc, engine := metadataProbeFixture(t, 2)
	err := svc.replaceDocumentMetadata(t.Context(), "doc-1", map[string]any{"author": "bob"})
	if !errors.Is(err, errProbe) {
		t.Fatalf("replaceDocumentMetadata = %v, want the lookup error", err)
	}
	if !slices.Equal(engine.lookedUp, []string{"[doc-1]", "[doc-1]"}) {
		t.Fatalf("looked up %v, want doc-1 twice", engine.lookedUp)
	}
	if engine.searches != 2 || engine.deletes != 1 || engine.updates != 0 {
		t.Fatalf("SearchMetadata %d, DeleteMetadata %d, UpdateMetadata %d; want 2, 1, 0",
			engine.searches, engine.deletes, engine.updates)
	}
}
