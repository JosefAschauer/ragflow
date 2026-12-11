//go:build integration

package knowledge_compile

import (
	"context"

	"ragflow/internal/engine"
)

// WriteMergedStructureForIntegration runs the compile writer's
// WriteMergedStructure on eng, tokenizing in English and recording no history.
// It exists for the integration tier of the packages that read what the writer
// writes (datasetartifact's structure routes), so their fixtures are the
// writer's own rows; it is compiled only with the integration tag.
func WriteMergedStructureForIntegration(ctx context.Context, eng engine.DocEngine, tenant, kb string, buckets []StructureBucket) error {
	w := engineWriter{
		eng:             eng,
		resolveLanguage: func(context.Context, string) (string, error) { return "English", nil },
	}
	return w.WriteMergedStructure(ctx, tenant, kb, buckets)
}
