//go:build manual

package labdata

import (
	"os"
	"testing"
)

// TestManualImportLab writes an export into the lab. It runs only when
// LAB_IMPORT_CONFIRM equals the export manifest's sha256 (a blanket
// --test-manual skips it), in the pinned builder image on the lab network
// (ragflow-go-lab_qdrant-go-private) with the export dir mounted read-only,
// LAB_IMPORT_STATE_DIR writable for the journal and report, LAB_TARGETS_FILE
// the docker-inspect identification of the lab containers, and the lab
// credentials as files. LAB_IMPORT_MODE is import (default), resume or
// rollback. Every mode runs with the lab's api, ingestor, admin and syncer
// stopped: it creates or removes fork profiles, and a process decides its
// fork mode and runs its fork-profile startup check only at start
// (dao.CheckForkProfiles). Nothing here checks that they are stopped.
func TestManualImportLab(t *testing.T) {
	confirm := os.Getenv("LAB_IMPORT_CONFIRM")
	if confirm == "" {
		t.Skip("LAB_IMPORT_CONFIRM (the export manifest sha256) is required to write the lab")
	}
	targets, err := LoadLabTargets(os.Getenv("LAB_TARGETS_FILE"))
	if err != nil {
		t.Fatalf("LAB_TARGETS_FILE: %v", err)
	}
	cfg := ImportConfig{
		Dir:               envOr("LABDATA_EXPORT_DIR", "/mnt/backup/ragflow-go-lab/exports/2026-10-09-prod3"),
		StateDir:          os.Getenv("LAB_IMPORT_STATE_DIR"),
		Targets:           targets,
		MySQLUser:         envOr("LAB_MYSQL_USER", "golab"),
		MySQLPasswordFile: os.Getenv("LAB_MYSQL_PASSWORD_FILE"),
		Objects: ObjectConfig{
			UserFile:     os.Getenv("LAB_MINIO_USER_FILE"),
			PasswordFile: os.Getenv("LAB_MINIO_PASSWORD_FILE"),
			Bucket:       envOr("LAB_MINIO_BUCKET", "ragflow-go"),
			PrefixPath:   os.Getenv("LAB_MINIO_PREFIX"),
		},
		Confirm:     confirm,
		Mode:        ImportMode(envOr("LAB_IMPORT_MODE", string(ModeImport))),
		QdrantImage: os.Getenv("LAB_QDRANT_IMAGE"),
		Defaults: TenantDefaults{LLMID: os.Getenv("LAB_DEFAULT_LLM"), EmbdID: os.Getenv("LAB_DEFAULT_EMBD"), ASRID: os.Getenv("LAB_DEFAULT_ASR"),
			Img2TxtID: os.Getenv("LAB_DEFAULT_IMG2TXT"), RerankID: os.Getenv("LAB_DEFAULT_RERANK"), TTSID: os.Getenv("LAB_DEFAULT_TTS"), OCRID: os.Getenv("LAB_DEFAULT_OCR")},
		Log: t.Logf,
	}
	if cfg.MySQLPasswordFile == "" || cfg.Objects.UserFile == "" || cfg.Objects.PasswordFile == "" {
		t.Fatal("LAB_MYSQL_PASSWORD_FILE, LAB_MINIO_USER_FILE and LAB_MINIO_PASSWORD_FILE are required")
	}
	if err := Import(t.Context(), cfg); err != nil {
		t.Fatalf("%s failed: %v", cfg.Mode, err)
	}
	t.Logf("%s complete: see import_report.json and %s in the state dir", cfg.Mode, journalName)
}
