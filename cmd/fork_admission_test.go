package main

import (
	"context"
	"errors"
	"reflect"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/server/config"
	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

type admitPoolStub struct{}

func (admitPoolStub) Call(context.Context, []byte) ([]byte, error) { return nil, errors.New("unused") }

type admitModelsStub struct{ forkrun.Models }

// TestForkAdmissionWiring pins the API mode's admission composition (plan
// step 4): without fork_sidecar.admit nothing changes and a fork-profile
// re-parse is refused; with it, the pool runs canonical_admit.py under the
// admit bounds and the query pool's lifetimes, and Admitters carries the
// pool (one call bounded by admit.timeout), the fork's records, the source
// address the run reads, the run's models and the chat mode.
func TestForkAdmissionWiring(t *testing.T) {
	stop, err := startForkAdmission(&config.Config{})
	if err != nil || stop == nil {
		t.Fatalf("startForkAdmission without fork_sidecar.admit = %v", err)
	}
	stop()
	if adm, err := forkrun.Admitters(); adm != nil || !errors.Is(err, forkrun.ErrAdmissionNotConfigured) {
		t.Fatalf("Admitters without fork_sidecar.admit = %v, %v; want the default refusal", adm, err)
	}

	sidecar := config.ForkSidecarConfig{Python: "/lab-python/bin/python", Dir: "/sidecar", Env: []string{"HF_HOME=/lab-hf"},
		ChatModel: config.ForkChatModelCloud, ChatStubURL: "http://stub:1",
		Admit: config.ForkAdmitConfig{Workers: 2, Queue: 3, StartupBudget: 81 * time.Second, Timeout: 10 * time.Second, MaxRSSBytes: 2240 << 20}}
	cfg := forkAdmitPoolConfig(sidecar)
	if cfg.Executable != "/lab-python/bin/python" || !reflect.DeepEqual(cfg.Args, []string{"-B", "/sidecar/canonical_admit.py"}) ||
		cfg.Dir != "/sidecar" || !reflect.DeepEqual(cfg.Env, sidecar.Env) || cfg.Workers != 2 || cfg.Queue != 3 ||
		cfg.StartupBudget != 81*time.Second || cfg.MaxRSSBytes != 2240<<20 || cfg.RSSInterval != forkWorkerRSSInterval ||
		cfg.StopGrace != forkWorkerStopGrace || cfg.RestartBackoff != forkWorkerRestartBackoff ||
		cfg.MaxRestartBackoff != forkWorkerMaxRestartBackoff {
		t.Fatalf("pool config = %+v", cfg)
	}
	pool, err := visioncanonical.NewAdmitPool(cfg)
	if err != nil {
		t.Fatalf("NewAdmitPool refuses the composed config: %v", err)
	}
	pool.Stop()

	db, err := gorm.Open(sqlite.Open(":memory:"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.File{}, &entity.File2Document{}); err != nil {
		t.Fatal(err)
	}
	previousDB := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previousDB })

	objects := storage.NewMemoryStorage()
	models := admitModelsStub{}
	adm := forkAdmissions(sidecar, admitPoolStub{}, objects, models)
	if adm.Admitter != (forkrun.PoolAdmitter{Pool: admitPoolStub{}, Timeout: 10 * time.Second}) {
		t.Fatalf("Admitter = %+v; want the pool bounded by admit.timeout", adm.Admitter)
	}
	if store, ok := adm.Store.(forkrun.SQLStore); !ok || store.DB != db || store.Objects != nil || store.SourceAddress != nil {
		t.Fatalf("Store = %+v; want the fork's records on dao.DB", adm.Store)
	}
	if adm.Objects != objects || adm.Models != models ||
		adm.ChatMode != config.ForkChatModelCloud || adm.ChatStubURL != "http://stub:1" {
		t.Fatalf("Admissions = %+v", adm)
	}
	// The source address is the one the run reads (GetDocumentStorageAddress):
	// a document's own location in its dataset, or a linked local file's.
	location, fileLocation, fileID, docID := "doc.pdf", "files/doc.pdf", "file-1", "doc-2"
	if err := db.Create(&entity.File{ID: fileID, ParentID: "folder-1", TenantID: "t1", CreatedBy: "t1", Name: "doc.pdf",
		Type: "pdf", Location: &fileLocation, SourceType: string(entity.FileSourceLocal)}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.File2Document{ID: "f2d-1", FileID: &fileID, DocumentID: &docID}).Error; err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct{ doc, bucket, name string }{{"doc-1", "kb-1", location}, {docID, "folder-1", fileLocation}} {
		bucket, name, err := adm.SourceAddress(context.Background(), &entity.Document{ID: c.doc, KbID: "kb-1", Location: &location})
		if err != nil || bucket != c.bucket || name != c.name {
			t.Fatalf("SourceAddress(%s) = %q, %q, %v; want %q, %q", c.doc, bucket, name, err, c.bucket, c.name)
		}
	}
}
