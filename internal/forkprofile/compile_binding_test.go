package forkprofile

import (
	"net/url"
	"reflect"
	"regexp"
	"strings"
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"github.com/glebarez/sqlite"
	"gorm.io/gorm"
)

const groupKey = "compilation_template_group_id"

// bindingDB is a database with the four tables the binding read touches,
// one dataset with a fork profile (kb-fork, config profileConfig) and one
// without (kb-plain). Tenant t1 owns every group the cells name valid.
func bindingDB(t *testing.T, profileConfig map[string]any) *gorm.DB {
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
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{},
		&entity.CompilationTemplateGroup{}, &entity.CompilationTemplate{}); err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-fork", Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap(profileConfig)}).Error; err != nil {
		t.Fatal(err)
	}
	return db
}

func mustCreate(t *testing.T, db *gorm.DB, row any) {
	t.Helper()
	if err := db.Create(row).Error; err != nil {
		t.Fatal(err)
	}
}

func addGroup(t *testing.T, db *gorm.DB, id, tenant, status string) {
	t.Helper()
	mustCreate(t, db, &entity.CompilationTemplateGroup{ID: id, TenantID: tenant, Name: id, Scope: "tenant", Status: &status})
}

// addTemplate stores a template of group (nil group: none) with an explicit
// create_time, so a cell controls the order the read must return.
func addTemplate(t *testing.T, db *gorm.DB, id, group, status string, createTime int64) {
	t.Helper()
	row := &entity.CompilationTemplate{ID: id, Name: id, Kind: "wiki", Config: entity.JSONMap{}, GroupID: &group, Status: &status}
	row.CreateTime = &createTime
	mustCreate(t, db, row)
}

func addDocConfig(t *testing.T, db *gorm.DB, doc string, config map[string]any) {
	t.Helper()
	mustCreate(t, db, &entity.ForkDocumentConfig{DocID: doc, KbID: "kb-fork", ParserConfig: entity.JSONMap(config)})
}

const valid = "1"

// seedValidGroups is the fixture of the P1 cells: valid groups g1 and g2 of
// t1, each with one valid template (t-g1, t-g2).
func seedValidGroups(t *testing.T, db *gorm.DB) {
	t.Helper()
	for i, g := range []string{"g1", "g2"} {
		addGroup(t, db, g, "t1", valid)
		addTemplate(t, db, "t-"+g, g, valid, int64(100+i))
	}
}

// P1: the effective config rule, the key shapes, the llm_id.
func TestRC650X2P1_ReadCells(t *testing.T) {
	type cell struct {
		name    string
		profile map[string]any
		doc     map[string]any // nil: the document has no config row
		kb      string         // "" is kb-fork
		off     bool
		want    []string
		llm     string
	}
	for _, c := range []cell{
		{name: "document config, list", doc: map[string]any{groupKey: []any{"g1"}}, want: []string{"t-g1"}},
		{name: "document config, scalar", doc: map[string]any{groupKey: "g1"}, want: []string{"t-g1"}},
		{name: "document config, ext form", doc: map[string]any{"ext": map[string]any{groupKey: "g1"}}, want: []string{"t-g1"}},
		{name: "top level empty list wins over ext", doc: map[string]any{groupKey: []any{}, "ext": map[string]any{groupKey: "g1"}}},
		{name: "two groups keep their order", doc: map[string]any{groupKey: []any{"g2", "g1"}}, want: []string{"t-g2", "t-g1"}},
		{name: "document config wins over the profile", profile: map[string]any{groupKey: "g1"},
			doc: map[string]any{groupKey: "g2"}, want: []string{"t-g2"}},
		{name: "no document row: the profile's binding", profile: map[string]any{groupKey: "g1"}, want: []string{"t-g1"}},
		{name: "empty document row: unbound although the profile binds", profile: map[string]any{groupKey: "g1"},
			doc: map[string]any{}},
		{name: "neither binds"},
		{name: "non-string member beside a valid one", doc: map[string]any{groupKey: []any{1, "g1"}}, want: []string{"t-g1"}},
		{name: "upstream keys alone are ignored", doc: map[string]any{"compilation_template_id": "t-g1",
			"compilation_template_group_ids": []any{"g1"}}},
		{name: "no fork profile", doc: map[string]any{groupKey: "g1"}, kb: "kb-plain"},
		{name: "fork mode off", doc: map[string]any{groupKey: "g1"}, off: true},
		{name: "llm_id is stripped", doc: map[string]any{groupKey: "g1", "llm_id": " m1 "}, want: []string{"t-g1"}, llm: "m1"},
		{name: "llm_id absent", doc: map[string]any{groupKey: "g1"}, want: []string{"t-g1"}},
		{name: "llm_id not a string", doc: map[string]any{groupKey: "g1", "llm_id": 7}, want: []string{"t-g1"}},
		{name: "document row without llm_id: the profile's llm_id is not used", profile: map[string]any{groupKey: "g1", "llm_id": "pm"},
			doc: map[string]any{groupKey: "g1"}, want: []string{"t-g1"}},
		{name: "llm_id of the profile when the document has no row", profile: map[string]any{groupKey: "g1", "llm_id": "pm"},
			want: []string{"t-g1"}, llm: "pm"},
	} {
		t.Run(c.name, func(t *testing.T) {
			db := bindingDB(t, c.profile)
			seedValidGroups(t, db)
			if c.doc != nil {
				addDocConfig(t, db, "doc-1", c.doc)
			}
			if c.off {
				forkmodetest.Off(t)
			} else {
				forkmodetest.On(t)
			}
			kb := c.kb
			if kb == "" {
				kb = "kb-fork"
			}
			got, err := ReadCompileBinding(t.Context(), db, "t1", kb, "doc-1")
			if err != nil {
				t.Fatalf("ReadCompileBinding: %v", err)
			}
			if !reflect.DeepEqual(got.TemplateIDs, c.want) && (len(got.TemplateIDs) != 0 || len(c.want) != 0) {
				t.Fatalf("TemplateIDs = %v, want %v", got.TemplateIDs, c.want)
			}
			if got.LLMID != c.llm {
				t.Fatalf("LLMID = %q, want %q", got.LLMID, c.llm)
			}
			if got.Bound() != (len(c.want) > 0) {
				t.Fatalf("Bound = %v with %v", got.Bound(), got.TemplateIDs)
			}
		})
	}
}

// P6: the resolution of a group id list, by prod's rule: a stale group
// resolves to nothing, an invalid row is dropped, create_time orders, an id
// is returned once.
func TestRC650X2P6_ResolveCells(t *testing.T) {
	one := func(t *testing.T, db *gorm.DB) {
		addGroup(t, db, "g1", "t1", valid)
		addTemplate(t, db, "t-g1", "g1", valid, 1)
	}
	for _, c := range []struct {
		name   string
		seed   func(t *testing.T, db *gorm.DB)
		groups []string
		want   []string
	}{
		{name: "a missing group beside a valid one", groups: []string{"g-gone", "g1"}, want: []string{"t-g1"}, seed: one},
		{name: "a group of another tenant", groups: []string{"g-foreign", "g1"}, want: []string{"t-g1"},
			seed: func(t *testing.T, db *gorm.DB) {
				one(t, db)
				addGroup(t, db, "g-foreign", "t2", valid)
				addTemplate(t, db, "t-foreign", "g-foreign", valid, 2)
			}},
		{name: "an invalid group", groups: []string{"g-off", "g1"}, want: []string{"t-g1"},
			seed: func(t *testing.T, db *gorm.DB) {
				one(t, db)
				addGroup(t, db, "g-off", "t1", "0")
				addTemplate(t, db, "t-off", "g-off", valid, 2)
			}},
		{name: "an invalid template is dropped", groups: []string{"g1"}, want: []string{"t-g1"},
			seed: func(t *testing.T, db *gorm.DB) { one(t, db); addTemplate(t, db, "t-off", "g1", "0", 2) }},
		{name: "a group with no template, alone", groups: []string{"g-empty"},
			seed: func(t *testing.T, db *gorm.DB) { addGroup(t, db, "g-empty", "t1", valid) }},
		{name: "a group with no template beside a valid one", groups: []string{"g-empty", "g1"}, want: []string{"t-g1"},
			seed: func(t *testing.T, db *gorm.DB) { one(t, db); addGroup(t, db, "g-empty", "t1", valid) }},
		{name: "templates come in create_time order", groups: []string{"g1"}, want: []string{"t-a", "t-b", "t-c"},
			seed: func(t *testing.T, db *gorm.DB) {
				addGroup(t, db, "g1", "t1", valid)
				addTemplate(t, db, "t-c", "g1", valid, 30)
				addTemplate(t, db, "t-a", "g1", valid, 10)
				addTemplate(t, db, "t-b", "g1", valid, 20)
			}},
		{name: "groups keep their order, each template once", groups: []string{"g2", "g1", "g2"}, want: []string{"t-g2", "t-g1"},
			seed: func(t *testing.T, db *gorm.DB) {
				one(t, db)
				addGroup(t, db, "g2", "t1", valid)
				addTemplate(t, db, "t-g2", "g2", valid, 9)
			}},
	} {
		t.Run(c.name, func(t *testing.T) {
			db := bindingDB(t, nil)
			c.seed(t, db)
			got, err := resolveTemplateIDs(t.Context(), db, "t1", c.groups)
			if err != nil {
				t.Fatalf("resolveTemplateIDs: %v", err)
			}
			if !reflect.DeepEqual(got, c.want) && (len(got) != 0 || len(c.want) != 0) {
				t.Fatalf("ids = %v, want %v", got, c.want)
			}
		})
	}
}

// A database error fails the read and returns no binding; a stale group
// beside it never turns an error into a skip.
func TestRC650X2P6_DBErrors(t *testing.T) {
	for _, table := range []string{"compilation_template", "compilation_template_group"} {
		t.Run("dropped "+table, func(t *testing.T) {
			db := bindingDB(t, map[string]any{groupKey: "g1"})
			seedValidGroups(t, db)
			forkmodetest.On(t)
			if err := db.Migrator().DropTable(table); err != nil {
				t.Fatal(err)
			}
			got, err := ReadCompileBinding(t.Context(), db, "t1", "kb-fork", "doc-1")
			if err == nil {
				t.Fatalf("no error; binding %+v", got)
			}
			if got.Bound() || got.LLMID != "" || len(got.TemplateIDs) != 0 {
				t.Fatalf("binding %+v returned with the error", got)
			}
		})
	}
}

// Each new query binds every value (no value in the SQL text) and carries
// the predicates prod's resolution has.
func TestRC650X2P6_QueryShapes(t *testing.T) {
	db := bindingDB(t, nil)
	dry := db.Session(&gorm.Session{DryRun: true})
	var ids []string
	stmt := groupQuery(dry, "tenant-x", "group-x").Pluck("id", &ids).Statement
	sql := stmt.SQL.String()
	t.Logf("group query: %s vars=%v", sql, stmt.Vars)
	if !regexp.MustCompile(`\bid = \?`).MatchString(sql) {
		t.Errorf("group query lacks the id predicate: %s", sql)
	}
	for _, want := range []string{"tenant_id = ?", "status = ?"} {
		if !strings.Contains(sql, want) {
			t.Errorf("group query lacks %q: %s", want, sql)
		}
	}
	if strings.Contains(sql, "tenant-x") || strings.Contains(sql, "group-x") {
		t.Errorf("group query inlines a value: %s", sql)
	}
	stmt = templatesQuery(dry, "group-x").Pluck("id", &ids).Statement
	sql = stmt.SQL.String()
	t.Logf("template query: %s vars=%v", sql, stmt.Vars)
	for _, want := range []string{"group_id = ?", "status = ?", "ORDER BY create_time ASC"} {
		if !strings.Contains(sql, want) {
			t.Errorf("template query lacks %q: %s", want, sql)
		}
	}
	if strings.Contains(sql, "group-x") {
		t.Errorf("template query inlines a value: %s", sql)
	}
}
