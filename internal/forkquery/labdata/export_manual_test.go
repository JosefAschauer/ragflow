//go:build manual

package labdata

import (
	"os"
	"strconv"
	"strings"
	"testing"
	"time"
)

func envOr(name, fallback string) string {
	if v := os.Getenv(name); v != "" {
		return v
	}
	return fallback
}

// TestManualExportProduction reads the three datasets out of production into
// LABDATA_EXPORT_DIR. It runs only with LABDATA_EXPORT_RUN=1 (a blanket
// --test-manual skips it) in the pinned builder image with --network host,
// so production's published localhost ports are reachable. Secrets are read
// from files: LABDATA_PROD_MYSQL_PASSWORD_FILE, LABDATA_PROD_MINIO_USER_FILE and
// LABDATA_PROD_MINIO_PASSWORD_FILE. Every production request is ledgered
// under <dir>/ledger and admitted or the run fails.
func TestManualExportProduction(t *testing.T) {
	if os.Getenv("LABDATA_EXPORT_RUN") != "1" {
		t.Skip("LABDATA_EXPORT_RUN=1 is required to read production")
	}
	cfg := ExportConfig{
		Dir:                 envOr("LABDATA_EXPORT_DIR", "/mnt/backup/ragflow-go-lab/exports/2026-10-09-prod3"),
		TenantID:            envOr("LABDATA_TENANT", "18ae692a25c011f0b40b0242ac140007"),
		DatasetNames:        strings.Split(envOr("LABDATA_DATASETS", "Psychology,TCM,music"), ","),
		VisualGraphDatasets: strings.Split(envOr("LABDATA_VISUAL_GRAPH_DATASETS", "TCM"), ","),
		MySQLAddr:           envOr("LABDATA_PROD_MYSQL_ADDR", "127.0.0.1:3306"),
		MySQLUser:           envOr("LABDATA_PROD_MYSQL_USER", "root"),
		MySQLPasswordFile:   os.Getenv("LABDATA_PROD_MYSQL_PASSWORD_FILE"),
		MySQLDatabase:       envOr("LABDATA_PROD_MYSQL_DB", "rag_flow"),
		QdrantURL:           envOr("LABDATA_PROD_QDRANT_URL", "http://localhost:6333"),
		Objects: ObjectConfig{
			Endpoint:     envOr("LABDATA_PROD_MINIO_ENDPOINT", "127.0.0.1:9000"),
			UserFile:     os.Getenv("LABDATA_PROD_MINIO_USER_FILE"),
			PasswordFile: os.Getenv("LABDATA_PROD_MINIO_PASSWORD_FILE"),
			Bucket:       envOr("LABDATA_PROD_MINIO_BUCKET", "ragflow"),
			PrefixPath:   os.Getenv("LABDATA_PROD_MINIO_PREFIX"),
		},
		QdrantImage: os.Getenv("LABDATA_PROD_QDRANT_IMAGE"),
		Log:         t.Logf,
	}
	if pause := os.Getenv("LABDATA_PAUSE"); pause != "" {
		d, err := time.ParseDuration(pause)
		if err != nil {
			t.Fatal(err)
		}
		cfg.Pause = d
	}
	if workers := os.Getenv("LABDATA_OBJECT_WORKERS"); workers != "" {
		n, err := strconv.Atoi(workers)
		if err != nil {
			t.Fatal(err)
		}
		cfg.ObjectWorkers = n
	}
	if cfg.MySQLPasswordFile == "" || cfg.Objects.UserFile == "" || cfg.Objects.PasswordFile == "" || cfg.QdrantImage == "" {
		t.Fatal("LABDATA_PROD_MYSQL_PASSWORD_FILE, LABDATA_PROD_MINIO_USER_FILE, LABDATA_PROD_MINIO_PASSWORD_FILE and LABDATA_PROD_QDRANT_IMAGE are required")
	}
	if err := os.MkdirAll(cfg.Dir, 0o755); err != nil {
		t.Fatal(err)
	}
	sum, err := Export(t.Context(), cfg)
	if err != nil {
		t.Fatalf("export failed: %v", err)
	}
	t.Logf("export complete: %s manifest sha256 %s (LAB_IMPORT_CONFIRM)", cfg.Dir, sum)
}
