package component

// labPublishPreviewFile passes in-memory bytes through to the File output when
// present (pipeline preview, where no document row exists in storage). The
// downstream Parser reads `binary` first and skips the doc_id → storage lookup,
// so a preview run parses the uploaded file without a persisted document.
// Persist runs set no `binary`, so they keep resolving from storage.
func labPublishPreviewFile(out map[string]any, in fileInputs) {
	if len(in.binary) > 0 {
		out["binary"] = in.binary
	}
}

// labPreviewFileInputs is the pipeline-preview fast path of parseFileInputs:
// in-memory bytes supplied via the graph input `binary` (no persisted
// document) are used directly, skipping the doc_id → storage resolution. The
// executor sets `binary` only for a preview run.
func labPreviewFileInputs(inputs map[string]any) (fileInputs, bool) {
	b, ok := inputs["binary"].([]byte)
	if !ok || len(b) == 0 {
		return fileInputs{}, false
	}
	out := fileInputs{binary: b}
	if n, ok := getString(inputs, "name"); ok && n != "" {
		out.name = n
	}
	return out, true
}
