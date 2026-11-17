package forkprofile

import (
	"errors"
	"net/url"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

// profiledDB is a database with the fork tables and one fork profile
// (kb-fork); kb-plain has none.
func profiledDB(t *testing.T) *gorm.DB {
	t.Helper()
	db, err := gorm.Open(sqlite.Open("file:"+url.QueryEscape(t.Name())+"?mode=memory&cache=shared"), &gorm.Config{})
	if err != nil {
		t.Fatal(err)
	}
	sqlDB, err := db.DB()
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = sqlDB.Close() })
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{"layout_recognize": "DeepDOC"}}).Error; err != nil {
		t.Fatal(err)
	}
	previous := dao.DB
	dao.DB = db
	t.Cleanup(func() { dao.DB = previous })
	return db
}

var errRefusal = errors.New("refused")

// Off fork mode every shape answers "none" without a statement on a fork
// table, even over a database that holds the profile (a state the startup
// check forbids): the tripwire records any fork-table statement.
func TestShapesOffForkModeReadNothing(t *testing.T) {
	db := profiledDB(t)
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	ctx := t.Context()
	ids := []string{"kb-fork"}
	if scope, err := Scope(ctx, db, ids); err != nil || scope != dao.ForkNone {
		t.Errorf("Scope = %v, %v; want ForkNone", scope, err)
	}
	if profile, err := Of(ctx, db, "kb-fork"); err != nil || profile != nil {
		t.Errorf("Of = %+v, %v; want nil", profile, err)
	}
	if profile, config, found, err := Config(ctx, db, "kb-fork"); err != nil || found || profile != "" || config != nil {
		t.Errorf("Config = %q, %v, %v, %v; want not found", profile, config, found, err)
	}
	if fork, err := Any(ctx, db, ids); err != nil || fork {
		t.Errorf("Any = %v, %v; want false", fork, err)
	}
	if err := Guard(errRefusal)(ctx, db, ids); err != nil {
		t.Errorf("Guard(db) = %v; want nil", err)
	}
	if err := Guard(errRefusal)(ctx, nil, ids); err != nil {
		t.Errorf("Guard(nil db) = %v; want nil", err)
	}
}

// In fork mode each shape answers what the DAO query it wraps answers.
func TestShapesInForkModeRunTheQuery(t *testing.T) {
	db := profiledDB(t)
	forkmodetest.On(t)
	ctx := t.Context()
	if scope, err := Scope(ctx, db, []string{"kb-fork"}); err != nil || scope != dao.ForkAll {
		t.Errorf("Scope(fork) = %v, %v; want ForkAll", scope, err)
	}
	if scope, err := Scope(ctx, db, []string{"kb-fork", "kb-plain"}); err != nil || scope != dao.ForkMixed {
		t.Errorf("Scope(mixed) = %v, %v; want ForkMixed", scope, err)
	}
	if profile, err := Of(ctx, db, "kb-fork"); err != nil || profile == nil || profile.KbID != "kb-fork" {
		t.Errorf("Of(fork) = %+v, %v; want the profile", profile, err)
	}
	if profile, err := Of(ctx, db, "kb-plain"); err != nil || profile != nil {
		t.Errorf("Of(plain) = %+v, %v; want nil", profile, err)
	}
	if profile, config, found, err := Config(ctx, db, "kb-fork"); err != nil || !found || profile != entity.ForkProfileV1 || config["layout_recognize"] != "DeepDOC" {
		t.Errorf("Config(fork) = %q, %v, %v, %v; want the profile config", profile, config, found, err)
	}
	if fork, err := Any(ctx, db, []string{"kb-plain", "kb-fork"}); err != nil || !fork {
		t.Errorf("Any(fork) = %v, %v; want true", fork, err)
	}
	if err := Guard(errRefusal)(ctx, nil, []string{"kb-fork"}); !errors.Is(err, errRefusal) {
		t.Errorf("Guard(fork) = %v; want the refusal", err)
	}
	if err := Guard(errRefusal)(ctx, db, []string{"kb-plain"}); err != nil {
		t.Errorf("Guard(plain) = %v; want nil", err)
	}
	// A failed read fails closed.
	if err := db.Migrator().DropTable(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if err := Guard(errRefusal)(ctx, db, []string{"kb-fork"}); err == nil {
		t.Error("Guard over a failed read = nil; want the error")
	}
}

// The guard reads the mode when it runs, not when it is built: services
// build their guards before the server decides the mode.
func TestGuardReadsTheModeWhenItRuns(t *testing.T) {
	db := profiledDB(t)
	guard := Guard(errRefusal)
	forkmodetest.On(t)
	if err := guard(t.Context(), db, []string{"kb-fork"}); !errors.Is(err, errRefusal) {
		t.Errorf("guard built before fork mode on = %v; want the refusal", err)
	}
	forkmodetest.Off(t)
	forkmodetest.ForbidForkTables(t, db)
	if err := guard(t.Context(), db, []string{"kb-fork"}); err != nil {
		t.Errorf("guard after fork mode off = %v; want nil", err)
	}
}
