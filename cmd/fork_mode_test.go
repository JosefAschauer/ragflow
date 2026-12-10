package main

import (
	"net/url"
	"os"
	"path/filepath"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/server"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// initForkMode reads the effective document engine through the real
// configuration loader: DOC_ENGINE overrides service_conf doc_engine, both
// ways (fork predicate design D1, F4).
func TestInitForkModeFollowsDocEngineOverServiceConf(t *testing.T) {
	t.Cleanup(server.SaveConfig())
	t.Cleanup(forkmode.Set(true))
	for _, c := range []struct {
		name, conf, env string
		want            bool
	}{
		{"service_conf qdrant", "qdrant", "", true},
		{"service_conf elasticsearch", "elasticsearch", "", false},
		{"DOC_ENGINE qdrant over service_conf elasticsearch", "elasticsearch", "qdrant", true},
		{"DOC_ENGINE elasticsearch over service_conf qdrant", "qdrant", "elasticsearch", false},
	} {
		t.Run(c.name, func(t *testing.T) {
			path := filepath.Join(t.TempDir(), "service_conf.yaml")
			if err := os.WriteFile(path, []byte("general:\n  doc_engine: "+c.conf+"\n"), 0o600); err != nil {
				t.Fatal(err)
			}
			t.Setenv(common.EnvDocEngine, c.env)
			if err := server.Init(path); err != nil {
				t.Fatalf("server.Init: %v", err)
			}
			initForkMode()
			if forkmode.Enabled() != c.want {
				t.Fatalf("fork mode = %v; want %v (DocEngineType %q)", forkmode.Enabled(), c.want, server.GetConfig().DocEngineType())
			}
		})
	}
}

// checkForkMode runs the startup check in the api, ingestor, admin, syncer,
// chatter and standalone processes: off fork mode over a database with a fork
// profile they refuse to start; the standalone commands and the DeepDoc
// server do not check.
func TestCheckForkModeRunsInTheServingProcesses(t *testing.T) {
	t.Cleanup(server.SaveConfig())
	t.Cleanup(forkmode.Set(false))
	path := filepath.Join(t.TempDir(), "service_conf.yaml")
	if err := os.WriteFile(path, []byte("general:\n  doc_engine: elasticsearch\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	t.Setenv(common.EnvDocEngine, "")
	if err := server.Init(path); err != nil {
		t.Fatal(err)
	}
	db, err := gorm.Open(sqlite.Open("file:"+url.QueryEscape(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	for serverType, checked := range map[common.ServerType]bool{
		common.ServerTypeAPI: true, common.ServerTypeIngestion: true, common.ServerTypeAdmin: true, common.ServerTypeFileSyncer: true,
		common.ServerTypeChatter: true, common.ServerTypeStandalone: true,
		common.ServerTypeForkAbstain: false, common.ServerTypeRepairLinkedFiles: false, common.ServerTypeDeepDocCPU: false,
	} {
		if err := checkForkMode(t.Context(), serverType); (err != nil) != checked {
			t.Errorf("%s: check error %v; want a refusal = %v", serverType, err, checked)
		}
	}
}
