package document

import (
	"encoding/json"
	"errors"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/ingestion/forkrun"
)

// TestIngestEnableVisionRAG pins the ingest request's enable_vision_rag
// (_run_sync, document_api.py:1568-1571, 1627-1630; plan v1 F4, the F-e
// hand-off; review_f_f findings 1 and 5): a present value that is not a
// boolean (null included) answers the fork's ARGUMENT_ERROR before anything
// changes; on a re-parse the admission judges the toggled config and the
// toggle is written after it and before the clear; a skipped completed
// document and the other run values store it too; a fork document without
// its row is refused before the clear.
func TestIngestEnableVisionRAG(t *testing.T) {
	for _, raw := range []string{`"yes"`, `null`, `1`, `{}`} {
		f := forkPatchFixture(t, `{"chunk_token_num":7}`)
		code, err := f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1"}, Run: "1", Delete: true,
			EnableVisionRAG: json.RawMessage(raw)})
		if code != common.CodeArgumentError || err == nil || err.Error() != `"enable_vision_rag" must be a boolean.` {
			t.Fatalf("%s: Ingest = %v, %v", raw, code, err)
		}
		if f.forkRow() != `{"chunk_token_num":7}` || f.log.String() != "" || len(f.publisher.messages) != 0 {
			t.Fatalf("%s: the refused request changed the document (row %s, log %q)", raw, f.forkRow(), f.log.String())
		}
	}

	f := forkPatchFixture(t, `{"chunk_token_num":7,"enable_vision_rag":true}`)
	atPurge := ""
	f.purger.onPurge = func(string) { atPurge = f.forkRow() }
	code, err := f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1"}, Run: "1", Delete: true,
		EnableVisionRAG: json.RawMessage(`false`)})
	if code != common.CodeSuccess || err != nil {
		t.Fatalf("parse start: Ingest = %v, %v", code, err)
	}
	if got := f.forkRow(); got != `{"chunk_token_num":7,"enable_vision_rag":false}` || len(f.publisher.messages) != 1 {
		t.Fatalf("parse start: row %s, enqueued %d", got, len(f.publisher.messages))
	}
	// The re-parse admission judged the toggled config (L32), not the stored
	// one, before the purge.
	if config, _ := f.admitter.calls[0].records[0]["parser_config"].(map[string]any); config["enable_vision_rag"] != false {
		t.Fatalf("admission judged %v; want the request's enable_vision_rag", f.admitter.calls[0].records[0]["parser_config"])
	}
	if log := f.log.String(); !strings.Contains(log, "admit doc-1, purge doc-1") {
		t.Fatalf("log = %q", log)
	}
	// The fork writes the toggle before it deletes the prior output.
	if atPurge != `{"chunk_token_num":7,"enable_vision_rag":false}` {
		t.Fatalf("row when the purge started = %s; want the toggle already written", atPurge)
	}

	// A refused admission writes nothing: the toggle, the clear and the
	// enqueue all wait for it.
	f = forkPatchFixture(t, `{"chunk_token_num":7}`)
	f.admitter.refuse["doc-1"] = []string{"vision:sparse_mode"}
	if code, err := f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1"}, Run: "1", Delete: true,
		EnableVisionRAG: json.RawMessage(`true`)}); code != common.CodeDataError || !errors.Is(err, forkrun.ErrNotAdmitted) ||
		err.Error() != "document doc-1: fork profile: stage not admitted: vision:sparse_mode" {
		t.Fatalf("refused admission: Ingest = %v, %v; want doc-1's refusal", code, err)
	}
	if got := f.forkRow(); got != `{"chunk_token_num":7}` || strings.Contains(f.log.String(), "purge") || len(f.publisher.messages) != 0 {
		t.Fatalf("refused admission: row %s, log %q", got, f.log.String())
	}

	// run=1 without delete skips a completed document (upstream Go) but
	// stores its toggle, as the fork's loop does for every document.
	f = forkPatchFixture(t, `{"chunk_token_num":7}`)
	if code, err := f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1"}, Run: "1",
		EnableVisionRAG: json.RawMessage(`false`)}); code != common.CodeSuccess || err != nil {
		t.Fatalf("completed, no delete: Ingest = %v, %v", code, err)
	}
	if got := f.forkRow(); got != `{"chunk_token_num":7,"enable_vision_rag":false}` || len(f.publisher.messages) != 0 {
		t.Fatalf("completed, no delete: row %s, enqueued %d", got, len(f.publisher.messages))
	}

	f = forkPatchFixture(t, `{"chunk_token_num":7}`)
	if code, err := f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1"}, Run: "0",
		EnableVisionRAG: json.RawMessage(`true`)}); code != common.CodeSuccess || err != nil {
		t.Fatalf("run 0: Ingest = %v, %v", code, err)
	}
	if got := f.forkRow(); got != `{"chunk_token_num":7,"enable_vision_rag":true}` {
		t.Fatalf("run 0: row %s", got)
	}

	f = forkPatchFixture(t, "")
	code, err = f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1"}, Run: "1", Delete: true,
		EnableVisionRAG: json.RawMessage(`true`)})
	if code != common.CodeDataError || !errors.Is(err, dao.ErrNoDocumentConfig) || !strings.HasPrefix(err.Error(), "enable_vision_rag: ") {
		t.Fatalf("no fork row: Ingest = %v, %v", code, err)
	}
	if got := f.log.String(); got != "" || len(f.publisher.messages) != 0 {
		t.Fatalf("no fork row: the refusal cleared or enqueued: %q", got)
	}
}

// TestIngestEnableVisionRAGInRequestOrder pins review_f_f_fix N4: the toggle
// of a skipped completed document is written in the request's order, so a
// document before it that fails to start stops the request before it, as
// the fork's loop stops.
func TestIngestEnableVisionRAGInRequestOrder(t *testing.T) {
	f := forkPatchFixture(t, `{"chunk_token_num":7}`)
	f.document("doc-2", "kb-1")
	if err := f.db.Exec("INSERT INTO fork_document_config (doc_id, kb_id, parser_config) VALUES (?, ?, ?)", "doc-2", "kb-1", `{"x":1}`).Error; err != nil {
		t.Fatal(err)
	}
	// doc-1 starts (its last run failed) but has no readable source.
	if err := f.db.Model(&entity.Document{}).Where("id = ?", "doc-1").Update("location", "").Error; err != nil {
		t.Fatal(err)
	}
	if err := f.db.Model(&entity.IngestionTask{}).Where("document_id = ?", "doc-1").Update("status", common.FAILED).Error; err != nil {
		t.Fatal(err)
	}
	code, err := f.svc.Ingest(documentTestContextFor(t.Context(), "tenant-1"), &IngestDocumentRequest{DocIDs: []string{"doc-1", "doc-2"}, Run: "1",
		EnableVisionRAG: json.RawMessage(`true`)})
	if code != common.CodeExceptionError || err == nil || err.Error() != "document location is empty" {
		t.Fatalf("Ingest = %v, %v; want doc-1's start failure", code, err)
	}
	var texts []string
	if err := f.db.Table("fork_document_config").Where("doc_id = ?", "doc-2").Pluck("parser_config", &texts).Error; err != nil || len(texts) != 1 {
		t.Fatal(err)
	}
	if texts[0] != `{"x":1}` {
		t.Fatalf("doc-2 row = %s; the request stopped at doc-1 before it", texts[0])
	}
}
