package engine

import (
	"context"

	"ragflow/internal/engine/types"
)

// The named management reads of a fork dataset's rows. The qdrant router
// implements them: a fork-profile dataset is read by the bounded engine
// through typed requests (no SearchRequest and no free filter, so no
// retrieval site can reach them by building a request shape), and an upstream
// dataset answers served=false so that the caller's own Search runs. Each read
// has its own interface, so an engine may serve one without the others.
type (
	documentChunkLister interface {
		ListDocumentChunks(ctx context.Context, q types.DocumentChunkList) (*types.SearchResult, bool, error)
	}
	documentImageOwnerFinder interface {
		FindDocumentImageOwner(ctx context.Context, q types.DocumentImageOwner) (docID string, served bool, err error)
	}
	datasetGraphReader interface {
		DatasetGraph(ctx context.Context, q types.DatasetGraphRow) (*types.SearchResult, bool, error)
	}
)

// ListDocumentChunks asks the engine for a fork document's chunk list. A nil
// engine or one without the read answers served=false: the caller then runs
// its existing Search.
func ListDocumentChunks(ctx context.Context, docEngine DocEngine, q types.DocumentChunkList) (*types.SearchResult, bool, error) {
	reader, ok := docEngine.(documentChunkLister)
	if !ok {
		return nil, false, nil
	}
	return reader.ListDocumentChunks(ctx, q)
}

// FindDocumentImageOwner asks the engine which document owns the image id of
// a fork dataset. served=false: the caller runs its existing Search.
func FindDocumentImageOwner(ctx context.Context, docEngine DocEngine, q types.DocumentImageOwner) (string, bool, error) {
	finder, ok := docEngine.(documentImageOwnerFinder)
	if !ok {
		return "", false, nil
	}
	return finder.FindDocumentImageOwner(ctx, q)
}
