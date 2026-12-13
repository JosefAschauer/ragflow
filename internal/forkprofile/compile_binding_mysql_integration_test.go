//go:build integration

package forkprofile

import (
	"reflect"
	"testing"

	"ragflow/internal/dao/mysqltest"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"
)

// P5: the binding read on real MySQL tables: the document config's JSON
// column round trip, the profile fallback, create_time order and a stale
// group beside a valid one. It runs on the throwaway database of
// docker/go-lab-mysql-it.sh, one package at a time.
func TestRC650X2P5_ReadOnMySQL(t *testing.T) {
	db := mysqltest.Open(t, "rc650x2_binding_it", "")
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}, &entity.ForkDocumentConfig{},
		&entity.CompilationTemplateGroup{}, &entity.CompilationTemplate{}); err != nil {
		t.Fatal(err)
	}
	forkmodetest.On(t)
	mustCreate(t, db, &entity.ForkDatasetProfile{KbID: "kb-fork", Profile: entity.ForkProfileV1,
		ParserConfig: entity.JSONMap{groupKey: "g-profile"}})
	addGroup(t, db, "g-doc", "t1", valid)
	addTemplate(t, db, "t-c", "g-doc", valid, 30)
	addTemplate(t, db, "t-a", "g-doc", valid, 10)
	addTemplate(t, db, "t-b", "g-doc", valid, 20)
	addGroup(t, db, "g-profile", "t1", valid)
	addTemplate(t, db, "t-profile", "g-profile", valid, 5)
	addDocConfig(t, db, "doc-bound", map[string]any{groupKey: []any{"g-gone", "g-doc"}, "llm_id": " m1 "})

	for _, c := range []struct {
		name, doc string
		want      []string
		llm       string
	}{
		{name: "document config, order and a stale group", doc: "doc-bound", want: []string{"t-a", "t-b", "t-c"}, llm: "m1"},
		{name: "profile fallback", doc: "doc-none", want: []string{"t-profile"}},
	} {
		t.Run(c.name, func(t *testing.T) {
			got, err := ReadCompileBinding(t.Context(), db, "t1", "kb-fork", c.doc)
			if err != nil {
				t.Fatal(err)
			}
			if !reflect.DeepEqual(got.TemplateIDs, c.want) || got.LLMID != c.llm {
				t.Fatalf("binding = %+v, want %v llm %q", got, c.want, c.llm)
			}
		})
	}
}
