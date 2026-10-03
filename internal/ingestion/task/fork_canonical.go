package task

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"time"

	"ragflow/internal/storage"
	"ragflow/internal/visioncanonical"
)

// ObjectPutFunc stores one object. The default is the configured storage
// backend's Put, the Go counterpart of the fork's STORAGE_IMPL.put.
type ObjectPutFunc func(ctx context.Context, bucket, key string, data []byte) error

func storagePut(ctx context.Context, bucket, key string, data []byte) error {
	backend := storage.GetStorageFactory().GetStorage()
	if backend == nil {
		return errors.New("no storage backend registered")
	}
	return backend.Put(ctx, bucket, key, data)
}

// WithObjectPutFunc replaces object storage for the fork canonical stage.
func (s *PipelineExecutor) WithObjectPutFunc(f ObjectPutFunc) *PipelineExecutor {
	s.objectPut = f
	return s
}

// ApplyForkCanonical applies a validated fork canonical result through the
// upstream write path (rebase invariant L4). Fork rows are final canonical rows:
// they never pass through ProcessChunksForPipeline, which requires "text",
// overwrites create_time, regenerates ids and reprocesses positions. In the
// fork's insert order it stores image objects, stamps availability for a
// disabled document, then writes rows with chunkIndexWriter (compensating a
// failed write). The fork's outline write returns as PipelineResult.Metadata
// for the unchanged document-state finalizer, even when there are no rows.
//
// Embeddings are not computed here; this stage is not yet dispatched.
func (s *PipelineExecutor) ApplyForkCanonical(ctx context.Context, result *visioncanonical.Result, start time.Time) (*PipelineResult, error) {
	if result == nil {
		return nil, errors.New("fork canonical: nil result")
	}
	if result.Scope.DocID != s.taskCtx.Doc.ID || result.Scope.KBID != s.taskCtx.Doc.KbID ||
		result.Scope.TenantID != s.taskCtx.Tenant.ID {
		return nil, errors.New("fork canonical: result scope does not match the task")
	}
	chunks := make([]map[string]any, 0, len(result.Chunks))
	for i, raw := range result.Chunks {
		chunk, err := decodeNumberPreserving(raw)
		if err != nil {
			return nil, fmt.Errorf("fork canonical: chunk %d: %w", i, err)
		}
		chunks = append(chunks, chunk)
	}
	var metadata map[string]any
	if result.DocumentMetadata != nil {
		var err error
		if metadata, err = decodeNumberPreserving(result.DocumentMetadata); err != nil {
			return nil, fmt.Errorf("fork canonical: document metadata: %w", err)
		}
	}
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	put := s.objectPut
	if put == nil {
		put = storagePut
	}
	for _, object := range result.Objects {
		data, err := base64.StdEncoding.DecodeString(object.BytesB64)
		if err != nil {
			return nil, fmt.Errorf("fork canonical: object %s/%s: %w", object.Bucket, object.Key, err)
		}
		if err := put(ctx, object.Bucket, object.Key, data); err != nil {
			return nil, fmt.Errorf("fork canonical: store object %s/%s: %w", object.Bucket, object.Key, err)
		}
	}
	if len(chunks) > 0 {
		s.stampDocumentAvailability(ctx, chunks)
		if err := s.indexWriter.Write(ctx, chunks); err != nil {
			if cleanupErr := s.compensateFailedIndexWrite(ctx, chunks); cleanupErr != nil {
				return nil, fmt.Errorf("write chunks: %w; compensate partial index write: %v", err, cleanupErr)
			}
			return nil, fmt.Errorf("write chunks: %w", err)
		}
	}
	return &PipelineResult{
		DocID:      s.taskCtx.Doc.ID,
		KbID:       s.taskCtx.Doc.KbID,
		Metadata:   metadata,
		ChunkCount: countOriginalChunkIDs(chunks),
		Duration:   s.terminalDuration(start),
		DocName:    docNameValue(s.taskCtx.Doc.Name),
	}, nil
}

// decodeNumberPreserving decodes a JSON object keeping numbers as json.Number,
// so values and their spelling reach the engine unchanged (rebase invariant L2).
func decodeNumberPreserving(raw json.RawMessage) (map[string]any, error) {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	var value map[string]any
	if err := decoder.Decode(&value); err != nil {
		return nil, err
	}
	if value == nil {
		return nil, errors.New("not a JSON object")
	}
	return value, nil
}
