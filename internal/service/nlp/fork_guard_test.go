package nlp

import (
	"context"

	"ragflow/internal/dao"
	"ragflow/internal/engine"

	"gorm.io/gorm"
)

// noForkProfiles is the fork guard of a world without fork-profile datasets.
func noForkProfiles(context.Context, *gorm.DB, []string) error { return nil }

// newTestRetrievalService is NewRetrievalService over a world without
// fork-profile datasets (the guard otherwise needs the process-wide DB).
func newTestRetrievalService(docEngine engine.DocEngine, documentDAO *dao.DocumentDAO) *RetrievalService {
	s := NewRetrievalService(docEngine, documentDAO)
	s.SetForkGuard(noForkProfiles)
	return s
}
