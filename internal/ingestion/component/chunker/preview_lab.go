package chunker

import (
	"context"

	"ragflow/internal/ingestion/component/globals"
)

// labPreviewChunks applies the pipeline-preview chunk cap: when set (>= 1),
// only the leading N chunks are kept. This is the single choke point every
// chunker variant flows through, so the cap applies regardless of variant and
// also limits downstream tokenizer work in a preview run. Truncation happens
// before any per-chunk work in the decorator: dropped chunks get no id and no
// image upload. No chunker node (or cap == 0) leaves the chunks untouched.
func labPreviewChunks(ctx context.Context, chunks []map[string]any) []map[string]any {
	if chunkCap := globals.DebugChunkCap(ctx); chunkCap > 0 && len(chunks) > chunkCap {
		return chunks[:chunkCap]
	}
	return chunks
}

// labSkipPreviewMedia drops the raw image bytes of a preview run. kb_id is
// empty only in a pipeline preview; ingestion always supplies a dataset. Image
// bytes are uploaded only when a dataset is present; a preview drops them so
// they are not held in memory for a persist stage that never runs. It reports
// whether the upload is skipped.
func labSkipPreviewMedia(kbID string, chunks []map[string]any) bool {
	if kbID != "" {
		return false
	}
	for _, ck := range chunks {
		delete(ck, "image")
		delete(ck, "media_ref")
	}
	return true
}
