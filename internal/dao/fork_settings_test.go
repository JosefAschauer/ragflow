package dao

import (
	"encoding/json"
	"errors"
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"

	"gorm.io/gorm"
)

func setupForkSettingsDB(t *testing.T) *gorm.DB {
	t.Helper()
	db := setupTaskTestDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{}, &entity.Knowledgebase{},
		&entity.Document{}, &entity.Tenant{}, &entity.UserTenant{}); err != nil {
		t.Fatal(err)
	}
	return db
}

// createForkSettingsTenant creates tenant-1 whose owner row holds its default
// chat, embedding and ASR models.
func createForkSettingsTenant(t *testing.T, db *gorm.DB) {
	t.Helper()
	status := "1"
	if err := db.Create(&entity.Tenant{ID: "tenant-1"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.UserTenant{ID: "ut-1", UserID: "tenant-1", TenantID: "tenant-1", Role: "owner", InvitedBy: "tenant-1",
		Status: &status, LLMID: "chat@factory", EmbdID: "e", ASRID: "a"}).Error; err != nil {
		t.Fatal(err)
	}
}

// rawConfig is a fork row's stored parser_config text.
func rawConfig(t *testing.T, db *gorm.DB, table, keyColumn, key string) (string, bool) {
	t.Helper()
	var texts []string
	if err := db.Table(table).Where(keyColumn+" = ?", key).Pluck("parser_config", &texts).Error; err != nil {
		t.Fatal(err)
	}
	if len(texts) == 0 {
		return "", false
	}
	return texts[0], true
}

func setRawProfile(t *testing.T, db *gorm.DB, kbID, text string) {
	t.Helper()
	if err := db.Create(&entity.ForkDatasetProfile{KbID: kbID, Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", text, kbID).Error; err != nil {
		t.Fatal(err)
	}
}

// lockRecorder records whether each query against table carried a
// FOR UPDATE clause. SQLite does not render row locks, so the statement's
// clause is what the pin reads; MySQL renders it.
type lockRecorder struct {
	table  string
	locked []bool
}

func recordLocks(t *testing.T, db *gorm.DB, table string) *lockRecorder {
	t.Helper()
	rec := &lockRecorder{table: table}
	name := "test:lock-recorder:" + t.Name()
	if err := db.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
		if tx.Statement.Table != table {
			return
		}
		_, ok := tx.Statement.Clauses["FOR"]
		rec.locked = append(rec.locked, ok)
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
	return rec
}

// TestUpdateConfigLocksTheProfileAndWritesTheFullConfig pins F17: the merge
// reads the profile row FOR UPDATE, sees number tokens as the ports expect,
// stores the full result, writes nothing for an unchanged config and refuses
// a dataset without a profile.
func TestUpdateConfigLocksTheProfileAndWritesTheFullConfig(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	profiles := NewForkProfileDAO()
	setRawProfile(t, db, "kb-1", `{"a": 2.0, "keep": {"x": 1}}`)
	locks := recordLocks(t, db, "fork_dataset_profile")

	if err := profiles.UpdateConfig(ctx, db, "kb-none", func(*gorm.DB, map[string]any) (map[string]any, error) {
		t.Fatal("apply ran for a dataset without a profile")
		return nil, nil
	}); !errors.Is(err, errNoForkProfile) {
		t.Fatalf("missing profile: err = %v, want errNoForkProfile", err)
	}

	var seen map[string]any
	if err := profiles.UpdateConfig(ctx, db, "kb-1", func(_ *gorm.DB, stored map[string]any) (map[string]any, error) {
		seen = stored
		return stored, nil
	}); err != nil {
		t.Fatal(err)
	}
	if seen["a"] != json.Number("2.0") {
		t.Fatalf("stored a = %#v, want the json.Number token 2.0", seen["a"])
	}
	if text, _ := rawConfig(t, db, "fork_dataset_profile", "kb_id", "kb-1"); text != `{"a": 2.0, "keep": {"x": 1}}` {
		t.Fatalf("an unchanged config was rewritten: %s", text)
	}

	if err := profiles.UpdateConfig(ctx, db, "kb-1", func(_ *gorm.DB, stored map[string]any) (map[string]any, error) {
		next := forksettings.UploadSnapshot(stored, map[string]any{"b": "new"})
		return next, nil
	}); err != nil {
		t.Fatal(err)
	}
	if text, _ := rawConfig(t, db, "fork_dataset_profile", "kb_id", "kb-1"); text != `{"a":2.0,"b":"new","keep":{"x":1}}` {
		t.Fatalf("written config = %s", text)
	}

	failure := errors.New("refused")
	if err := profiles.UpdateConfig(ctx, db, "kb-1", func(*gorm.DB, map[string]any) (map[string]any, error) {
		return map[string]any{"c": true}, failure
	}); !errors.Is(err, failure) {
		t.Fatalf("apply error = %v, want it returned", err)
	}
	if text, _ := rawConfig(t, db, "fork_dataset_profile", "kb_id", "kb-1"); text != `{"a":2.0,"b":"new","keep":{"x":1}}` {
		t.Fatalf("a refused apply wrote: %s", text)
	}

	// UpdateConfig read the profile four times (missing, unchanged, written,
	// refused), each under FOR UPDATE; rawConfig's reads are the test's own.
	locked := 0
	for _, l := range locks.locked {
		if l {
			locked++
		}
	}
	if locked != 4 {
		t.Fatalf("FOR UPDATE profile reads = %d (of %d reads), want 4", locked, len(locks.locked))
	}
}

// TestSnapshotDocumentConfigWritesTheFullDatasetConfig pins F2/F16 at the
// DAO: a fork dataset's new document row is the dataset's full config with
// the upload keys over it, read under the profile lock; a dataset without a
// profile gets no row.
func TestSnapshotDocumentConfigWritesTheFullDatasetConfig(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	profiles := NewForkProfileDAO()
	setRawProfile(t, db, "kb-1", `{"layout_recognize":"DeepDOC","vision_rrf_weights":"0.25,0.10,0.65","w":2.0}`)
	locks := recordLocks(t, db, "fork_dataset_profile")

	snapshot, err := profiles.SnapshotDocumentConfig(ctx, db, "doc-1", "kb-1", map[string]any{"table_column_mode": "auto"})
	if err != nil {
		t.Fatal(err)
	}
	want := `{"layout_recognize":"DeepDOC","table_column_mode":"auto","vision_rrf_weights":"0.25,0.10,0.65","w":2.0}`
	if got, _ := json.Marshal(snapshot); string(got) != want {
		t.Fatalf("returned snapshot = %s, want %s", got, want)
	}
	if text, ok := rawConfig(t, db, "fork_document_config", "doc_id", "doc-1"); !ok || text != want {
		t.Fatalf("stored row = %q (present %v), want %s", text, ok, want)
	}
	if len(locks.locked) != 1 || !locks.locked[0] {
		t.Fatalf("snapshot profile read locks = %v, want one FOR UPDATE read", locks.locked)
	}

	snapshot, err = profiles.SnapshotDocumentConfig(ctx, db, "doc-2", "kb-plain", nil)
	if err != nil || snapshot != nil {
		t.Fatalf("non-fork dataset: snapshot = %v, %v; want nil, nil", snapshot, err)
	}
	if _, ok := rawConfig(t, db, "fork_document_config", "doc_id", "doc-2"); ok {
		t.Fatal("a dataset without a fork profile got a document row")
	}

	configs, err := profiles.DocumentConfigs(ctx, db, "kb-1", []string{"doc-1", "doc-missing"})
	if err != nil {
		t.Fatal(err)
	}
	if len(configs) != 1 || configs["doc-1"]["w"] != json.Number("2.0") {
		t.Fatalf("DocumentConfigs = %#v", configs)
	}
}

type backfillFixture struct {
	db *gorm.DB
}

func (f backfillFixture) kb(t *testing.T, id, parserID, tenantID, profileText string) {
	t.Helper()
	if parserID != "" {
		if err := f.db.Create(&entity.Knowledgebase{ID: id, TenantID: tenantID, Name: id, ParserID: parserID,
			CreatedBy: tenantID, Permission: "me", EmbdID: "e"}).Error; err != nil {
			t.Fatal(err)
		}
	}
	setRawProfile(t, f.db, id, profileText)
}

func (f backfillFixture) doc(t *testing.T, id, kbID string) {
	t.Helper()
	if err := f.db.Create(&entity.Document{ID: id, KbID: kbID, ParserID: "general", ParserConfig: entity.JSONMap{},
		Type: "pdf", CreatedBy: "u", Suffix: "pdf"}).Error; err != nil {
		t.Fatal(err)
	}
}

type forkRows struct {
	Profiles  map[string]string
	Documents map[string]string
	Times     map[string]int64
}

func snapshotForkRows(t *testing.T, db *gorm.DB) forkRows {
	t.Helper()
	rows := forkRows{Profiles: map[string]string{}, Documents: map[string]string{}, Times: map[string]int64{}}
	var profiles []entity.ForkDatasetProfile
	if err := db.Find(&profiles).Error; err != nil {
		t.Fatal(err)
	}
	for _, p := range profiles {
		rows.Profiles[p.KbID], _ = rawConfig(t, db, "fork_dataset_profile", "kb_id", p.KbID)
		if p.UpdateTime != nil {
			rows.Times["profile:"+p.KbID] = *p.UpdateTime
		}
	}
	var docs []entity.ForkDocumentConfig
	if err := db.Find(&docs).Error; err != nil {
		t.Fatal(err)
	}
	for _, d := range docs {
		rows.Documents[d.DocID], _ = rawConfig(t, db, "fork_document_config", "doc_id", d.DocID)
		if d.UpdateTime != nil {
			rows.Times["doc:"+d.DocID] = *d.UpdateTime
		}
	}
	return rows
}

func decodeText(t *testing.T, text string) map[string]any {
	t.Helper()
	m, err := forksettings.DecodeConfig([]byte(text))
	if err != nil {
		t.Fatal(err)
	}
	return m
}

// TestForkSettingsBackfill pins plan v2.2 "Backfill": every profile becomes
// get_parser_config(fork id, stored) with the llm_id rule, every document of
// a fork dataset without a row gets a full snapshot, existing rows are left
// alone, datasets whose config cannot be completed are skipped whole, and a
// second run changes nothing.
func TestForkSettingsBackfill(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	f := backfillFixture{db: db}
	env := forksettings.ProductionEnv()
	createForkSettingsTenant(t, db)

	f.kb(t, "kb-empty", "general", "tenant-1", `{}`)
	f.kb(t, "kb-partial", "general", "tenant-1", `{"llm_id":"own","raptor":{"use_raptor":false},"graphrag":{"retry_backoff_seconds":3.0}}`)
	f.kb(t, "kb-tenant-model", "qa", "tenant-1", `{"tenant_llm_id":7}`)
	f.kb(t, "kb-unknown", "unknown_method", "tenant-1", `{"x":1}`)
	f.kb(t, "kb-orphan", "", "tenant-1", `{}`)
	f.doc(t, "doc-new-1", "kb-empty")
	f.doc(t, "doc-new-2", "kb-empty")
	f.doc(t, "doc-kept", "kb-partial")
	f.doc(t, "doc-unknown", "kb-unknown")
	f.doc(t, "doc-plain", "kb-not-fork")
	kept := `{"layout_recognize":"Docling","w":1.0}`
	if err := db.Create(&entity.ForkDocumentConfig{DocID: "doc-kept", KbID: "kb-partial"}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("UPDATE fork_document_config SET parser_config = ? WHERE doc_id = ?", kept, "doc-kept").Error; err != nil {
		t.Fatal(err)
	}

	if err := migrateForkSettingsBackfill(ctx, db); err != nil {
		t.Fatal(err)
	}
	after := snapshotForkRows(t, db)

	wantEmpty, _ := forksettings.DatasetParserConfig("naive", map[string]any{}, "chat@factory", env)
	if got := decodeText(t, after.Profiles["kb-empty"]); !reflect.DeepEqual(got, wantEmpty) {
		t.Fatalf("kb-empty = %s, want naive defaults with the tenant's llm_id", after.Profiles["kb-empty"])
	}
	if got := decodeText(t, after.Profiles["kb-empty"]); got["llm_id"] != "chat@factory" {
		t.Fatalf("kb-empty llm_id = %#v", got["llm_id"])
	}
	partial := decodeText(t, after.Profiles["kb-partial"])
	if partial["llm_id"] != "own" || partial["raptor"].(map[string]any)["use_raptor"] != false ||
		partial["layout_recognize"] != "DeepDOC" || !strings.Contains(after.Profiles["kb-partial"], `"retry_backoff_seconds":3.0`) {
		t.Fatalf("kb-partial = %s: stored values must win, defaults fill, float tokens stay", after.Profiles["kb-partial"])
	}
	tenantModel := decodeText(t, after.Profiles["kb-tenant-model"])
	if _, ok := tenantModel["llm_id"]; ok || tenantModel["raptor"].(map[string]any)["use_raptor"] != false {
		t.Fatalf("kb-tenant-model = %s: qa defaults, no llm_id beside a tenant_llm_id", after.Profiles["kb-tenant-model"])
	}
	if after.Profiles["kb-unknown"] != `{"x":1}` || after.Profiles["kb-orphan"] != `{}` {
		t.Fatalf("skipped datasets were written: unknown method %s, orphan %s", after.Profiles["kb-unknown"], after.Profiles["kb-orphan"])
	}

	for _, doc := range []string{"doc-new-1", "doc-new-2"} {
		if after.Documents[doc] != after.Profiles["kb-empty"] {
			t.Fatalf("%s = %s, want the dataset's full config %s", doc, after.Documents[doc], after.Profiles["kb-empty"])
		}
	}
	if after.Documents["doc-kept"] != kept {
		t.Fatalf("an existing document row was rewritten: %s", after.Documents["doc-kept"])
	}
	for _, doc := range []string{"doc-unknown", "doc-plain"} {
		if _, ok := after.Documents[doc]; ok {
			t.Fatalf("%s got a row (skipped or non-fork dataset)", doc)
		}
	}

	if err := migrateForkSettingsBackfill(ctx, db); err != nil {
		t.Fatal(err)
	}
	if again := snapshotForkRows(t, db); !reflect.DeepEqual(again, after) {
		t.Fatalf("second run changed rows:\nfirst  %+v\nsecond %+v", after, again)
	}
}

// TestForkSettingsBackfillRunsOnce pins review_f_d finding 2: the backfill
// records itself as done, and a later migrate leaves a config stored after it
// as it is (raptor: {} and graphrag: {} as sent, F-SET-13; llm_id "" without
// tenant_llm_id), where completing it again would turn on RAPTOR and GraphRAG
// and refill llm_id from the tenant's current default.
func TestForkSettingsBackfillRunsOnce(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	f := backfillFixture{db: db}
	createForkSettingsTenant(t, db)
	f.kb(t, "kb-1", "general", "tenant-1", `{}`)
	if done, err := forkSettingsBackfilled(ctx, db); err != nil || done {
		t.Fatalf("marker before the backfill = %v, %v; want absent", done, err)
	}
	if err := migrateForkSettingsBackfill(ctx, db); err != nil {
		t.Fatal(err)
	}
	if done, err := forkSettingsBackfilled(ctx, db); err != nil || !done {
		t.Fatalf("marker after the backfill = %v, %v; want recorded", done, err)
	}
	if text, _ := rawConfig(t, db, "fork_dataset_profile", "kb_id", "kb-1"); !strings.Contains(text, `"llm_id":"chat@factory"`) {
		t.Fatalf("first run did not complete the profile: %s", text)
	}

	stored := `{"graphrag":{},"llm_id":"","raptor":{}}`
	if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", stored, "kb-1").Error; err != nil {
		t.Fatal(err)
	}
	f.kb(t, "kb-later", "general", "tenant-1", `{}`)
	f.doc(t, "doc-later", "kb-later")
	if err := migrateForkSettingsBackfill(ctx, db); err != nil {
		t.Fatal(err)
	}
	if text, _ := rawConfig(t, db, "fork_dataset_profile", "kb_id", "kb-1"); text != stored {
		t.Fatalf("a second migrate rewrote a config stored after the backfill: %s, want %s", text, stored)
	}
	if text, _ := rawConfig(t, db, "fork_dataset_profile", "kb_id", "kb-later"); text != `{}` {
		t.Fatalf("a second migrate completed a later profile: %s", text)
	}
	if _, ok := rawConfig(t, db, "fork_document_config", "doc_id", "doc-later"); ok {
		t.Fatal("a second migrate wrote a document row")
	}
}

// TestForkSettingsBackfillSkipsWhatItCannotComplete pins review_f_d findings
// 5 and 7: a stored config that is not JSON, a JSON value that is not an
// object, an unknown parser id and a profile deleted after the listing are
// skipped with a warning (nothing written for them), and the migration goes
// on with the other datasets.
func TestForkSettingsBackfillSkipsWhatItCannotComplete(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	f := backfillFixture{db: db}
	createForkSettingsTenant(t, db)
	f.kb(t, "kb-a-not-json", "general", "tenant-1", `{"x":`)
	f.kb(t, "kb-b-list", "general", "tenant-1", `[1]`)
	f.kb(t, "kb-c-unknown", "bogus_method", "tenant-1", `{"x":1}`)
	f.kb(t, "kb-d-ok", "general", "tenant-1", `{}`)
	for _, kb := range []string{"kb-a-not-json", "kb-b-list", "kb-c-unknown", "kb-d-ok"} {
		f.doc(t, "doc-"+kb, kb)
	}
	if err := migrateForkSettingsBackfill(ctx, db); err != nil {
		t.Fatalf("an uncompletable dataset failed the migration: %v", err)
	}
	for kb, text := range map[string]string{"kb-a-not-json": `{"x":`, "kb-b-list": `[1]`, "kb-c-unknown": `{"x":1}`} {
		if got, _ := rawConfig(t, db, "fork_dataset_profile", "kb_id", kb); got != text {
			t.Fatalf("skipped %s was written: %s", kb, got)
		}
		if _, ok := rawConfig(t, db, "fork_document_config", "doc_id", "doc-"+kb); ok {
			t.Fatalf("skipped %s got a document row", kb)
		}
	}
	okProfile, _ := rawConfig(t, db, "fork_dataset_profile", "kb_id", "kb-d-ok")
	okDocument, _ := rawConfig(t, db, "fork_document_config", "doc_id", "doc-kb-d-ok")
	if !strings.Contains(okProfile, `"llm_id":"chat@factory"`) || okDocument != okProfile {
		t.Fatalf("the completable dataset after the skipped ones: profile %s, document %s", okProfile, okDocument)
	}

	// A profile deleted between the listing and its transaction: its
	// dataset row is still there.
	if err := db.Create(&entity.Knowledgebase{ID: "kb-deleted", TenantID: "tenant-1", Name: "kb-deleted", ParserID: "general",
		CreatedBy: "tenant-1", Permission: "me", EmbdID: "e"}).Error; err != nil {
		t.Fatal(err)
	}
	if n, err := backfillForkDataset(ctx, db, "kb-deleted"); err != nil || n != 0 {
		t.Fatalf("deleted profile = %d, %v; want skipped", n, err)
	}
}

// TestForkSettingsBackfillLocksTheProfileFirst pins review_f_d finding 3: a
// dataset's backfill transaction starts with the profile row FOR UPDATE, so
// on MySQL its plain reads (the dataset, the tenant, the documents without a
// row) take their REPEATABLE READ snapshot only after a concurrent migrator's
// transaction on the dataset has committed.
func TestForkSettingsBackfillLocksTheProfileFirst(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	f := backfillFixture{db: db}
	f.kb(t, "kb-1", "general", "tenant-1", `{}`)
	f.doc(t, "doc-1", "kb-1")
	type statement struct {
		table  string
		locked bool
	}
	var seen []statement
	name := "test:backfill-statements"
	if err := db.Callback().Query().Before("gorm:query").Register(name, func(tx *gorm.DB) {
		_, locked := tx.Statement.Clauses["FOR"]
		seen = append(seen, statement{tx.Statement.Table, locked})
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove(name) })
	if _, err := backfillForkDataset(ctx, db, "kb-1"); err != nil {
		t.Fatal(err)
	}
	if len(seen) == 0 || seen[0] != (statement{"fork_dataset_profile", true}) {
		t.Fatalf("backfill statements %v, want the profile FOR UPDATE first", seen)
	}
	locks := locktest.Record(t, db)
	f.kb(t, "kb-2", "general", "tenant-1", `{}`)
	f.doc(t, "doc-2", "kb-2")
	locks.Reset()
	if _, err := backfillForkDataset(ctx, db, "kb-2"); err != nil {
		t.Fatal(err)
	}
	locks.AssertSequence(t, "fork_dataset_profile", "fork_document_config")
}

// TestServerStartRequiresTheForkSettingsBackfill pins review_f_d finding 4
// and review_f_d_fix finding 2 (operator: migrate first): a server mode
// refuses a database without the backfill marker, with or without fork
// profiles, so no document snapshot copies an uncompleted profile.
func TestServerStartRequiresTheForkSettingsBackfill(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	if err := requireForkSettingsBackfill(ctx, db); !errors.Is(err, errForkSettingsNotBackfilled) {
		t.Fatalf("no profiles, no marker: err = %v, want errForkSettingsNotBackfilled", err)
	}
	backfillFixture{db: db}.kb(t, "kb-1", "general", "tenant-1", `{}`)
	if err := requireForkSettingsBackfill(ctx, db); !errors.Is(err, errForkSettingsNotBackfilled) {
		t.Fatalf("profiles without the backfill: err = %v, want errForkSettingsNotBackfilled", err)
	}
	if err := migrateForkSettingsBackfill(ctx, db); err != nil {
		t.Fatal(err)
	}
	if err := requireForkSettingsBackfill(ctx, db); err != nil {
		t.Fatalf("after the backfill: %v", err)
	}
}

// TestMigrateOnAnEmptyDatabaseRecordsTheBackfill pins review_f_d_fix finding
// 2: --migrate on a database without profiles writes the marker (server modes
// then start), and a profile stored after it (llm_id "" as sent) is not
// completed by a later --migrate.
func TestMigrateOnAnEmptyDatabaseRecordsTheBackfill(t *testing.T) {
	db := setupForkSettingsDB(t)
	ctx := t.Context()
	createForkSettingsTenant(t, db)
	if err := migrateForkSettingsBackfill(ctx, db); err != nil {
		t.Fatal(err)
	}
	if done, err := forkSettingsBackfilled(ctx, db); err != nil || !done {
		t.Fatalf("marker after --migrate on an empty database = %v, %v; want recorded", done, err)
	}
	if err := requireForkSettingsBackfill(ctx, db); err != nil {
		t.Fatalf("server start after --migrate on an empty database: %v", err)
	}
	stored := `{"llm_id":""}`
	backfillFixture{db: db}.kb(t, "kb-1", "general", "tenant-1", stored)
	if err := migrateForkSettingsBackfill(ctx, db); err != nil {
		t.Fatal(err)
	}
	if text, _ := rawConfig(t, db, "fork_dataset_profile", "kb_id", "kb-1"); text != stored {
		t.Fatalf("a later --migrate completed a profile stored after the backfill: %s, want %s", text, stored)
	}
}

// TestMigrateLockRunsWithoutALockOffMySQL pins withMigrateLock's other
// dialects: SQLite has no named locks and its database here belongs to one
// test process, so fn runs on the handle it was given. The MySQL lock is
// pinned by the integration-tier
// TestConcurrentMigratesRunOneAfterTheOtherOnMySQL.
func TestMigrateLockRunsWithoutALockOffMySQL(t *testing.T) {
	db := setupForkSettingsDB(t)
	var got *gorm.DB
	if err := withMigrateLock(t.Context(), db, migrateLockTimeout, func(conn *gorm.DB) error {
		got = conn
		return nil
	}); err != nil {
		t.Fatal(err)
	}
	if got != db {
		t.Fatalf("fn ran on %p, want the given handle %p", got, db)
	}
}

// TestForkSettingsBackfillWithoutForkTables pins that the backfill is a no-op
// on a database that has no fork tables yet.
func TestForkSettingsBackfillWithoutForkTables(t *testing.T) {
	if err := migrateForkSettingsBackfill(t.Context(), setupTaskTestDB(t)); err != nil {
		t.Fatal(err)
	}
}

// TestForkDocumentConfigHasOneCreator pins "no code path may create a partial
// row" (Gate F F2) structurally: outside tests, a fork_document_config row is
// built only by SnapshotDocumentConfig (a full snapshot of the dataset's
// config) and by the lab-data importer (production's full rows). Elsewhere
// (internal/; cmd/ holds only the entrypoints):
//   - an entity.ForkDocumentConfig literal must be empty and be the model
//     argument of a delete, a table check or a model list (an empty literal
//     kept in a variable could be filled and created later);
//   - no variable holds an entity.ForkDocumentConfig value;
//   - no slice, array or map of the entity (or of pointers to it) is built
//     or declared: no such literal (its elements elide their type), no
//     make or new of such a type, no variable of it (var or :=);
//   - no struct field, parameter or result (named or not) has the entity or
//     such a container as its type, no type declaration (defined type or
//     alias) names either, and neither is a written type argument; pointers
//     to the entity stay allowed;
//   - no create, save or raw statement runs on a chain that names the table
//     (Table("fork_document_config") or the entity's TableName()), and no SQL
//     string inserts into it.
//
// It is a syntactic scan, a guard and not a proof. Known limits, each a way
// to build a partial row it does not see (review_round10 findings 5 and 6,
// which found none in the tree): an alias or defined type of a pointer to the
// entity used as a container's element (type P = *entity.ForkDocumentConfig;
// []P{{DocID: id}}); containers nested more than one level
// ([][]entity.ForkDocumentConfig, map[string][]entity.ForkDocumentConfig);
// the bare name ForkDocumentConfig inside package entity; element literals of
// a []any (models := []any{&entity.ForkDocumentConfig{}}, then filled through
// a type assertion); an inferred type argument; a table name built at run
// time.
func TestForkDocumentConfigHasOneCreator(t *testing.T) {
	root := filepath.Join("..")
	allowed := map[string]bool{
		filepath.Join("dao", "fork_profile.go"):              true,
		filepath.Join("forkquery", "labdata", "importer.go"): true,
	}
	var found []string
	err := filepath.WalkDir(root, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() || !strings.HasSuffix(path, ".go") || strings.HasSuffix(path, "_test.go") {
			return nil
		}
		rel, _ := filepath.Rel(root, path)
		if allowed[rel] {
			return nil
		}
		file, err := parser.ParseFile(token.NewFileSet(), path, nil, parser.SkipObjectResolution)
		if err != nil {
			return err
		}
		found = append(found, forkDocumentConfigCreators(rel, file)...)
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	if len(found) > 0 {
		t.Fatalf("fork_document_config rows created outside SnapshotDocumentConfig: %v", found)
	}
	// The pin must see the allowed creators, or it proves nothing.
	for rel := range allowed {
		file, err := parser.ParseFile(token.NewFileSet(), filepath.Join(root, rel), nil, parser.SkipObjectResolution)
		if err != nil {
			t.Fatalf("allowed creator %s: %v", rel, err)
		}
		if len(forkDocumentConfigCreators(rel, file)) == 0 {
			t.Fatalf("the scan finds no creator in the allowed creator %s", rel)
		}
	}
}

// TestForkDocumentConfigCreatorScan pins the scan itself on the creators it
// must refuse and the uses it must admit.
func TestForkDocumentConfigCreatorScan(t *testing.T) {
	for _, tc := range []struct {
		name, body string
		creator    bool
	}{
		{"literal with fields", `tx.Create(&entity.ForkDocumentConfig{DocID: id})`, true},
		{"empty literal filled later", `row := &entity.ForkDocumentConfig{}; row.DocID = id; tx.Create(row)`, true},
		{"empty literal created", `tx.Create(&entity.ForkDocumentConfig{})`, true},
		{"value variable", `var row entity.ForkDocumentConfig; row.DocID = id; tx.Create(&row)`, true},
		{"new", `tx.Create(new(entity.ForkDocumentConfig))`, true},
		{"table name create", `tx.Table("fork_document_config").Create(map[string]any{"doc_id": id})`, true},
		{"TableName create", `tx.Table(entity.ForkDocumentConfig{}.TableName()).Create(map[string]any{"doc_id": id})`, true},
		{"model create", `tx.Model(&entity.ForkDocumentConfig{}).Create(map[string]any{"doc_id": id})`, true},
		{"raw insert", `tx.Exec("INSERT INTO fork_document_config (doc_id) VALUES (?)", id)`, true},
		{"slice literal, elided element type", `rows := []entity.ForkDocumentConfig{{DocID: id, KbID: kb}}; tx.Create(&rows)`, true},
		{"pointer slice literal, elided element type", `tx.Create([]*entity.ForkDocumentConfig{{DocID: id}})`, true},
		{"map literal, elided element type", `rows := map[string]entity.ForkDocumentConfig{"a": {DocID: id}}; _ = rows`, true},
		{"empty slice in a := variable", `rows := []entity.ForkDocumentConfig{}; tx.Find(&rows); tx.Create(&rows)`, true},
		{"make", `rows := make([]entity.ForkDocumentConfig, n); rows[0].DocID = id; tx.Create(&rows)`, true},
		{"slice variable", `var rows []*entity.ForkDocumentConfig; tx.Create(&rows)`, true},
		{"new slice", `tx.Create(new([]entity.ForkDocumentConfig))`, true},
		{"alias of a slice", `type Rows = []entity.ForkDocumentConfig; rows := make(Rows, 1); rows[0].DocID = id; tx.Create(&rows)`, true},
		{"defined slice type", `type Rows []entity.ForkDocumentConfig; rows := make(Rows, 1); tx.Create(&rows)`, true},
		{"defined entity type", `type Row entity.ForkDocumentConfig; var row Row; tx.Table("x").Create(&row)`, true},
		{"struct field array", `type batch struct{ rows [1]entity.ForkDocumentConfig }; var b batch; b.rows[0].DocID = id; tx.Create(&b.rows)`, true},
		{"anonymous struct field", `var b struct{ row entity.ForkDocumentConfig }; b.row.DocID = id; tx.Create(&b.row)`, true},
		{"named result", `mk := func() (row entity.ForkDocumentConfig) { row.DocID = id; return }; r := mk(); tx.Create(&r)`, true},
		{"value parameter", `put := func(row entity.ForkDocumentConfig) { tx.Create(&row) }; _ = put`, true},
		{"type argument", `row := zero[entity.ForkDocumentConfig](); tx.Create(&row)`, true},
		{"one of several type arguments", `rows, _ := zeros[int, []entity.ForkDocumentConfig](); tx.Create(&rows)`, true},
		{"pointer field", `type holder struct{ row *entity.ForkDocumentConfig }; _ = holder{}`, false},
		{"pointer parameter and result", `get := func(id string) (*entity.ForkDocumentConfig, error) { return nil, nil }; _ = get`, false},
		{"delete", `tx.Where("doc_id = ?", id).Delete(&entity.ForkDocumentConfig{})`, false},
		{"table check", `tx.Migrator().HasTable(&entity.ForkDocumentConfig{})`, false},
		{"model list", `models := []any{&entity.ForkDocumentConfig{}}; _ = models`, false},
		{"model list of values", `models := []interface{}{entity.ForkDocumentConfig{}}; _ = models`, false},
		{"helper delete", `removeIDs("fork document configs", &entity.ForkDocumentConfig{}, "doc_id", ids)`, false},
		{"read subquery", `_ = tx.Table("fork_document_config").Select("doc_id")`, false},
		{"pointer result", `var row *entity.ForkDocumentConfig; _ = row`, false},
	} {
		src := "package x\nfunc f() {\n" + tc.body + "\n}\n"
		file, err := parser.ParseFile(token.NewFileSet(), "x.go", src, parser.SkipObjectResolution)
		if err != nil {
			t.Fatalf("%s: %v", tc.name, err)
		}
		if got := len(forkDocumentConfigCreators("x.go", file)) > 0; got != tc.creator {
			t.Errorf("%s: creator = %v, want %v", tc.name, got, tc.creator)
		}
	}
}

// forkDocumentConfigCreators lists the places in file that create, or can
// create, a fork_document_config row (see TestForkDocumentConfigHasOneCreator).
func forkDocumentConfigCreators(rel string, file *ast.File) []string {
	isEntity := func(e ast.Expr) bool {
		sel, ok := e.(*ast.SelectorExpr)
		return ok && sel.Sel.Name == "ForkDocumentConfig"
	}
	// container reports an array, slice or map type whose elements are the
	// entity or pointers to it: its literal's elements elide their type
	// ([]entity.ForkDocumentConfig{{DocID: id}}), so the element literals
	// carry no type the literal rule could see.
	container := func(e ast.Expr) bool {
		var elt ast.Expr
		switch x := e.(type) {
		case *ast.ArrayType:
			elt = x.Elt
		case *ast.MapType:
			elt = x.Value
		default:
			return false
		}
		if star, ok := elt.(*ast.StarExpr); ok {
			elt = star.X
		}
		return isEntity(elt)
	}
	tableRef := func(e ast.Expr) bool {
		switch x := e.(type) {
		case *ast.BasicLit:
			return x.Kind == token.STRING && strings.Contains(x.Value, "fork_document_config")
		case *ast.CallExpr:
			if sel, ok := x.Fun.(*ast.SelectorExpr); ok && sel.Sel.Name == "TableName" {
				lit, ok := sel.X.(*ast.CompositeLit)
				return ok && isEntity(lit.Type)
			}
		case *ast.UnaryExpr:
			lit, ok := x.X.(*ast.CompositeLit)
			return ok && isEntity(lit.Type)
		case *ast.CompositeLit:
			return isEntity(x.Type)
		}
		return false
	}
	methodName := func(call *ast.CallExpr) string {
		switch fn := call.Fun.(type) {
		case *ast.SelectorExpr:
			return fn.Sel.Name
		case *ast.Ident:
			return fn.Name
		}
		return ""
	}
	// Uses an empty literal may have: the model of a delete, a table check or
	// a model list.
	admitted := map[*ast.CompositeLit]bool{}
	var found []string
	ast.Inspect(file, func(n ast.Node) bool {
		switch x := n.(type) {
		case *ast.CallExpr:
			name := methodName(x)
			switch name {
			case "Delete", "HasTable", "DropTable", "AutoMigrate", "removeIDs", "autoMigrateSafely":
				for _, arg := range x.Args {
					if u, ok := arg.(*ast.UnaryExpr); ok {
						arg = u.X
					}
					if lit, ok := arg.(*ast.CompositeLit); ok {
						admitted[lit] = true
					}
				}
			case "Create", "CreateInBatches", "Save", "FirstOrCreate", "Exec", "Raw":
				for _, arg := range x.Args {
					if lit, ok := arg.(*ast.BasicLit); ok && lit.Kind == token.STRING &&
						strings.Contains(strings.ToLower(lit.Value), "insert") && strings.Contains(lit.Value, "fork_document_config") {
						found = append(found, rel+": SQL insert into fork_document_config")
					}
				}
				// The chain the statement runs on: X.Table(...).Model(...).Create(...).
				for e := x.Fun; ; {
					sel, ok := e.(*ast.SelectorExpr)
					if !ok {
						break
					}
					inner, ok := sel.X.(*ast.CallExpr)
					if !ok {
						break
					}
					if n := methodName(inner); (n == "Table" || n == "Model") && len(inner.Args) > 0 && tableRef(inner.Args[0]) {
						found = append(found, rel+": "+name+" on the fork_document_config table")
					}
					e = inner.Fun
				}
			case "new":
				if len(x.Args) == 1 && (isEntity(x.Args[0]) || container(x.Args[0])) {
					found = append(found, rel+": new(entity.ForkDocumentConfig)")
				}
			case "make":
				if len(x.Args) > 0 && container(x.Args[0]) {
					found = append(found, rel+": make of an entity.ForkDocumentConfig slice or map")
				}
			}
		case *ast.CompositeLit:
			if isEntity(x.Type) && (len(x.Elts) > 0 || !admitted[x]) {
				found = append(found, rel+": entity.ForkDocumentConfig literal outside a delete, table check or model list")
			}
			if container(x.Type) {
				found = append(found, rel+": entity.ForkDocumentConfig slice, array or map literal")
			}
			if arr, ok := x.Type.(*ast.ArrayType); ok && arr != nil {
				for _, elt := range x.Elts {
					if u, ok := elt.(*ast.UnaryExpr); ok {
						elt = u.X
					}
					if lit, ok := elt.(*ast.CompositeLit); ok {
						admitted[lit] = true
					}
				}
			}
		case *ast.ValueSpec:
			if isEntity(x.Type) {
				found = append(found, rel+": variable of type entity.ForkDocumentConfig")
			}
			if container(x.Type) {
				found = append(found, rel+": variable of an entity.ForkDocumentConfig slice, array or map type")
			}
		case *ast.Field:
			// A struct field, parameter or result (named or not) of the entity
			// or a container of it holds a zero-value row with no literal.
			if isEntity(x.Type) || container(x.Type) {
				found = append(found, rel+": field, parameter or result of an entity.ForkDocumentConfig value, slice, array or map type")
			}
		case *ast.TypeSpec:
			// A defined type or alias of the entity or a container of it: its
			// make, literal or variable no longer names the entity.
			if isEntity(x.Type) || container(x.Type) {
				found = append(found, rel+": type "+x.Name.Name+" of entity.ForkDocumentConfig or a container of it")
			}
		case *ast.IndexExpr:
			// A type argument: a generic function or type instantiated with
			// the entity can build its zero value.
			if isEntity(x.Index) || container(x.Index) {
				found = append(found, rel+": entity.ForkDocumentConfig as a type argument")
			}
		case *ast.IndexListExpr:
			for _, idx := range x.Indices {
				if isEntity(idx) || container(idx) {
					found = append(found, rel+": entity.ForkDocumentConfig as a type argument")
				}
			}
		}
		return true
	})
	return found
}
