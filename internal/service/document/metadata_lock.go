package document

import (
	"context"
	"errors"
	"time"

	"ragflow/internal/common"
	"ragflow/internal/engine/kvrocks"

	"go.uber.org/zap"
)

// Every writer of a document's metadata reads the whole object, merges into it
// and writes the whole object back, so concurrent writers lose each other's
// values unless the read and the write share one lock. This mirrors the fork's
// DocMetadataService.document_metadata_lock and update_document_metadata
// (rebase invariant L6):
//
//   - key doc_metadata_<doc_id>, 60s lease, up to 30s wait;
//   - fail-open: a contended or unavailable lock is logged and the caller
//     proceeds unserialised;
//   - replacing an existing metadata record requires a renewed lease still held
//     by this caller; otherwise the write is refused (ErrMetadataLeaseLost);
//   - the first insert of absent metadata needs no lease;
//   - the held lock travels in the context, so nested writers on the same
//     document reuse it instead of deadlocking.
const (
	documentMetadataLockTTL  = 60 * time.Second
	documentMetadataLockWait = 30 * time.Second
)

// ErrMetadataLeaseLost reports a refused whole-object metadata replacement.
var ErrMetadataLeaseLost = errors.New("metadata: refusing whole-object replacement without a held lease")

// metadataLease is a held document-metadata lock.
type metadataLease interface {
	Renew(ctx context.Context) bool
	Owned(ctx context.Context) bool
	Release(ctx context.Context) bool
}

// metadataLockFunc acquires a document's metadata lock. It returns a nil lease
// with a nil error when another owner held it for the whole wait, and an error
// when the lock service is unavailable.
type metadataLockFunc func(ctx context.Context, docID string) (metadataLease, error)

type activeMetadataLockKey struct{}

type activeMetadataLock struct {
	docID string
	lease metadataLease // nil when the lock was not acquired
}

func kvrocksMetadataLock(ctx context.Context, docID string) (metadataLease, error) {
	lock := kvrocks.Get().NewLock(documentMetadataLockKey(docID), "", documentMetadataLockTTL, documentMetadataLockWait)
	acquired, err := lock.AcquireWithin(ctx)
	if err != nil || !acquired {
		return nil, err
	}
	return lock, nil
}

// documentMetadataLockKey is the fork's lock key, shared with Python writers.
func documentMetadataLockKey(docID string) string {
	return "doc_metadata_" + docID
}

func heldMetadataLock(ctx context.Context, docID string) (*activeMetadataLock, bool) {
	active, ok := ctx.Value(activeMetadataLockKey{}).(*activeMetadataLock)
	return active, ok && active.docID == docID
}

// WithDocumentMetadataLock runs fn holding docID's metadata lock across fn's
// read and write. A lock already held for docID in ctx is reused.
func (s *DocumentService) WithDocumentMetadataLock(ctx context.Context, docID string, fn func(context.Context) error) error {
	if _, held := heldMetadataLock(ctx, docID); held {
		return fn(ctx)
	}
	lock := s.metadataLock
	if lock == nil {
		lock = kvrocksMetadataLock
	}
	lease, err := lock(ctx, docID)
	switch {
	case err != nil:
		common.Warn("metadata: lock unavailable; writing unserialised", zap.String("docID", docID), zap.Error(err))
	case lease == nil:
		common.Warn("metadata: could not lock document within 30s; writing unserialised", zap.String("docID", docID))
	}
	if lease != nil {
		defer func() {
			if !lease.Release(context.WithoutCancel(ctx)) {
				common.Warn("metadata: releasing lock failed", zap.String("docID", docID))
			}
		}()
	}
	return fn(context.WithValue(ctx, activeMetadataLockKey{}, &activeMetadataLock{docID: docID, lease: lease}))
}

// replacementLeaseValid renews and confirms the held lease before an existing
// metadata record is replaced or partially deleted.
func replacementLeaseValid(ctx context.Context, docID string) bool {
	active, held := heldMetadataLock(ctx, docID)
	if held && active.lease != nil && active.lease.Renew(ctx) && active.lease.Owned(ctx) {
		return true
	}
	common.Error("metadata: refusing replacement", ErrMetadataLeaseLost, zap.String("docID", docID))
	return false
}

// documentMetadataExists reports whether docID has a stored metadata record.
// A lookup failure counts as absent, as in the fork's update path, which then
// inserts.
func (s *DocumentService) documentMetadataExists(ctx context.Context, kbID, tenantID, docID string) bool {
	result, err := s.metadataSvc.SearchMetadata(ctx, kbID, tenantID, []string{docID}, 1)
	if err != nil {
		common.Warn("metadata: existence check failed; treating as absent", zap.String("docID", docID), zap.Error(err))
		return false
	}
	return result != nil && len(result.MetadataRecords) > 0
}
