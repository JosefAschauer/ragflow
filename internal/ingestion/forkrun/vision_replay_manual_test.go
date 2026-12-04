//go:build manual

package forkrun_test

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/engine"
	"ragflow/internal/engine/kvrocks"
	"ragflow/internal/entity"
	"ragflow/internal/forkquery/worker"
	"ragflow/internal/ingestion/forkindex"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/server"
	servicepkg "ragflow/internal/service"
	documentpkg "ragflow/internal/service/document"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

// recording is the oracle's export/recording.json (vision_sidecar/harness/oracle_export.py): what the
// vendored fork's own TaskHandler produced for one range, with the run identity and the configuration
// it ran under. Vectors and points are not read here; the comparison script reads them.
type recording struct {
	Schema string `json:"schema"`
	Scope  struct {
		TenantID string `json:"tenant_id"`
		KBID     string `json:"kb_id"`
		DocID    string `json:"doc_id"`
	} `json:"scope"`
	Source struct {
		Name   string `json:"name"`
		Size   int64  `json:"size"`
		SHA256 string `json:"sha256"`
	} `json:"source"`
	RunIdentity struct {
		IngestionTaskID string `json:"ingestion_task_id"`
		Generation      string `json:"generation"`
		Ordinal         int    `json:"ordinal"`
		TaskID          string `json:"task_id"`
	} `json:"run_identity"`
	DocParserConfig map[string]any `json:"doc_parser_config"`
	KBParserConfig  map[string]any `json:"kb_parser_config"`
	TaskDict        map[string]any `json:"task_dict"`
	// TaskDicts holds each range's own task dict by fork task id (a multi-range recording); TaskDict is the first's.
	TaskDicts map[string]map[string]any `json:"task_dicts"`
	Ranges    []replayRange             `json:"ranges"`
}

type replayRange struct {
	TaskID   string            `json:"task_id"`
	FromPage int64             `json:"from_page"`
	ToPage   int64             `json:"to_page"`
	Chunks   []json.RawMessage `json:"chunks"`
	Objects  []recordedObject  `json:"canonical_objects"`
	// VisionObjects are the range's vision page images (empty for a range without a vision step).
	VisionObjects []recordedObject `json:"vision_objects"`
}

type recordedObject struct {
	Bucket string `json:"bucket"`
	Key    string `json:"key"`
	Size   int64  `json:"size"`
	SHA256 string `json:"sha256"`
	File   string `json:"file"`
}

func hexSHA(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

// ledgerID is runner.ledgerID (internal/ingestion/forkrun/runner.go) and oracle_run.ledger_id.
func ledgerID(ingestionTaskID, generation string, ordinal int, from, to int64) string {
	sum := sha256.Sum256([]byte(fmt.Sprintf("%s\x00%s\x00%d\x00%d\x00%d", ingestionTaskID, generation, ordinal, from, to)))
	return hex.EncodeToString(sum[:16])
}

// sameJSON compares two decoded JSON values the way the wire does (numbers by value).
func sameJSON(a, b any) bool {
	left, _ := json.Marshal(a)
	right, _ := json.Marshal(b)
	var x, y any
	_ = json.Unmarshal(left, &x)
	_ = json.Unmarshal(right, &y)
	return reflect.DeepEqual(x, y)
}

// replaySidecar is the real sidecar for plan and index, and the oracle's recording for canonical: the
// canonical result of the range is the oracle's chunk rows and objects, so the lab's index mode (sidecar
// plus gateway) vision-indexes exactly the chunks the fork's TaskHandler vision-indexed (R3-2/R3-3). It
// fails before any write when the lab's plan or the range differs from the recording.
type replaySidecar struct {
	inner    *forkrun.ProcessSidecar
	rec      *recording
	dir      string
	taskDiff map[string]any
	t        *testing.T
}

func (s *replaySidecar) Plan(ctx context.Context, request visioncanonical.PlanRequest) (*visioncanonical.PlanResult, error) {
	if request.Source.SHA256 != s.rec.Source.SHA256 {
		return nil, fmt.Errorf("lab source sha256 %s differs from the oracle's %s", request.Source.SHA256, s.rec.Source.SHA256)
	}
	plan, err := s.inner.Plan(ctx, request)
	if err != nil {
		return nil, err
	}
	if len(plan.Ranges) != len(s.rec.Ranges) {
		return nil, fmt.Errorf("lab plan has %d ranges, the recording %d: set the document's pages to the recorded range", len(plan.Ranges), len(s.rec.Ranges))
	}
	for i, rng := range plan.Ranges {
		recorded := s.rec.Ranges[i]
		if rng.FromPage != recorded.FromPage || rng.ToPage != recorded.ToPage {
			return nil, fmt.Errorf("lab range %d is (%d,%d], the recording's (%d,%d]", i, rng.FromPage, rng.ToPage, recorded.FromPage, recorded.ToPage)
		}
		if want := ledgerID(s.rec.RunIdentity.IngestionTaskID, s.rec.RunIdentity.Generation, i, rng.FromPage, rng.ToPage); want != recorded.TaskID {
			return nil, fmt.Errorf("range %d: the ledger id %s would not equal the oracle's task id %s", i, want, recorded.TaskID)
		}
	}
	// The plan must agree with the recording on the optional steps: a vision step exactly when the oracle stored
	// vision objects, a TOC step exactly when the oracle's document asked for toc_extraction on a naive parser.
	recordedVision := false
	for _, recorded := range s.rec.Ranges {
		recordedVision = recordedVision || len(recorded.VisionObjects) > 0
	}
	if plan.Vision != recordedVision {
		return nil, fmt.Errorf("lab plan vision step = %v, the recording's vision objects say %v", plan.Vision, recordedVision)
	}
	wantTOC, _ := s.rec.DocParserConfig["toc_extraction"].(bool)
	if plan.TOC != wantTOC {
		return nil, fmt.Errorf("lab plan toc = %v, the oracle's toc_extraction is %v", plan.TOC, wantTOC)
	}
	return plan, nil
}

func (s *replaySidecar) Canonical(_ context.Context, request []byte, expected visioncanonical.Expected, _ string) (*visioncanonical.Result, error) {
	var envelope struct {
		Task json.RawMessage `json:"task"`
	}
	if err := json.Unmarshal(request, &envelope); err != nil {
		return nil, err
	}
	var task map[string]any
	if err := json.Unmarshal(envelope.Task, &task); err != nil {
		return nil, err
	}
	var recorded *replayRange
	for i := range s.rec.Ranges {
		if s.rec.Ranges[i].TaskID == task["id"] {
			recorded = &s.rec.Ranges[i]
		}
	}
	if recorded == nil {
		return nil, fmt.Errorf("no recorded range for the lab's fork task %v", task["id"])
	}
	// The task the lab sends versus the task the oracle ran with. Configuration and window must be equal;
	// every other shared key is reported (lab and oracle rows legitimately differ in a few, e.g. update_time).
	diff := map[string]any{}
	for key, labValue := range task {
		oracleTask := s.rec.TaskDict
		if own, ok := s.rec.TaskDicts[recorded.TaskID]; ok {
			oracleTask = own
		}
		if oracleValue, ok := oracleTask[key]; ok && !sameJSON(labValue, oracleValue) {
			diff[key] = map[string]any{"lab": labValue, "oracle": oracleValue}
		}
	}
	s.taskDiff = diff
	for _, key := range []string{"parser_config", "kb_parser_config", "from_page", "to_page", "doc_id", "kb_id", "tenant_id", "embd_id", "tenant_embd_id", "parser_id"} {
		if d, ok := diff[key]; ok {
			return nil, fmt.Errorf("task field %s differs between the lab and the oracle: %v", key, d)
		}
	}
	objects := make([]visioncanonical.Object, 0, len(recorded.Objects))
	for _, o := range recorded.Objects {
		data, err := os.ReadFile(filepath.Join(s.dir, o.File))
		if err != nil {
			return nil, err
		}
		if int64(len(data)) != o.Size || hexSHA(data) != o.SHA256 {
			return nil, fmt.Errorf("recorded object %s/%s does not match its manifest entry", o.Bucket, o.Key)
		}
		objects = append(objects, visioncanonical.Object{Bucket: o.Bucket, Key: o.Key, BytesB64: base64.StdEncoding.EncodeToString(data), SHA256: o.SHA256, Size: o.Size})
	}
	return &visioncanonical.Result{Schema: visioncanonical.Schema, RequestID: expected.RequestID, Scope: expected.Scope, Profile: visioncanonical.Profile,
		SourceSHA256: expected.SourceSHA256, Provenance: expected.Provenance, Chunks: recorded.Chunks, Objects: objects}, nil
}

func (s *replaySidecar) Index(ctx context.Context, request visioncanonical.IndexRequest, attempt forkrun.IndexAttempt) (*visioncanonical.IndexResult, error) {
	started := time.Now()
	result, err := s.inner.Index(ctx, request, attempt)
	s.t.Logf("index %s: %d chunks, %d vision objects allowed, %s, err=%v", attempt.TaskID, len(request.Chunks), len(attempt.Objects), time.Since(started).Round(time.Second), err)
	if result != nil {
		toc, _ := json.Marshal(result.TOC)
		cacheErrors := int64(-1)
		if result.CacheErrors != nil {
			cacheErrors = *result.CacheErrors
		}
		s.t.Logf("index %s result: toc=%s cache_errors=%d", attempt.TaskID, toc, cacheErrors)
	}
	return result, err
}

// labModels is the service package's forkModels (internal/ingestion/service/fork_document.go): the embedding
// config through the lab's model solver, the vision config through the provider-instance resolver.
type labModels struct {
	vision forkrun.VisionModelResolver
	chat   forkrun.ChatModelResolver
}

func (m labModels) Image2TextConfig(context.Context, string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, errors.New("the replay has no VLM model")
}

func (m labModels) ImageDefaultConfig(context.Context, string, *string, string) (visioncanonical.ChatModelConfig, error) {
	return visioncanonical.ChatModelConfig{}, errors.New("the replay has no image model")
}

func (m labModels) ChatConfig(ctx context.Context, tenantID, ref string) (visioncanonical.ChatModelConfig, error) {
	return m.chat.ChatConfig(ctx, tenantID, ref)
}

// kvrocksLLMCache is ingestion/service.kvrocksLLMCache (unexported there): the fork's shared LLM answer cache on
// the lab's Kvrocks (drift risk: change both together).
type kvrocksLLMCache struct{}

func (kvrocksLLMCache) Get(ctx context.Context, key string) (string, error) {
	client := kvrocks.Get()
	if client == nil {
		return "", errors.New("no Kvrocks client for the LLM cache")
	}
	return client.Get(ctx, key)
}

func (kvrocksLLMCache) Set(ctx context.Context, key, value string, ttl time.Duration) error {
	client := kvrocks.Get()
	if client == nil || !client.Set(ctx, key, value, ttl) {
		return errors.New("LLM cache write failed")
	}
	return nil
}

func (m labModels) VisionConfig(ctx context.Context, tenantID, ref string) (visioncanonical.VisionModelConfig, error) {
	return m.vision.VisionConfig(ctx, tenantID, ref)
}

func (labModels) EmbeddingConfig(ctx context.Context, tenantID, embdID string) (visioncanonical.IndexModelConfig, error) {
	target, err := servicepkg.NewModelFactory().ResolveForkIndexModel(ctx, tenantID, entity.ModelTypeEmbedding, embdID)
	if err != nil {
		return visioncanonical.IndexModelConfig{}, err
	}
	if target.APIConfig == nil || target.APIConfig.BaseURL == nil || *target.APIConfig.BaseURL == "" {
		return visioncanonical.IndexModelConfig{}, fmt.Errorf("embedding model %s has no base URL", embdID)
	}
	if target.APIConfig.ApiKey != nil && strings.TrimSpace(*target.APIConfig.ApiKey) != "" {
		return visioncanonical.IndexModelConfig{}, fmt.Errorf("embedding model %s has an API key; the fork sidecar takes none yet", embdID)
	}
	return visioncanonical.IndexModelConfig{LLMFactory: target.ProviderName, LLMName: target.ModelName, ModelType: "embedding",
		APIBase: *target.APIConfig.BaseURL, MaxTokens: target.ContextLength}, nil
}

// TestManualReplayTheOracleRange stores one oracle-recorded range in the LAB stack through the lab's real
// run path: Runner.Run (plan, ledger, objects, indexRange: sidecar index mode and the forkindex gateway,
// run lease, vision runtime lease, tenant lock), with the range's canonical result replaced by the oracle's
// recording. The designated lab document must already exist with the oracle's ids, its source stored, the
// same parser configs, a vision model that resolves, and pages that plan exactly the recorded range; the run
// refuses before any write otherwise. It writes lab points and objects, a ledger row and an object
// inventory, and it may purge a prior run of the document (Runner.Run does). It does not run the ingestor's
// completion bookkeeping (document counts and status).
//
// It must run in a container with the ingestor's mounts and the lab and model-egress networks (the lab
// service conf, /sidecar, /lab-python, /lab-hf), only while no lab vision range is in flight and the
// production Jina runtime is otherwise idle. Environment:
//
//	FORKRUN_LAB_CONF       the lab service conf (as ragflow_server -f)
//	FORKRUN_REPLAY_ORACLE  the oracle's export directory (recording.json, objects/)
//	FORKRUN_REPLAY_OUT     optional directory for replay_result.json
//
// After it, dump the lab with vision_sidecar/harness/lab_export.py and compare with oracle_compare.py.
func TestManualReplayTheOracleRange(t *testing.T) {
	confPath, oracleDir, outDir := os.Getenv("FORKRUN_LAB_CONF"), os.Getenv("FORKRUN_REPLAY_ORACLE"), os.Getenv("FORKRUN_REPLAY_OUT")
	if confPath == "" || oracleDir == "" {
		t.Fatal("FORKRUN_LAB_CONF and FORKRUN_REPLAY_ORACLE are required")
	}
	raw, err := os.ReadFile(filepath.Join(oracleDir, "recording.json"))
	if err != nil {
		t.Fatal(err)
	}
	var rec recording
	if err := json.Unmarshal(raw, &rec); err != nil {
		t.Fatal(err)
	}
	if rec.Schema != "gate-v-oracle-recording/1" || len(rec.Ranges) == 0 {
		t.Fatalf("not an oracle recording: schema %q, %d ranges", rec.Schema, len(rec.Ranges))
	}
	ctx := context.Background()
	if err := server.Init(confPath); err != nil {
		t.Fatal(err)
	}
	if err := dao.InitDB(ctx, false); err != nil {
		t.Fatal(err)
	}
	if err := engine.InitDocEngine(ctx); err != nil {
		t.Fatal(err)
	}
	defer engine.Close()
	if err := kvrocks.Init(ctx); err != nil {
		t.Fatal(err)
	}
	defer kvrocks.Close()
	if err := storage.Init(ctx); err != nil {
		t.Fatal(err)
	}
	defer storage.CloseStorage()

	var doc entity.Document
	var kb entity.Knowledgebase
	var tenant entity.Tenant
	if err := dao.DB.First(&doc, "id = ?", rec.Scope.DocID).Error; err != nil {
		t.Fatalf("lab document %s: %v", rec.Scope.DocID, err)
	}
	if err := dao.DB.First(&kb, "id = ?", rec.Scope.KBID).Error; err != nil {
		t.Fatalf("lab dataset %s: %v", rec.Scope.KBID, err)
	}
	if err := dao.DB.First(&tenant, "id = ?", rec.Scope.TenantID).Error; err != nil {
		t.Fatalf("lab tenant %s: %v", rec.Scope.TenantID, err)
	}
	if doc.KbID != kb.ID || kb.TenantID != tenant.ID {
		t.Fatalf("document/dataset/tenant ids do not chain: %s %s %s", doc.KbID, kb.TenantID, tenant.ID)
	}
	if doc.Size != rec.Source.Size {
		t.Fatalf("lab document size %d, the oracle's source %d bytes", doc.Size, rec.Source.Size)
	}
	// The configuration the oracle ran under must be what the lab runs with: equal documents, equal datasets.
	profile, err := dao.NewForkProfileDAO().Get(ctx, dao.DB, kb.ID)
	if err != nil || profile == nil {
		t.Fatalf("lab dataset has no fork profile: %v", err)
	}
	docConfig, err := dao.NewForkProfileDAO().GetDocumentConfig(ctx, dao.DB, doc.ID)
	if err != nil || docConfig == nil {
		t.Fatalf("lab document has no fork_document_config: %v", err)
	}
	if !sameJSON(map[string]any(docConfig.ParserConfig), rec.DocParserConfig) {
		t.Fatal("lab fork_document_config differs from the oracle's document parser_config")
	}
	if !sameJSON(map[string]any(profile.ParserConfig), rec.KBParserConfig) {
		t.Fatal("lab fork_dataset_profile parser_config differs from the oracle's dataset parser_config")
	}

	cfg := server.GetConfig()
	sidecar := cfg.GetForkSidecarConfig()
	if !sidecar.Enabled() {
		t.Fatal("fork_sidecar is not configured in the lab conf")
	}
	manifest, err := os.ReadFile(filepath.Join(sidecar.Dir, "manifest.json"))
	if err != nil {
		t.Fatal(err)
	}
	var head struct {
		SourceHead string `json:"source_head"`
	}
	if err := json.Unmarshal(manifest, &head); err != nil || head.SourceHead == "" {
		t.Fatal("sidecar manifest has no source_head")
	}
	catalog, err := forkrun.LoadFactoryCatalog(sidecar.Dir, manifest)
	if err != nil {
		t.Fatal(err)
	}
	objects := storage.GetStorageFactory().GetStorage()
	docEngine := engine.Get()
	if objects == nil || docEngine == nil {
		t.Fatal("object storage and the document engine are required")
	}
	// The same construction as ingestion/service.newForkRunner.
	admission, err := forkrun.NewCgroupAdmission("/sys/fs/cgroup", "/tmp", "/proc/meminfo", 200*time.Millisecond, time.Minute)
	if err != nil {
		t.Fatal(err)
	}
	process := &forkrun.ProcessSidecar{
		Admission: admission,
		Command:   visioncanonical.Command{Executable: sidecar.Python, Args: []string{"-B", filepath.Join(sidecar.Dir, "canonical.py")}, Env: sidecar.Env, Dir: sidecar.Dir},
		Limits:    forkrun.ProcessLimits(), QdrantURL: cfg.GetQdrantConfig().Endpoint(), HTTPClient: &http.Client{Timeout: 120 * time.Second},
		State: forkindex.SQLStateStore{DB: dao.DB, DAO: dao.NewSystemSettingsDAO()}, Tasks: forkindex.SQLTaskCheckpoint{DB: dao.DB, DAO: dao.NewTaskDAO()},
		RemoveObj: func(ctx context.Context, bucket, key string) error { return objects.Remove(ctx, bucket, key) },
		CollectionLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		VisionLock: func(key string, wait time.Duration) forkrun.Lock {
			return kvrocks.Get().NewLock(key, "", 5*time.Minute, wait)
		},
		LockTTL: 5 * time.Minute, LockRenewEvery: time.Minute, StopTimeout: 150 * time.Second,
	}
	replay := &replaySidecar{inner: process, rec: &rec, dir: oracleDir, t: t}
	sum := sha256.Sum256(manifest)
	runner := &forkrun.Runner{
		Sidecar: replay,
		Store:   forkrun.SQLStore{DB: dao.DB, Objects: objects, SourceAddress: documentpkg.NewDocumentService().GetDocumentStorageAddress},
		Purger:  forkrun.EnginePurger{DB: dao.DB, Engine: docEngine, Objects: objects},
		Models: labModels{vision: forkrun.VisionModelResolver{DB: dao.DB, CatalogMaxTokens: catalog.MaxTokens},
			chat: forkrun.ChatModelResolver{DB: dao.DB, CatalogMaxTokens: catalog.MaxTokens}},
		ChatMode:           sidecar.ChatModel,
		ImageMode:          sidecar.ImageModel,
		ChatStubURL:        sidecar.ChatStubURL,
		LLMCache:           kvrocksLLMCache{},
		Provenance:         visioncanonical.Provenance{ForkCommit: head.SourceHead, ManifestSHA256: hex.EncodeToString(sum[:])},
		EmbeddingBatchSize: 16, DocBulkSize: 4,
		QdrantTextSparse: worker.QdrantSettings(sidecar.QdrantTextSparse),
	}

	// The run identity the oracle used, so the lab's ledger ids (and every field derived from them) equal
	// the oracle's task id by construction.
	generation := rec.RunIdentity.Generation
	task := &entity.IngestionTask{ID: rec.RunIdentity.IngestionTaskID, DocumentID: doc.ID, DatasetID: kb.ID, PipelineLogID: &generation}
	runCtx, release, err := forkrun.HoldRunLease(ctx, doc.ID, "vision-replay-"+rec.RunIdentity.TaskID)
	if err != nil {
		t.Fatalf("run lease: %v", err)
	}
	defer release()
	started := time.Now()
	out, err := runner.Run(runCtx, forkrun.Input{Task: task, Doc: &doc, KB: &kb, Tenant: &tenant}, nil)
	if err != nil {
		t.Fatalf("replay run: %v", err)
	}
	t.Logf("replayed %d range(s): %d chunks, %d tokens, %s", len(rec.Ranges), out.ChunkCount, out.TokenCount, time.Since(started).Round(time.Second))
	if outDir != "" {
		result, _ := json.MarshalIndent(map[string]any{"chunk_count": out.ChunkCount, "token_count": out.TokenCount, "seconds": time.Since(started).Seconds(),
			"task_field_differences": replay.taskDiff, "ledger_task_id": rec.RunIdentity.TaskID}, "", " ")
		if err := os.WriteFile(filepath.Join(outDir, "replay_result.json"), result, 0o644); err != nil {
			t.Fatal(err)
		}
	}
}
