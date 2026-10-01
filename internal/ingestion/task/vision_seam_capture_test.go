package task

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"ragflow/internal/dao"
	infnative "ragflow/internal/deepdoc/parser/pdf/inference/native_analyzer"
	doctype "ragflow/internal/deepdoc/parser/type"
	"ragflow/internal/entity"
	_ "ragflow/internal/ingestion/component"
	_ "ragflow/internal/ingestion/component/chunker"
	pipelinepkg "ragflow/internal/ingestion/pipeline"
	"ragflow/internal/storage"
	"ragflow/internal/tokenizer"
	"strings"
	"testing"
	"time"
)

// TestVisionSeamCapture records proposed rows before backend insertion, not
// persisted/readback evidence or parity. It is opt-in so unit runs create no artifacts.
// The PDF branch requires real native parser resources; no analyzer is mocked.
func TestVisionSeamCapture(t *testing.T) {
	captureDir := os.Getenv("RAGFLOW_VISION_CAPTURE_DIR")
	if captureDir == "" {
		t.Skip("set RAGFLOW_VISION_CAPTURE_DIR to a new capture directory")
	}
	if !filepath.IsAbs(captureDir) {
		t.Fatal("RAGFLOW_VISION_CAPTURE_DIR must be absolute")
	}
	if info, err := os.Stat(captureDir); err == nil || !os.IsNotExist(err) {
		t.Fatalf("capture directory must not exist (info=%v, err=%v)", info, err)
	}
	if err := os.Mkdir(captureDir, 0o700); err != nil {
		t.Fatalf("create capture directory: %v", err)
	}

	// This capture is opt-in: missing tokenizer resources must fail the run.
	if err := tokenizer.Init(&tokenizer.PoolConfig{
		DictPath:       "/usr/share/infinity/resource",
		MinSize:        1,
		MaxSize:        2,
		IdleTimeout:    30 * time.Second,
		AcquireTimeout: 5 * time.Second,
	}); err != nil {
		t.Fatalf("tokenizer pool init: %v", err)
	}
	mustLoadTaskTestConfig(t) // server.Init parses local YAML; it does not dial services.
	origDB := dao.DB
	db := mustOpenTaskTestDB(t)
	dao.DB = db
	t.Cleanup(func() { dao.DB = origDB })
	mem := storage.NewMemoryStorage()
	origStorage := storage.GetStorageFactory().GetStorage()
	storage.GetStorageFactory().SetStorage(mem)
	t.Cleanup(func() { storage.GetStorageFactory().SetStorage(origStorage) })

	templatePath := filepath.Join(taskRepoRoot(t), "internal", "ingestion", "pipeline", "template", "ingestion_pipeline_general.json")
	template, err := os.ReadFile(templatePath)
	if err != nil {
		t.Fatalf("read DSL: %v", err)
	}
	template = disableTokenizerEmbeddingForTaskTemplate(t, template)

	t.Run("text", func(t *testing.T) {
		captureVisionSeamSource(t, captureDir, template, "text", "seam-text.txt", "txt", []byte("Alpha paragraph.\n\nBeta paragraph."))
	})
	t.Run("mixed_pdf", func(t *testing.T) {
		if os.Getenv("RAGFLOW_VISION_CAPTURE_PDF") != "1" {
			t.Skip("set RAGFLOW_VISION_CAPTURE_PDF=1 after native PDF resources are ready")
		}
		modelDir := strings.TrimSpace(os.Getenv("DEEPDOC_MODEL_DIR"))
		if modelDir == "" {
			t.Fatal("DEEPDOC_MODEL_DIR is required for the real native PDF analyzer")
		}
		previousFactory := doctype.NativeDocAnalyzerFactory
		t.Cleanup(func() { doctype.SetNativeDocAnalyzerFactory(previousFactory) })
		if err := infnative.Register(modelDir, infnative.DefaultDropScore); err != nil {
			t.Fatalf("register native PDF analyzer: %v", err)
		}
		if !infnative.Serving() {
			t.Fatalf("native PDF analyzer is not serving from DEEPDOC_MODEL_DIR=%q; real DeepDoc models are required", modelDir)
		}
		captureVisionSeamSource(t, captureDir, template, "mixed_pdf", "seam-mixed.pdf", "pdf", visionSeamMixedPDF(t))
	})
}

func captureVisionSeamSource(t *testing.T, dir string, template []byte, label, name, kind string, source []byte) {
	t.Helper()
	ctx := t.Context()
	pipe, err := pipelinepkg.NewPipelineFromDSL(template, "vision-seam-"+label)
	if err != nil {
		t.Fatalf("compile DSL: %v", err)
	}
	tenantID := "vision_seam_tenant"
	kbID := "vision_seam_kb"
	docID := "vision_seam_" + label
	fileID := "vision_seam_file_" + label
	bucket := taskS3SafeBucketName(kbID)
	objectPath := "vision-seam/" + name
	mustSeedTaskRealPipelineDocumentBytes(t, dao.DB, storage.GetStorageFactory().GetStorage(), tenantID, kbID, docID, fileID, bucket, objectPath, name, "."+kind, kind, source)
	t.Cleanup(func() {
		cleanupTaskRealPipelineDocument(context.Background(), dao.DB, storage.GetStorageFactory().GetStorage(), tenantID, kbID, docID, fileID, bucket, objectPath)
	})

	output, err := pipe.Run(ctx, map[string]any{"doc_id": docID}, nil)
	if err != nil {
		t.Fatalf("real pipeline Run: %v", err)
	}
	output = taskTerminalPayloadFromRunOutput(t, output, "Tokenizer:LegalReadersDecide")
	taskCtx := &TaskContext{
		IngestionTask: &entity.IngestionTask{ID: "vision-seam-task-" + label, DocumentID: docID, DatasetID: kbID},
		Doc:           entity.Document{ID: docID, KbID: kbID, Name: taskStrPtr(name)},
		KB:            entity.Knowledgebase{ID: kbID, TenantID: tenantID, EmbdID: "embd-1"},
		Tenant:        entity.Tenant{ID: tenantID},
	}
	var batches [][]map[string]any
	svc := mustNewPipelineExecutor(t, taskCtx, "vision-seam-flow-"+label, 0).
		WithInsertFunc(func(_ context.Context, chunks []map[string]any, _, _ string) ([]string, error) {
			batches = append(batches, deepCopyTaskChunks(chunks))
			return nil, nil
		})
	if _, err := svc.processOutput(ctx, output, time.Now()); err != nil {
		t.Fatalf("processOutput: %v", err)
	}
	var rows []map[string]any
	for _, batch := range batches {
		rows = append(rows, batch...)
	}
	if len(rows) == 0 || len(rows) > 32 {
		t.Fatalf("captured %d rows, expected 1..32", len(rows))
	}
	for i, row := range rows {
		id, idOK := row["id"].(string)
		content, contentOK := row["content_with_weight"].(string)
		if row["doc_id"] != docID || !idOK || strings.TrimSpace(id) == "" || !contentOK || strings.TrimSpace(content) == "" {
			t.Fatalf("row %d lacks canonical identity/content: %v", i, row)
		}
		if label == "mixed_pdf" && !hasValidVisionSeamPDFGeometry(row["position_int"]) {
			t.Fatalf("PDF text row %d lacks valid one-page fixture geometry: %v", i, row["position_int"])
		}
	}
	optionalFields := map[string]int{}
	for _, field := range []string{"img_id", "source_region_provenance", "source_blocks_json", "artifact_label", "artifact_relation", "artifact_relation_ver", "artifact_boundary_json", "display_img_id", "display_position_int"} {
		for _, row := range rows {
			if _, present := row[field]; present {
				optionalFields[field]++
			}
		}
		if _, present := optionalFields[field]; !present {
			optionalFields[field] = 0
		}
	}
	parser := "Go text parser"
	if kind == "pdf" {
		parser = "GoDeepDOC"
	}
	data, err := json.MarshalIndent(map[string]any{
		"source_name": name, "source_kind": kind, "insert_batches": batches,
		"capture_metadata": map[string]any{
			"stage": "pre_backend_insert", "rows": "proposed_insert_rows", "parser": parser,
			"embedding_disabled": true, "native_ocr_dla_enabled": kind == "pdf",
			"persisted_readback": false, "parity_acceptance": false,
			"optional_field_presence_counts": optionalFields,
		},
	}, "", "  ")
	if err != nil {
		t.Fatalf("marshal captured rows: %v", err)
	}
	if len(data) > 1<<20 {
		t.Fatalf("capture exceeds 1 MiB: %d bytes", len(data))
	}
	path := filepath.Join(dir, label+".json")
	f, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		t.Fatalf("create capture: %v", err)
	}
	if _, err := f.Write(data); err != nil {
		_ = f.Close()
		t.Fatalf("write capture: %v", err)
	}
	if err := f.Close(); err != nil {
		t.Fatalf("close capture: %v", err)
	}
	if label == "mixed_pdf" {
		if err := os.WriteFile(filepath.Join(dir, name), source, 0o600); err != nil {
			t.Fatalf("write source PDF: %v", err)
		}
	}
	t.Logf("recorded %d proposed insert rows at %s; optional field presence=%v; persistence and parity pending", len(rows), path, optionalFields)
}

// hasValidVisionSeamPDFGeometry checks [page, x0, x1, y0, y1] against
// the fixture's single 300x300 page. Deep-copied JSON numbers are float64.
func hasValidVisionSeamPDFGeometry(value any) bool {
	positions, ok := value.([]any)
	if !ok || len(positions) == 0 {
		return false
	}
	for _, raw := range positions {
		position, ok := raw.([]any)
		if !ok || len(position) != 5 {
			return false
		}
		var coordinates [5]float64
		for i, raw := range position {
			number, ok := raw.(float64)
			if !ok || math.IsNaN(number) || math.IsInf(number, 0) {
				return false
			}
			coordinates[i] = number
		}
		if coordinates[0] != 1 || coordinates[1] < 0 || coordinates[2] > 300 || coordinates[1] >= coordinates[2] || coordinates[3] < 0 || coordinates[4] > 300 || coordinates[3] >= coordinates[4] {
			return false
		}
	}
	return true
}

// visionSeamMixedPDF writes a one-page PDF with native text and an embedded
// RGB image. Object offsets are computed from bytes so the fixture is stable.
func visionSeamMixedPDF(t *testing.T) []byte {
	t.Helper()
	objects := []string{
		"<</Type/Catalog/Pages 2 0 R>>",
		"<</Type/Pages/Kids[3 0 R]/Count 1>>",
		"<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 300]/Resources<</Font<</F1 4 0 R>>/XObject<</Im1 5 0 R>>>>/Contents 6 0 R>>",
		"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>",
		"<</Type/XObject/Subtype/Image/Width 1/Height 1/ColorSpace/DeviceRGB/BitsPerComponent 8/Length 3>>\nstream\nRGB\nendstream",
		"<</Length 89>>\nstream\nBT /F1 12 Tf 30 250 Td (Native text above image) Tj ET\nq 40 0 0 40 30 180 cm /Im1 Do Q\nendstream",
	}
	// Recompute stream length, avoiding a malformed hard-coded byte count.
	content := "BT /F1 12 Tf 30 250 Td (Native text above image) Tj ET\nq 40 0 0 40 30 180 cm /Im1 Do Q\n"
	objects[5] = fmt.Sprintf("<</Length %d>>\nstream\n%sendstream", len(content), content)
	var b bytes.Buffer
	b.WriteString("%PDF-1.4\n")
	offsets := []int{0}
	for i, obj := range objects {
		offsets = append(offsets, b.Len())
		fmt.Fprintf(&b, "%d 0 obj\n%s\nendobj\n", i+1, obj)
	}
	xref := b.Len()
	fmt.Fprintf(&b, "xref\n0 %d\n0000000000 65535 f \n", len(offsets))
	for _, offset := range offsets[1:] {
		fmt.Fprintf(&b, "%010d 00000 n \n", offset)
	}
	fmt.Fprintf(&b, "trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n", len(offsets), xref)
	if b.Len() > 8<<10 {
		t.Fatalf("fixture PDF too large: %d", b.Len())
	}
	return b.Bytes()
}
