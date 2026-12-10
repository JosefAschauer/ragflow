package dataset

import (
	"testing"

	"ragflow/internal/entity"
)

func TestLabNormalizeCompilationKindTimeline(t *testing.T) {
	for _, in := range []string{"timeline", " Timeline "} {
		if got := normalizeCompilationKind(in); got != "Timeline" {
			t.Errorf("normalizeCompilationKind(%q) = %q, want Timeline", in, got)
		}
	}
}

// The structure arm is reached only by an entry with routing variants and no
// task types.
func TestLabCompilationStatusStructureEntryMatchesTimeline(t *testing.T) {
	entry := entity.KnowledgeCompileEntry{DatasetID: "kb", DocID: "structure", Variants: []string{"structure"}}
	if !compilationStatusEntryMatches(entry, "Timeline") {
		t.Errorf("structure entry without task types must match kind Timeline")
	}
}

// TestLabCompilationQueueCountsTimeline restores the Timeline count of
// TestCompilationQueueCountsPreserveDuplicatesAndRouting from the upstream
// parent of the timeline removal.
func TestLabCompilationQueueCountsTimeline(t *testing.T) {
	db := setupCompilationStatusTestDB(t)
	entries := []entity.KnowledgeCompileEntry{
		{DatasetID: "kb", DocID: "same", QueuePosition: 1, TaskTypes: []string{"Graph"}},
		{DatasetID: "kb", DocID: "same", QueuePosition: 2, TaskTypes: []string{"Graph"}},
		{DatasetID: "kb", DocID: "timeline", QueuePosition: 3, Variants: []string{"structure"}, TaskTypes: []string{"Timeline"}},
		{DatasetID: "kb", DocID: "structure", QueuePosition: 4, Variants: []string{"structure"}},
		{DatasetID: "kb", DocID: "wiki", QueuePosition: 5, Variants: []string{"wiki"}},
		{DatasetID: "kb", DocID: "unscoped", QueuePosition: 6},
		{DatasetID: "other-kb", DocID: "same", QueuePosition: 1, TaskTypes: []string{"Graph"}},
	}
	for _, table := range []string{(entity.KnowledgeCompileBacklog{}).TableName(), (entity.KnowledgeCompileInflight{}).TableName()} {
		if err := db.Table(table).Create(&entries).Error; err != nil {
			t.Fatal(err)
		}
		for _, tc := range []struct {
			kind string
			want int
		}{
			{"", 6}, {"Graph", 4}, {"Timeline", 3}, {"PageIndex", 2}, {"Wiki", 2},
		} {
			count, err := countCompilationStatusEntries(t.Context(), db, table, "kb", tc.kind)
			if err != nil || count != tc.want {
				t.Errorf("%s kind=%q count=%d want=%d err=%v", table, tc.kind, count, tc.want, err)
			}
		}
	}
}
