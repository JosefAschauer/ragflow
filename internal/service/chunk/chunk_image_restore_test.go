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
	"ragflow/internal/entity/models"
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
	existsErr  error // ObjectExists answers (false, existsErr), even for a stored object
	getErr     error
	removeErr  error
	putErr     error
	putErrFrom int // the putErrFrom-th Put (1-based) and every later one fail; 0 never
	puts       int
	gets       int
	removes    int
	probed     []string // bucket/key of every ObjectExists call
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
	if s.putErrFrom > 0 && s.puts >= s.putErrFrom {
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

const restoreContent = "chunk body"

type addChunkImageCase struct {
	engine    *addChunkTestEngine
	embedding func() (*models.EmbeddingModel, error)
	stats     func() error
	onEmbed   func() // runs when the embedding model is resolved, after the image store
}

func runAddChunkWithImage(t *testing.T, ctx context.Context, c addChunkImageCase, withImage bool) error {
	t.Helper()
	db := setupChunkTestDB(t)
	pushChunkTestDB(t, db)
	insertChunkTestKB(t, "kb-1", "user-1")
	insertChunkTestDoc(t, "doc-1", "kb-1")
	if c.engine == nil {
		c.engine = &addChunkTestEngine{}
	}
	embedding := c.embedding
	if embedding == nil {
		embedding = func() (*models.EmbeddingModel, error) {
			return restoreEmbeddingModel([]models.EmbeddingData{{Embedding: []float64{1, 1}}, {Embedding: []float64{1, 1}}}, nil), nil
		}
	}
	stats := c.stats
	if stats == nil {
		stats = func() error { return nil }
	}
	svc := &ChunkService{
		docEngine:              c.engine,
		kbDAO:                  dao.NewKnowledgebaseDAO(),
		documentDAO:            dao.NewDocumentDAO(),
		checkDatasetAccessFunc: func(string) error { return nil },
		getKnowledgebaseByIDFunc: func(id string) (*entity.Knowledgebase, error) {
			return &entity.Knowledgebase{ID: id, TenantID: "user-1", EmbdID: "embed-1"}, nil
		},
		tokenizeFunc:            func(text, _ string) (string, error) { return text, nil },
		fineGrainedTokenizeFunc: func(text, _ string) (string, error) { return text + "_fg", nil },
		numTokensFunc:           func(text string) int { return len(text) },
		getEmbeddingModelFunc: func(string, string) (*models.EmbeddingModel, error) {
			if c.onEmbed != nil {
				c.onEmbed()
			}
			return embedding()
		},
		incrementChunkStatsFunc: func(string, string, int64, int64, float64) error { return stats() },
	}
	req := &service.AddChunkRequest{DatasetID: "kb-1", DocumentID: "doc-1", Content: restoreContent}
	if withImage {
		req.ImageBase64 = strPtr(restoreImageBase64(t))
	}
	_, err := svc.AddChunk(permission.WithIdentity(ctx, "user-1", "user-1"), req)
	return err
}

func restoreEmbeddingModel(embeddings []models.EmbeddingData, embedErr error) *models.EmbeddingModel {
	name := "embed-1"
	return models.NewEmbeddingModel(&stubEmbeddingDriver{embeddings: embeddings, embedErr: embedErr}, &name, &models.APIConfig{}, 0)
}

// restoreImageBase64 is a decodable 1x1 PNG: an append decodes both images.
func restoreImageBase64(t *testing.T) string {
	return base64.StdEncoding.EncodeToString(mustEncodePNG(t, image.Rect(0, 0, 1, 1)))
}

func addChunkKey() string { return common.ChunkID("doc-1", restoreContent) }

// Invariant 198: until the insert commits, a failed add-chunk leaves the
// chunk's image object exactly as it was before the request.
func TestAddChunkFailureRestoresTheImageObject(t *testing.T) {
	refused := errors.New("insert refused")
	existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
	cases := []struct {
		name      string
		seed      []byte
		c         addChunkImageCase
		wantError string
	}{
		{name: "A1 insert refused, no prior object", c: addChunkImageCase{engine: &addChunkTestEngine{insertErr: refused}}, wantError: "insert refused"},
		{name: "A2 insert refused, prior object", seed: existing, c: addChunkImageCase{engine: &addChunkTestEngine{insertErr: refused}}, wantError: "insert refused"},
		{name: "A3 embed fails", c: addChunkImageCase{embedding: func() (*models.EmbeddingModel, error) {
			return restoreEmbeddingModel(nil, errors.New("embed down")), nil
		}}, wantError: "embed down"},
		{name: "A8 embedding model missing", c: addChunkImageCase{embedding: func() (*models.EmbeddingModel, error) {
			return nil, errors.New("no model")
		}}, wantError: "no model"},
		{name: "A8 embedding count", c: addChunkImageCase{embedding: func() (*models.EmbeddingModel, error) {
			return restoreEmbeddingModel([]models.EmbeddingData{{Embedding: []float64{1}}}, nil), nil
		}}, wantError: "unexpected embedding count"},
		{name: "A8 embedding merge", c: addChunkImageCase{embedding: func() (*models.EmbeddingModel, error) {
			return restoreEmbeddingModel([]models.EmbeddingData{{Embedding: []float64{1, 2}}, {Embedding: []float64{1}}}, nil), nil
		}}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			fs := installImageStorage(t)
			if tc.seed != nil {
				fs.seed(t, "kb-1", addChunkKey(), tc.seed)
			}
			err := runAddChunkWithImage(t, t.Context(), tc.c, true)
			if err == nil || !strings.Contains(err.Error(), tc.wantError) {
				t.Fatalf("AddChunk() error = %v, want %q", err, tc.wantError)
			}
			got, ok := fs.object(t, "kb-1", addChunkKey())
			if tc.seed == nil && ok {
				t.Fatalf("a failed add-chunk left an image object (%d bytes)", len(got))
			}
			if tc.seed != nil && (!ok || !bytes.Equal(got, tc.seed)) {
				t.Fatalf("a failed add-chunk changed the existing chunk's image (present %v, %d bytes, want %d)", ok, len(got), len(tc.seed))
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
			if _, ok := fs.object(t, "kb-1", addChunkKey()); !ok {
				t.Fatal("the image of an inserted chunk was removed")
			}
		})
	}
}

// A6': without image_base64 a refused insert leaves storage alone, even when an
// object exists at the chunk's key.
func TestAddChunkWithoutImageLeavesStorageAlone(t *testing.T) {
	fs := installImageStorage(t)
	existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
	fs.seed(t, "kb-1", addChunkKey(), existing)
	err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{engine: &addChunkTestEngine{insertErr: errors.New("insert refused")}}, false)
	if err == nil || !strings.Contains(err.Error(), "insert refused") {
		t.Fatalf("AddChunk() = %v; want the insert refusal", err)
	}
	if got, ok := fs.object(t, "kb-1", addChunkKey()); !ok || !bytes.Equal(got, existing) {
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
		engine:  &addChunkTestEngine{insertErr: errors.New("insert refused")},
		onEmbed: cancel,
	}, true)
	if err == nil || !strings.Contains(err.Error(), "insert refused") {
		t.Fatalf("AddChunk() = %v; want the insert refusal", err)
	}
	if _, ok := fs.object(t, "kb-1", addChunkKey()); ok {
		t.Fatal("the restore ran on the cancelled request context and left the image")
	}
}

// S1: a failed read of the existing object fails the store before any write,
// so no restore can lose it.
func TestStoreChunkImageFailsWhenThePriorObjectCannotBeRead(t *testing.T) {
	for _, mode := range []string{imageUpdateModeAppend, imageUpdateModeReplace} {
		t.Run(mode, func(t *testing.T) {
			fs := installImageStorage(t)
			existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
			fs.seed(t, "kb-1", "chunk-1", existing)
			fs.getErr = errors.New("get down")
			svc := &ChunkService{}
			prior, err := svc.storeChunkImage(t.Context(), "kb-1", "chunk-1", mustEncodePNG(t, image.Rect(0, 0, 1, 1)), mode)
			if err == nil || prior.stored {
				t.Fatalf("store over an unreadable object: prior %+v err %v", prior, err)
			}
			if fs.puts != 0 {
				t.Fatalf("puts = %d, want 0", fs.puts)
			}
			if got, ok := fs.object(t, "kb-1", "chunk-1"); !ok || !bytes.Equal(got, existing) {
				t.Fatal("the existing object changed")
			}
		})
	}
}

// P-C1e (RC-507): a failing existence probe fails the store before any read or
// write, in both modes. storeChunkImage returns the probe error; its callers
// answer "Failed to store chunk image" and have no restore to run.
func TestStoreChunkImageFailsWhenTheProbeFails(t *testing.T) {
	probeErr := errors.New("stat down")
	existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
	setup := func(t *testing.T, key string) *faultStorage {
		fs := installImageStorage(t)
		fs.seed(t, "kb-1", key, existing)
		fs.existsErr = probeErr
		return fs
	}
	untouched := func(t *testing.T, fs *faultStorage, key string) {
		t.Helper()
		if want := []string{"kb-1/" + key}; !slices.Equal(fs.probed, want) {
			t.Fatalf("probed = %v, want %v", fs.probed, want)
		}
		if fs.gets != 0 || fs.puts != 0 || fs.removes != 0 {
			t.Fatalf("gets %d, puts %d, removes %d; want no read, no write and no restore", fs.gets, fs.puts, fs.removes)
		}
		if got, ok := fs.object(t, "kb-1", key); !ok || !bytes.Equal(got, existing) {
			t.Fatalf("the stored image changed (present %v)", ok)
		}
	}
	for _, mode := range []string{imageUpdateModeAppend, imageUpdateModeReplace} {
		t.Run("storeChunkImage "+mode, func(t *testing.T) {
			fs := setup(t, "chunk-1")
			svc := &ChunkService{}
			prior, err := svc.storeChunkImage(t.Context(), "kb-1", "chunk-1", mustEncodePNG(t, image.Rect(0, 0, 1, 1)), mode)
			if !errors.Is(err, probeErr) || prior.stored {
				t.Fatalf("store under a failing probe: prior %+v err %v, want the probe error", prior, err)
			}
			untouched(t, fs, "chunk-1")
		})
		t.Run("UpdateChunk "+mode, func(t *testing.T) {
			fs := setup(t, "chunk-1")
			err := runUpdateChunkWithImage(t, mode, nil)
			if err == nil || err.Error() != "Failed to store chunk image" {
				t.Fatalf("UpdateChunk() error = %v, want \"Failed to store chunk image\"", err)
			}
			untouched(t, fs, "chunk-1")
		})
	}
	t.Run("AddChunk append", func(t *testing.T) {
		fs := setup(t, addChunkKey())
		err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{}, true)
		if err == nil || err.Error() != "Failed to store chunk image" {
			t.Fatalf("AddChunk() error = %v, want \"Failed to store chunk image\"", err)
		}
		untouched(t, fs, addChunkKey())
	})
}

// P-C2 (RC-507): the restore of a store that found no prior object removes the
// stored object with one unconditional Remove, so a probe failing at restore
// time cannot keep it; a Remove error is logged.
func TestAddChunkRestoreRemovesWithoutProbing(t *testing.T) {
	t.Run("probe failing at restore", func(t *testing.T) {
		fs := installImageStorage(t)
		err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{
			engine:  &addChunkTestEngine{insertErr: errors.New("insert refused")},
			onEmbed: func() { fs.existsErr = errors.New("stat down") },
		}, true)
		if err == nil || !strings.Contains(err.Error(), "insert refused") {
			t.Fatalf("AddChunk() = %v; want the insert refusal", err)
		}
		if fs.removes != 1 {
			t.Fatalf("removes = %d, want the one restore", fs.removes)
		}
		if _, ok := fs.object(t, "kb-1", addChunkKey()); ok {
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
		if err := common.InitLogger("warn", common.FileOutput{}, ""); err != nil {
			t.Fatalf("initialize test logger: %v", err)
		}
		core, logs := observer.New(zapcore.ErrorLevel)
		common.Logger = zap.New(core)
		common.Sugar = common.Logger.Sugar()
		err := runAddChunkWithImage(t, t.Context(), addChunkImageCase{engine: &addChunkTestEngine{insertErr: errors.New("insert refused")}}, true)
		if err == nil || !strings.Contains(err.Error(), "insert refused") {
			t.Fatalf("AddChunk() = %v; want the insert refusal", err)
		}
		entries := logs.FilterMessageSnippet("failed to restore the image of a refused chunk write").All()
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
	return runUpdateChunkWithImageCtx(t, t.Context(), mode, updateErr, nil)
}

func runUpdateChunkWithImageCtx(t *testing.T, ctx context.Context, mode string, updateErr error, onUpdate func()) error {
	t.Helper()
	db := setupChunkTestDB(t)
	pushChunkTestDB(t, db)
	insertChunkTestUserTenant(t, "user-1", "tenant-1")
	insertChunkTestKB(t, "kb-1", "tenant-1")
	insertChunkTestDoc(t, "doc-a", "kb-1")
	engine := &refusingUpdateEngine{
		updateChunkTestEngine: updateChunkTestEngine{existingChunk: map[string]interface{}{
			"doc_id":              "doc-a",
			"content_with_weight": "existing content",
		}},
		updateErr: updateErr,
		onUpdate:  onUpdate,
	}
	svc := &ChunkService{docEngine: engine, kbDAO: dao.NewKnowledgebaseDAO()}
	return svc.UpdateChunk(permission.WithIdentity(ctx, "user-1", "user-1"), &service.UpdateChunkRequest{
		DatasetID:       "kb-1",
		DocumentID:      "doc-a",
		ChunkID:         "chunk-1",
		ImageBase64:     strPtr(restoreImageBase64(t)),
		ImageUpdateMode: &mode,
	})
}

// Invariant 198 for update-chunk: a refused update leaves the chunk's image as
// it was; a committed one keeps the new image.
func TestUpdateChunkRefusalRestoresTheImageObject(t *testing.T) {
	existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
	cases := []struct {
		name   string
		mode   string
		seed   []byte
		refuse bool
	}{
		{"U1 replace over X, refused", imageUpdateModeReplace, existing, true},
		{"U2 append, no object, refused", imageUpdateModeAppend, nil, true},
		{"U4 append over X, refused", imageUpdateModeAppend, existing, true},
		{"U5 replace, no object, refused", imageUpdateModeReplace, nil, true},
		{"U3 replace over X, committed", imageUpdateModeReplace, existing, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			fs := installImageStorage(t)
			if tc.seed != nil {
				fs.seed(t, "kb-1", "chunk-1", tc.seed)
			}
			var updateErr error
			if tc.refuse {
				updateErr = errors.New("update refused")
			}
			err := runUpdateChunkWithImage(t, tc.mode, updateErr)
			if tc.refuse != (err != nil) || (tc.refuse && !strings.Contains(err.Error(), "update refused")) {
				t.Fatalf("UpdateChunk() error = %v (refused %v)", err, tc.refuse)
			}
			got, ok := fs.object(t, "kb-1", "chunk-1")
			switch {
			case !tc.refuse:
				if !ok || bytes.Equal(got, tc.seed) {
					t.Fatal("a committed update did not keep the new image")
				}
			case tc.seed == nil:
				if ok {
					t.Fatalf("a refused update left an image object (%d bytes)", len(got))
				}
			default:
				if !ok || !bytes.Equal(got, tc.seed) {
					t.Fatalf("a refused update changed the chunk's image (present %v)", ok)
				}
			}
		})
	}
}

// U6: a failing restore is logged; the request answers with the update error.
func TestUpdateChunkAnswersTheUpdateErrorWhenTheRestoreFails(t *testing.T) {
	fs := installImageStorage(t)
	fs.seed(t, "kb-1", "chunk-1", mustEncodePNG(t, image.Rect(0, 0, 2, 2)))
	fs.putErrFrom, fs.putErr = 2, errors.New("put down")
	err := runUpdateChunkWithImage(t, imageUpdateModeReplace, errors.New("update refused"))
	if err == nil || !strings.Contains(err.Error(), "update refused") || strings.Contains(err.Error(), "put down") {
		t.Fatalf("UpdateChunk() error = %v, want the update error", err)
	}
	if fs.puts != 2 {
		t.Fatalf("puts = %d, want the store and the failed restore", fs.puts)
	}
}

// R2: the update's restore outlives the request's context.
func TestUpdateChunkRestoresAfterTheRequestContextEnds(t *testing.T) {
	fs := installImageStorage(t)
	existing := mustEncodePNG(t, image.Rect(0, 0, 2, 2))
	fs.seed(t, "kb-1", "chunk-1", existing)
	ctx, cancel := context.WithCancel(t.Context())
	defer cancel()
	if err := runUpdateChunkWithImageCtx(t, ctx, imageUpdateModeReplace, errors.New("update refused"), cancel); err == nil || !strings.Contains(err.Error(), "update refused") {
		t.Fatalf("UpdateChunk() = %v; want the update refusal", err)
	}
	if got, ok := fs.object(t, "kb-1", "chunk-1"); !ok || !bytes.Equal(got, existing) {
		t.Fatal("the restore ran on the cancelled request context and left the new image")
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
