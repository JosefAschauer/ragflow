package chunk

import (
	"bytes"
	"context"
	"encoding/base64"
	"errors"
	"image"
	"slices"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/permission"
	"ragflow/internal/service"
	"ragflow/internal/storage"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"
)

// faultStorage is a MemoryStorage whose reads and writes can be made to fail.
type faultStorage struct {
	storage.Storage
	existsErr error // ObjectExists answers (false, existsErr), even for a stored object
	getErr    error
	removeErr error
	putErr    error
	puts      int
	gets      int
	removes   int
	probed    []string // bucket/key of every ObjectExists call
	putKeys   []string // bucket/key of every Put call
}

func (s *faultStorage) ObjectExists(ctx context.Context, bucket, fnm string) (bool, error) {
	s.probed = append(s.probed, bucket+"/"+fnm)
	if s.existsErr != nil {
		return false, s.existsErr
	}
	return s.Storage.ObjectExists(ctx, bucket, fnm)
}

func (s *faultStorage) Get(ctx context.Context, bucket, fnm string, tenantID ...string) ([]byte, error) {
	s.gets++
	if s.getErr != nil {
		return nil, s.getErr
	}
	return s.Storage.Get(ctx, bucket, fnm, tenantID...)
}

func (s *faultStorage) Put(ctx context.Context, bucket, fnm string, binary []byte, tenantID ...string) error {
	s.puts++
	s.putKeys = append(s.putKeys, bucket+"/"+fnm)
	if s.putErr != nil {
		return s.putErr
	}
	return s.Storage.Put(ctx, bucket, fnm, binary, tenantID...)
}

func (s *faultStorage) Remove(ctx context.Context, bucket, fnm string, tenantID ...string) error {
	s.removes++
	if s.removeErr != nil {
		return s.removeErr
	}
	return s.Storage.Remove(ctx, bucket, fnm, tenantID...)
}

func installImageStorage(t *testing.T) *faultStorage {
	t.Helper()
	fs := &faultStorage{Storage: storage.NewMemoryStorage()}
	factory := storage.GetStorageFactory()
	original := factory.GetStorage()
	factory.SetStorage(fs)
	t.Cleanup(func() { factory.SetStorage(original) })
	return fs
}

// object reads (bucket, key) from the underlying store, bypassing the faults.
func (s *faultStorage) object(t *testing.T, bucket, key string) ([]byte, bool) {
	t.Helper()
	if !objectPresent(t, s.Storage, bucket, key) {
		return nil, false
	}
	data, err := s.Storage.Get(context.Background(), bucket, key)
	if err != nil {
		t.Fatalf("read %s/%s: %v", bucket, key, err)
	}
	return data, true
}

func (s *faultStorage) seed(t *testing.T, bucket, key string, data []byte) {
	t.Helper()
	if err := s.Storage.Put(context.Background(), bucket, key, data); err != nil {
		t.Fatalf("seed %s/%s: %v", bucket, key, err)
	}
}

// written reports the object the request's own store put, which must be the
// only Put the request made.
func (s *faultStorage) written(t *testing.T) string {
	t.Helper()
	if len(s.putKeys) != 1 {
		t.Fatalf("puts = %v, want the one store", s.putKeys)
	}
	return strings.TrimPrefix(s.putKeys[0], "kb-1/")
}

const restoreContent = "chunk body"

// errDeriveDown is the derive stage's failure, after the image store.
var errDeriveDown = errors.New("derive down")

type addChunkImageCase struct {
	engine    *addChunkTestEngine
	deriveErr error
	stats     func() error
	onDerive  func() // runs in the derive stage, after the image store
}

func runAddChunkWithImage(t *testing.T, ctx context.Context, c addChunkImageCase, withImage bool) error {
	t.Helper()
	db := setupChunkTestDB(t)
	pushChunkTestDB(t, db)
	insertChunkTestKB(t, "kb-1", "user-1")
	insertChunkTestDoc(t, "doc-1", "kb-1")
	chunkTestContext(t, "user-1", "user-1")
	if c.engine == nil {
		c.engine = &addChunkTestEngine{}
	}
	stats := c.stats
	if stats == nil {
		stats = func() error { return nil }
	}
	derived := addChunkLegacyDerivedFunc(nil, nil)
	svc := &ChunkService{
		docEngine:              c.engine,
		kbDAO:                  dao.NewKnowledgebaseDAO(),
		documentDAO:            dao.NewDocumentDAO(),
		checkDatasetAccessFunc: func(string) error { return nil },
		getKnowledgebaseByIDFunc: func(id string) (*entity.Knowledgebase, error) {
			return &entity.Knowledgebase{ID: id, TenantID: "user-1", EmbdID: "embed-1"}, nil
		},
		numTokensFunc: func(text string) int { return len(text) },
		postProcessDerivedFunc: func(ctx context.Context, doc *entity.Document, kb *entity.Knowledgebase, language string, d, existing map[string]interface{}) error {
			if c.onDerive != nil {
				c.onDerive()
			}
			if c.deriveErr != nil {
				return c.deriveErr
			}
			return derived(ctx, doc, kb, language, d, existing)
		},
		incrementChunkStatsFunc: func(string, string, int64, int64, float64) error { return stats() },
	}
	req := &service.AddChunkRequest{DatasetID: "kb-1", DocumentID: "doc-1", Content: restoreContent}
	if withImage {
		req.ImageBase64 = strPtr(base64.StdEncoding.EncodeToString(restoreImage(t)))
	}
	_, err := svc.AddChunk(permission.WithIdentity(ctx, "user-1", "user-1"), req)
	return err
}

// restoreImage is a decodable 1x1 PNG: an append decodes both images.
func restoreImage(t *testing.T) []byte {
	return mustEncodePNG(t, image.Rect(0, 0, 1, 1))
}

// addImageKey is the content-addressed key an add of restoreImage writes.
func addImageKey(t *testing.T) string {
	return chunkImageObjectKey(common.ChunkID("doc-1", restoreContent), restoreImage(t))
}

// Invariant 198: until the insert commits, a failed add-chunk removes the
// object it wrote; a key that held an object before (identical content another
// chunk references) keeps it.
func TestAddChunkFailureRestoresTheImageObject(t *testing.T) {
	refused := errors.New("insert refused")
	cases := []struct {
		name      string
		seed      bool
		c         addChunkImageCase
		wantError string
	}{
		{name: "A1 insert refused, new key", c: addChunkImageCase{engine: &addChunkTestEngine{insertErr: refused}}, wantError: "insert refused"},
		{name: "A2 insert refused, key held before", seed: true, c: addChunkImageCase{engine: &addChunkTestEngine{insertErr: refused}}, wantError: "insert refused"},
		{name: "A3 derive fails", c: addChunkImageCase{deriveErr: errDeriveDown}, wantError: "derive down"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			fs := installImageStorage(t)
			if tc.seed {
				fs.seed(t, "kb-1", addImageKey(t), restoreImage(t))
			}
			err := runAddChunkWithImage(t, t.Context(), tc.c, true)
			if err == nil || !strings.Contains(err.Error(), tc.wantError) {
				t.Fatalf("AddChunk() error = %v, want %q", err, tc.wantError)
			}
			if key := fs.written(t); key != addImageKey(t) {
				t.Fatalf("stored under %q, want the content key %q", key, addImageKey(t))
			}
			got, ok := fs.object(t, "kb-1", addImageKey(t))
			if !tc.seed && ok {
				t.Fatalf("a failed add-chunk left its image object (%d bytes)", len(got))
			}
			if tc.seed && (!ok || !bytes.Equal(got, restoreImage(t))) {
				t.Fatalf("a failed add-chunk removed an object the key held before (present %v)", ok)
			}
			if tc.seed && fs.removes != 0 {
				t.Fatalf("removes = %d, want none for a key that held an object", fs.removes)
			}
		})
	}
}

// A4/A7: once the insert committed, the index references the image, so a
// later failure keeps it.
func TestAddChunkKeepsTheImageOnceInserted(t *testing.T) {
	for _, tc := range []struct {
		name  string
		stats func() error
	}{
		{"A4 success", nil},
		{"A7 stats fail after the insert", func() error { return errors.New("stats down") }},
	} {
		t.Run(tc.name, func(t *testing.T) {
			fs := installImageStorage(t)
			err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{stats: tc.stats}, true)
			if (tc.stats == nil) != (err == nil) || (err != nil && !strings.Contains(err.Error(), "stats down")) {
				t.Fatalf("AddChunk() error = %v", err)
			}
			if _, ok := fs.object(t, "kb-1", addImageKey(t)); !ok {
				t.Fatal("the image of an inserted chunk was removed")
			}
		})
	}
}

// A6': without image_base64 a refused insert leaves storage alone, even when an
// object exists at the key the image would have had.
func TestAddChunkWithoutImageLeavesStorageAlone(t *testing.T) {
	fs := installImageStorage(t)
	fs.seed(t, "kb-1", addImageKey(t), restoreImage(t))
	err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{engine: &addChunkTestEngine{insertErr: errors.New("insert refused")}}, false)
	if err == nil || !strings.Contains(err.Error(), "insert refused") {
		t.Fatalf("AddChunk() = %v; want the insert refusal", err)
	}
	if fs.puts != 0 || fs.removes != 0 {
		t.Fatalf("puts %d, removes %d; want storage untouched", fs.puts, fs.removes)
	}
	if got, ok := fs.object(t, "kb-1", addImageKey(t)); !ok || !bytes.Equal(got, restoreImage(t)) {
		t.Fatalf("storage changed without an image in the request (present %v)", ok)
	}
}

// A5: a failing restore is logged; the request answers with the insert error.
func TestAddChunkAnswersTheInsertErrorWhenTheRestoreFails(t *testing.T) {
	fs := installImageStorage(t)
	fs.removeErr = errors.New("remove down")
	err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{engine: &addChunkTestEngine{insertErr: errors.New("insert refused")}}, true)
	if err == nil || !strings.Contains(err.Error(), "insert refused") || strings.Contains(err.Error(), "remove down") {
		t.Fatalf("AddChunk() error = %v, want the insert error", err)
	}
	if fs.removes != 1 {
		t.Fatalf("removes = %d, want the one failed restore", fs.removes)
	}
}

// R1: the restore outlives the request's context.
func TestAddChunkRestoresAfterTheRequestContextEnds(t *testing.T) {
	fs := installImageStorage(t)
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	err := runAddChunkWithImage(t, ctx, addChunkImageCase{
		engine:   &addChunkTestEngine{insertErr: errors.New("insert refused")},
		onDerive: cancel,
	}, true)
	if err == nil || !strings.Contains(err.Error(), "insert refused") {
		t.Fatalf("AddChunk() = %v; want the insert refusal", err)
	}
	// The image was stored, so its absence below is the restore's work.
	if written := fs.written(t); written != addImageKey(t) {
		t.Fatalf("stored %s, want %s", written, addImageKey(t))
	}
	if _, ok := fs.object(t, "kb-1", addImageKey(t)); ok {
		t.Fatal("the restore ran on the cancelled request context and left the image")
	}
}

// S1: in append mode a failed read of the chunk's current picture fails the
// store before any write.
func TestStoreChunkImageFailsWhenThePriorObjectCannotBeRead(t *testing.T) {
	fs := installImageStorage(t)
	existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
	fs.seed(t, "kb-1", "chunk-1-old", existing)
	fs.getErr = errors.New("get down")
	svc := &ChunkService{}
	key, existed, err := svc.storeChunkImage(t.Context(), "kb-1", "chunk-1", "kb-1-chunk-1-old", restoreImage(t), imageUpdateModeAppend)
	if err == nil || key != "" || existed {
		t.Fatalf("store over an unreadable object: key %q existed %v err %v", key, existed, err)
	}
	if fs.puts != 0 {
		t.Fatalf("puts = %d, want 0", fs.puts)
	}
	if got, ok := fs.object(t, "kb-1", "chunk-1-old"); !ok || !bytes.Equal(got, existing) {
		t.Fatal("the existing object changed")
	}
}

// P-C1e (RC-507): a failing existence probe fails the store before any read or
// write, in both modes: append probes the chunk's current picture first,
// replace probes the new content key first. The callers answer "Failed to
// store chunk image" and have no restore to run.
func TestStoreChunkImageFailsWhenTheProbeFails(t *testing.T) {
	probeErr := errors.New("stat down")
	existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
	setup := func(t *testing.T) *faultStorage {
		fs := installImageStorage(t)
		fs.seed(t, "kb-1", "chunk-1-old", existing)
		fs.existsErr = probeErr
		return fs
	}
	untouched := func(t *testing.T, fs *faultStorage, probed string) {
		t.Helper()
		if want := []string{"kb-1/" + probed}; !slices.Equal(fs.probed, want) {
			t.Fatalf("probed = %v, want %v", fs.probed, want)
		}
		if fs.gets != 0 || fs.puts != 0 || fs.removes != 0 {
			t.Fatalf("gets %d, puts %d, removes %d; want no read, no write and no restore", fs.gets, fs.puts, fs.removes)
		}
		if got, ok := fs.object(t, "kb-1", "chunk-1-old"); !ok || !bytes.Equal(got, existing) {
			t.Fatalf("the stored image changed (present %v)", ok)
		}
	}
	firstProbe := map[string]string{
		imageUpdateModeAppend:  "chunk-1-old",
		imageUpdateModeReplace: chunkImageObjectKey("chunk-1", restoreImage(t)),
	}
	for _, mode := range []string{imageUpdateModeAppend, imageUpdateModeReplace} {
		t.Run("storeChunkImage "+mode, func(t *testing.T) {
			fs := setup(t)
			svc := &ChunkService{}
			key, existed, err := svc.storeChunkImage(t.Context(), "kb-1", "chunk-1", "kb-1-chunk-1-old", restoreImage(t), mode)
			if !errors.Is(err, probeErr) || key != "" || existed {
				t.Fatalf("store under a failing probe: key %q existed %v err %v, want the probe error", key, existed, err)
			}
			untouched(t, fs, firstProbe[mode])
		})
		t.Run("UpdateChunk "+mode, func(t *testing.T) {
			fs := setup(t)
			err := runUpdateChunkWithImage(t, mode, nil)
			if err == nil || !strings.HasPrefix(err.Error(), "Failed to store chunk image") {
				t.Fatalf("UpdateChunk() error = %v, want \"Failed to store chunk image\"", err)
			}
			untouched(t, fs, firstProbe[mode])
		})
	}
	t.Run("AddChunk append", func(t *testing.T) {
		fs := setup(t)
		err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{}, true)
		if err == nil || !strings.HasPrefix(err.Error(), "Failed to store chunk image") {
			t.Fatalf("AddChunk() error = %v, want \"Failed to store chunk image\"", err)
		}
		untouched(t, fs, addImageKey(t))
	})
}

// P-C2 (RC-507): the restore of a store whose key held no object removes it
// with one unconditional Remove, so a probe failing at restore time cannot keep
// it; a Remove error is logged.
func TestAddChunkRestoreRemovesWithoutProbing(t *testing.T) {
	t.Run("probe failing at restore", func(t *testing.T) {
		fs := installImageStorage(t)
		err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{
			engine:   &addChunkTestEngine{insertErr: errors.New("insert refused")},
			onDerive: func() { fs.existsErr = errors.New("stat down") },
		}, true)
		if err == nil || !strings.Contains(err.Error(), "insert refused") {
			t.Fatalf("AddChunk() = %v; want the insert refusal", err)
		}
		if fs.removes != 1 {
			t.Fatalf("removes = %d, want the one restore", fs.removes)
		}
		if _, ok := fs.object(t, "kb-1", addImageKey(t)); ok {
			t.Fatal("the refused chunk's image object stayed")
		}
	})
	t.Run("remove error is logged", func(t *testing.T) {
		fs := installImageStorage(t)
		fs.removeErr = errors.New("remove down")
		previousLogger, previousSugar := common.Logger, common.Sugar
		var previousLevel string
		if previousLogger != nil {
			previousLevel = common.GetLogLevel()
		}
		t.Cleanup(func() {
			common.Logger, common.Sugar = previousLogger, previousSugar
			if previousLevel != "" {
				if err := common.SetLogLevel(previousLevel); err != nil {
					t.Errorf("restore log level: %v", err)
				}
			}
		})
		// common.Error reads the shared AtomicLevel, which a zap observer alone
		// does not initialize. Empty FileOutput keeps the fixture file-free.
		common.InitLogger("warn", common.FileOutput{}, "")
		core, logs := observer.New(zapcore.ErrorLevel)
		common.Logger = zap.New(core)
		common.Sugar = common.Logger.Sugar()
		err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{engine: &addChunkTestEngine{insertErr: errors.New("insert refused")}}, true)
		if err == nil || !strings.Contains(err.Error(), "insert refused") {
			t.Fatalf("AddChunk() = %v; want the insert refusal", err)
		}
		entries := logs.FilterMessageSnippet("failed to remove the image of a refused chunk write").All()
		if len(entries) != 1 || !strings.Contains(entries[0].Message, "remove down") {
			t.Fatalf("restore logs = %v, want one carrying the Remove error", entries)
		}
	})
}

type refusingUpdateEngine struct {
	updateChunkTestEngine
	updateErr error
	onUpdate  func() // runs inside the refused update, after the image store
}

func (e *refusingUpdateEngine) UpdateChunks(ctx context.Context, condition, newValue map[string]interface{}, indexName, datasetID string) error {
	_ = e.updateChunkTestEngine.UpdateChunks(ctx, condition, newValue, indexName, datasetID)
	if e.onUpdate != nil {
		e.onUpdate()
	}
	return e.updateErr
}

func runUpdateChunkWithImage(t *testing.T, mode string, updateErr error) error {
	t.Helper()
	return runUpdateChunkWithImageCtx(t, t.Context(), mode, "kb-1-chunk-1-old", restoreImage(t), updateErr, nil)
}

// runUpdateChunkWithImageCtx edits chunk-1, whose current picture is
// currentImageID ("" for none), with a new picture under mode.
func runUpdateChunkWithImageCtx(t *testing.T, ctx context.Context, mode, currentImageID string, picture []byte, updateErr error, onUpdate func()) error {
	t.Helper()
	db := setupChunkTestDB(t)
	pushChunkTestDB(t, db)
	insertChunkTestUserTenant(t, "user-1", "tenant-1")
	insertChunkTestKB(t, "kb-1", "tenant-1")
	insertChunkTestDoc(t, "doc-a", "kb-1")
	chunkTestContext(t, "user-1", "tenant-1")
	existing := map[string]interface{}{
		"doc_id":              "doc-a",
		"content_with_weight": "existing content",
	}
	if currentImageID != "" {
		existing["img_id"] = currentImageID
	}
	engine := &refusingUpdateEngine{
		updateChunkTestEngine: updateChunkTestEngine{existingChunk: existing},
		updateErr:             updateErr,
		onUpdate:              onUpdate,
	}
	svc := &ChunkService{docEngine: engine, kbDAO: dao.NewKnowledgebaseDAO(), postProcessDerivedFunc: noOpDerivedFunc()}
	return svc.UpdateChunk(permission.WithIdentity(ctx, "user-1", "tenant-1"), &service.UpdateChunkRequest{
		DatasetID:       "kb-1",
		DocumentID:      "doc-a",
		ChunkID:         "chunk-1",
		ImageBase64:     strPtr(base64.StdEncoding.EncodeToString(picture)),
		ImageUpdateMode: &mode,
	})
}

// Invariant 198 for update-chunk: a refused update removes the object it wrote
// and leaves the chunk's current picture as it was; a committed one keeps the
// new object and, when the key changed, removes the old one (decision DC).
func TestUpdateChunkRefusalRestoresTheImageObject(t *testing.T) {
	existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
	cases := []struct {
		name   string
		mode   string
		seed   bool
		refuse bool
	}{
		{"U1 replace over X, refused", imageUpdateModeReplace, true, true},
		{"U2 append, no object, refused", imageUpdateModeAppend, false, true},
		{"U4 append over X, refused", imageUpdateModeAppend, true, true},
		{"U5 replace, no object, refused", imageUpdateModeReplace, false, true},
		{"U3 replace over X, committed", imageUpdateModeReplace, true, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			fs := installImageStorage(t)
			current := ""
			if tc.seed {
				fs.seed(t, "kb-1", "chunk-1-old", existing)
				current = "kb-1-chunk-1-old"
			}
			var updateErr error
			if tc.refuse {
				updateErr = errors.New("update refused")
			}
			err := runUpdateChunkWithImageCtx(t, t.Context(), tc.mode, current, restoreImage(t), updateErr, nil)
			if tc.refuse != (err != nil) || (tc.refuse && !strings.Contains(err.Error(), "update refused")) {
				t.Fatalf("UpdateChunk() error = %v (refused %v)", err, tc.refuse)
			}
			written := fs.written(t)
			_, wrote := fs.object(t, "kb-1", written)
			old, kept := fs.object(t, "kb-1", "chunk-1-old")
			switch {
			case !tc.refuse:
				if !wrote {
					t.Fatal("a committed update did not keep the new image")
				}
				if kept {
					t.Fatal("a committed replace kept the picture it replaced")
				}
			default:
				if wrote {
					t.Fatalf("a refused update left its image object %s", written)
				}
				if tc.seed && (!kept || !bytes.Equal(old, existing)) {
					t.Fatalf("a refused update changed the chunk's current picture (present %v)", kept)
				}
			}
		})
	}
}

// DC: a replace whose picture has the content key the chunk already holds
// removes nothing: the old key is removed only when it differs from the new one.
func TestUpdateChunkKeepsTheObjectWhenTheKeyIsUnchanged(t *testing.T) {
	fs := installImageStorage(t)
	key := chunkImageObjectKey("chunk-1", restoreImage(t))
	fs.seed(t, "kb-1", key, restoreImage(t))
	if err := runUpdateChunkWithImageCtx(t, t.Context(), imageUpdateModeReplace, "kb-1-"+key, restoreImage(t), nil, nil); err != nil {
		t.Fatalf("UpdateChunk() = %v", err)
	}
	if fs.removes != 0 {
		t.Fatalf("removes = %d, want none for an unchanged key", fs.removes)
	}
	if got, ok := fs.object(t, "kb-1", key); !ok || !bytes.Equal(got, restoreImage(t)) {
		t.Fatalf("the picture under the unchanged key is gone (present %v)", ok)
	}
}

// U6: a failing restore is logged; the request answers with the update error.
func TestUpdateChunkAnswersTheUpdateErrorWhenTheRestoreFails(t *testing.T) {
	fs := installImageStorage(t)
	fs.seed(t, "kb-1", "chunk-1-old", mustEncodePNG(t, image.Rect(0, 0, 2, 2)))
	fs.removeErr = errors.New("remove down")
	err := runUpdateChunkWithImageCtx(t, t.Context(), imageUpdateModeReplace, "kb-1-chunk-1-old", restoreImage(t), errors.New("update refused"), nil)
	if err == nil || !strings.Contains(err.Error(), "update refused") || strings.Contains(err.Error(), "remove down") {
		t.Fatalf("UpdateChunk() error = %v, want the update error", err)
	}
	if fs.removes != 1 {
		t.Fatalf("removes = %d, want the one failed restore", fs.removes)
	}
}

// R2: the update's restore outlives the request's context.
func TestUpdateChunkRestoresAfterTheRequestContextEnds(t *testing.T) {
	fs := installImageStorage(t)
	existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
	fs.seed(t, "kb-1", "chunk-1-old", existing)
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	if err := runUpdateChunkWithImageCtx(t, ctx, imageUpdateModeReplace, "kb-1-chunk-1-old", restoreImage(t), errors.New("update refused"), cancel); err == nil || !strings.Contains(err.Error(), "update refused") {
		t.Fatalf("UpdateChunk() = %v; want the update refusal", err)
	}
	if _, ok := fs.object(t, "kb-1", fs.written(t)); ok {
		t.Fatal("the restore ran on the cancelled request context and left the new image")
	}
	if got, ok := fs.object(t, "kb-1", "chunk-1-old"); !ok || !bytes.Equal(got, existing) {
		t.Fatal("the refused update changed the chunk's current picture")
	}
}

// objectPresent probes (bucket, key) with ObjectExists and fails the test on a
// probe error, so an assertion never reads a storage fault as "absent".
func objectPresent(t *testing.T, s storage.Storage, bucket, key string) bool {
	t.Helper()
	exists, err := s.ObjectExists(t.Context(), bucket, key)
	if err != nil {
		t.Fatalf("ObjectExists(%s/%s): %v", bucket, key, err)
	}
	return exists
}
