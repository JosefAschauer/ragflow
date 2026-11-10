package dao

import (
	"strings"
	"testing"

	"ragflow/internal/entity"
)

// Classify compares the distinct request ids with the profiled ones: a
// repeated fork id is still ForkAll (P4e), a fork id beside a plain one is
// ForkMixed, no profiled id is ForkNone, and a failed read is an error.
func TestForkProfileClassify(t *testing.T) {
	db := setupTaskTestDB(t)
	if err := db.AutoMigrate(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	ctx := t.Context()
	dao := NewForkProfileDAO()
	for _, kb := range []string{"fork-a", "fork-b"} {
		if err := dao.Create(ctx, db, &entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1}); err != nil {
			t.Fatal(err)
		}
	}
	for _, tc := range []struct {
		ids  []string
		want ForkScope
	}{
		{nil, ForkNone},
		{[]string{"plain"}, ForkNone},
		{[]string{"plain", "plain"}, ForkNone},
		{[]string{"fork-a"}, ForkAll},
		{[]string{"fork-a", "fork-a"}, ForkAll},
		{[]string{"fork-a", "fork-b", "fork-a"}, ForkAll},
		{[]string{"fork-a", "plain"}, ForkMixed},
		{[]string{"plain", "fork-b", "fork-b"}, ForkMixed},
	} {
		got, err := dao.Classify(ctx, db, tc.ids)
		if err != nil || got != tc.want {
			t.Errorf("Classify(%v) = %v, %v; want %v", tc.ids, got, err, tc.want)
		}
	}
	if err := db.Migrator().DropTable(&entity.ForkDatasetProfile{}); err != nil {
		t.Fatal(err)
	}
	if got, err := dao.Classify(ctx, db, []string{"fork-a"}); err == nil || got != ForkNone {
		t.Errorf("failed read = %v, %v; want an error", got, err)
	}
}

// The refusal texts name their lab refusal and carry none of the substrings
// upstream's error mappings react to.
func TestForkRetrievalRefusalTexts(t *testing.T) {
	for err, name := range map[error]string{ErrForkRetrieval: "fork_retrieval", ErrForkMixedRetrieval: "fork_profile_mixed",
		ErrForkNavigation: "fork_navigation"} {
		text := err.Error()
		if !strings.HasSuffix(text, "(lab refusal "+name+")") {
			t.Errorf("%q does not name %s", text, name)
		}
		for _, bad := range []string{"not_found", "401", "unauthorized"} {
			if strings.Contains(strings.ToLower(text), bad) {
				t.Errorf("%q contains %q", text, bad)
			}
		}
	}
}
