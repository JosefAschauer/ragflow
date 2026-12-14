package types

import "ragflow/internal/common"

// DocumentChunkList is a fork document's chunk list read (ListDocumentChunks):
// a management read of one document's text rows, in prod's list order.
type DocumentChunkList struct {
	IndexName, DatasetID, DocID string
	ChunkIDs                    []string // exact ids (?chunk_ids= / ?id=)
	IDPrefix                    string   // already normalized by service.NormalizeChunkIDPrefix
	AvailableInt                *int
	Keywords                    string // non-empty: coded refusal
	Offset, Limit               int
	Fields                      []string // the caller's projection; the sort keys are fetched and stripped
}

// DocumentImageOwner is the proof read of an image id (FindDocumentImageOwner).
type DocumentImageOwner struct {
	IndexName, DatasetID, ImageID, DocID string // DocID "" on the legacy route
	// Generations are the vision generations to read, resolved by the router.
	Generations []int64
}

// DatasetGraphRow is the read of a dataset's first graph row (DatasetGraph).
type DatasetGraphRow struct {
	IndexName, DatasetID string
	Fields               []string
}

// CodedRefusal is a refusal that carries its application code, so the entries'
// error channels render it as {code, message} and not as a server error. It
// satisfies service.ErrorCoder.
type CodedRefusal struct {
	ErrCode common.ErrorCode
	Message string
}

func (e *CodedRefusal) Error() string { return e.Message }

// Code is the application code of the refusal.
func (e *CodedRefusal) Code() common.ErrorCode { return e.ErrCode }
