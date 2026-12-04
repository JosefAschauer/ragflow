package api

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings/validate"
	"ragflow/internal/ingestion/forkrun"
	"ragflow/internal/server"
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
// address the run reads, the run's models and the chat and image modes.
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
		ChatModel: config.ForkChatModelCloud, ImageModel: config.ForkChatModelStub, ChatStubURL: "http://stub:1",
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
		adm.ChatMode != config.ForkChatModelCloud || adm.ImageMode != config.ForkChatModelStub || adm.ChatStubURL != "http://stub:1" {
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

// TestForkValidateWiring pins the API mode's validator composition (Gate F
// plan v2 §F1, F24): without fork_sidecar.validate nothing changes and the
// settings routes of fork-profile datasets fail by name; with it, the pool
// runs canonical_validate.py under the validate bounds and the query pool's
// lifetimes.
func TestForkValidateWiring(t *testing.T) {
	stop, err := startForkValidate(&config.Config{})
	if err != nil || stop == nil {
		t.Fatalf("startForkValidate without fork_sidecar.validate = %v", err)
	}
	stop()
	if v, err := validate.Validators(); v != nil || !errors.Is(err, validate.ErrNotConfigured) {
		t.Fatalf("Validators without fork_sidecar.validate = %v, %v; want the default refusal", v, err)
	}
	sidecar := config.ForkSidecarConfig{Python: "/lab-python/bin/python", Dir: "/sidecar", Env: []string{"A=1"},
		Validate: config.ForkValidateConfig{Workers: 2, Queue: 3, StartupBudget: 30 * time.Second, Timeout: 10 * time.Second, MaxRSSBytes: 128 << 20}}
	cfg := forkValidatePoolConfig(sidecar)
	if cfg.Executable != "/lab-python/bin/python" || !reflect.DeepEqual(cfg.Args, []string{"-B", "/sidecar/canonical_validate.py"}) ||
		cfg.Dir != "/sidecar" || !reflect.DeepEqual(cfg.Env, sidecar.Env) || cfg.Workers != 2 || cfg.Queue != 3 ||
		cfg.StartupBudget != 30*time.Second || cfg.MaxRSSBytes != 128<<20 || cfg.RSSInterval != forkWorkerRSSInterval ||
		cfg.StopGrace != forkWorkerStopGrace || cfg.RestartBackoff != forkWorkerRestartBackoff ||
		cfg.MaxRestartBackoff != forkWorkerMaxRestartBackoff {
		t.Fatalf("pool config = %+v", cfg)
	}
	pool, err := validate.NewPool(cfg)
	if err != nil {
		t.Fatalf("NewPool refuses the composed config: %v", err)
	}
	pool.Stop()
}

// TestForkAdmissionRefusesAnUnknownImageModel pins T3a P2 (API half): with
// fork_sidecar.admit on, start-up refuses an image_model other than stub or
// cloud by name, before the sidecar is read; cloud passes that check and
// reaches the next one (the absent sidecar manifest).
func TestForkAdmissionRefusesAnUnknownImageModel(t *testing.T) {
	t.Cleanup(server.SaveConfig())
	const next = "fork admission: read sidecar manifest: "
	for value, refused := range map[string]bool{"bogus": true, "": true, "cloud": false} {
		path := filepath.Join(t.TempDir(), "service_conf.yaml")
		body := "fork_sidecar:\n  python: /usr/bin/python3\n  dir: /nonexistent-sidecar\n  image_model: \"" + value + "\"\n" +
			"  admit:\n    workers: 1\n"
		if err := os.WriteFile(path, []byte(body), 0o600); err != nil {
			t.Fatal(err)
		}
		if err := server.Init(path); err != nil {
			t.Fatalf("server.Init: %v", err)
		}
		_, err := startForkAdmission(server.GetConfig())
		if err == nil {
			t.Fatalf("image_model %q: start-up without a sidecar manifest succeeded", value)
		}
		want := "fork admission: fork_sidecar.image_model \"" + value + "\" is neither stub nor cloud"
		if got := err.Error() == want; got != refused {
			t.Fatalf("image_model %q: err = %v; refused by name %v, want %v", value, err, got, refused)
		}
		if !refused && !strings.HasPrefix(err.Error(), next) {
			t.Fatalf("image_model %q: err = %v; want the next check, %q", value, err, next)
		}
	}
}
