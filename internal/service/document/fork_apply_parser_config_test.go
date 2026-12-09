package document

import (
	"errors"
	"fmt"
	"slices"
	"sort"
	"strings"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/dao"
	"ragflow/internal/dao/locktest"
	"ragflow/internal/entity"
	"ragflow/internal/forksettings"

	"gorm.io/gorm"
)

// forkApplyDoc is one document of a forkApplyFixture: its upstream columns,
// parse state and fork row (row "": no fork row).
type forkApplyDoc struct {
	id, name, docType, parserID string
	chunks                      int64
	progress                    float64
	row                         string
}

// forkApplyFixture is a fork dataset kb-1 whose method is kbParserID and
// whose upstream parser_config is the stale create-time general template
// (it declares image and email, R1 #5), its profile config, and docs.
func forkApplyFixture(t *testing.T, kbParserID, profileText string, docs ...forkApplyDoc) *gorm.DB {
	t.Helper()
	db := setupConcurrentServiceTestDB(t)
	pushServiceDB(t, db)
	insertTestKB(t, "kb-1", "tenant-1", int64(len(docs)), 30, 10)
	if err := db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-1").Updates(map[string]any{
		"parser_id": kbParserID, "parser_config": generalParserConfig(),
	}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Create(&entity.ForkDatasetProfile{KbID: "kb-1", Profile: entity.ForkProfileV1}).Error; err != nil {
		t.Fatal(err)
	}
	if err := db.Exec("UPDATE fork_dataset_profile SET parser_config = ? WHERE kb_id = ?", profileText, "kb-1").Error; err != nil {
		t.Fatal(err)
	}
	for _, d := range docs {
		insertNamedTestDoc(t, d.id, "kb-1", d.name, 0, 0)
		if err := db.Model(&entity.Document{}).Where("id = ?", d.id).Updates(map[string]any{
			"type": d.docType, "parser_id": d.parserID, "chunk_num": d.chunks, "progress": d.progress,
		}).Error; err != nil {
			t.Fatal(err)
		}
		if d.row == "" {
			continue
		}
		if err := db.Create(&entity.ForkDocumentConfig{DocID: d.id, KbID: "kb-1"}).Error; err != nil {
			t.Fatal(err)
		}
		if err := db.Exec("UPDATE fork_document_config SET parser_config = ? WHERE doc_id = ?", d.row, d.id).Error; err != nil {
			t.Fatal(err)
		}
	}
	return db
}

func forkApply(t *testing.T, svc *DocumentService) (*ApplyDatasetParserConfigResponse, common.ErrorCode, error) {
	t.Helper()
	if svc == nil {
		svc = testDocumentService(t)
	}
	return svc.ApplyDatasetParserConfig(documentTestContext(t.Context()), "kb-1", nil)
}

// forkDocState is a document's parser_id, parse state and fork row (JSON in
// the ports' value model, so it compares with a profile text's encoding).
func forkDocState(t *testing.T, db *gorm.DB, id string) (parserID, row string, chunks int64, progress float64) {
	t.Helper()
	var doc entity.Document
	if err := db.Where("id = ?", id).Take(&doc).Error; err != nil {
		t.Fatal(err)
	}
	text, ok := forkRowText(t, id)
	if !ok {
		return doc.ParserID, "", doc.ChunkNum, doc.Progress
	}
	return doc.ParserID, canonicalForkJSON(t, text), doc.ChunkNum, doc.Progress
}

func canonicalForkJSON(t *testing.T, text string) string {
	t.Helper()
	config, err := forksettings.DecodeConfig([]byte(text))
	if err != nil {
		t.Fatal(err)
	}
	return jsonText(t, config)
}

func assertForkCounts(t *testing.T, got *ApplyDatasetParserConfigResponse, total, updated, unchanged, reparse int64) {
	t.Helper()
	if got == nil || got.TotalDocuments != total || got.UpdatedDocuments != updated ||
		got.UnchangedDocuments != unchanged || got.ReparseRequiredDocuments != reparse {
		t.Fatalf("counts = %+v; want total %d updated %d unchanged %d reparse_required %d", got, total, updated, unchanged, reparse)
	}
}

const forkApplyProfile = `{"layout_recognize":"DeepDOC","chunk_token_num":512,"w":2.0}`

// TestForkApplyTargetsTheDatasetMethodNotTheStaleTemplate pins R1 #1/#5:
// after a method change (created general, now book) unparsed documents take
// get_parser's choice from kb.parser_id: an image picture, an .eml email, a
// spreadsheet book. The stale upstream template declares image and email.
func TestForkApplyTargetsTheDatasetMethodNotTheStaleTemplate(t *testing.T) {
	db := forkApplyFixture(t, "book", forkApplyProfile,
		forkApplyDoc{"img", "photo.jpg", "visual", "general", 0, 0, `{}`},
		forkApplyDoc{"eml", "mail.eml", "doc", "general", 0, 0, `{}`},
		forkApplyDoc{"xls", "sheet.xlsx", "doc", "general", 0, 0, `{}`},
	)
	result, code, err := forkApply(t, nil)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("apply = %d, %v", code, err)
	}
	assertForkCounts(t, result, 3, 3, 0, 0)
	for id, want := range map[string]string{"img": "picture", "eml": "email", "xls": "book"} {
		if parserID, row, _, _ := forkDocState(t, db, id); parserID != want || row != canonicalForkJSON(t, forkApplyProfile) {
			t.Errorf("%s: parser_id %q row %s; want %q and the profile snapshot", id, parserID, row, want)
		}
	}
}

// TestForkApplyConfigOnlyChangeOnParsedDocument pins the same-parser cell: a
// parsed document's row becomes the snapshot; its parser_id, chunks,
// progress, the dataset counters and the task rows stay.
func TestForkApplyConfigOnlyChangeOnParsedDocument(t *testing.T) {
	db := forkApplyFixture(t, "general", forkApplyProfile,
		forkApplyDoc{"doc-1", "paper.pdf", "pdf", "general", 10, 1, `{"layout_recognize":"Docling","doc_only":1}`})
	insertTestIngestionTaskWithStatus(t, "task-1", "user-1", "doc-1", "kb-1", common.COMPLETED)
	result, code, err := forkApply(t, nil)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("apply = %d, %v", code, err)
	}
	assertForkCounts(t, result, 1, 1, 0, 0)
	parserID, row, chunks, progress := forkDocState(t, db, "doc-1")
	if parserID != "general" || row != canonicalForkJSON(t, forkApplyProfile) || chunks != 10 || progress != 1 {
		t.Fatalf("doc = %s %s %d %v; want the snapshot with parse state kept", parserID, row, chunks, progress)
	}
	var kb entity.Knowledgebase
	if err := db.Where("id = ?", "kb-1").Take(&kb).Error; err != nil || kb.ChunkNum != 10 || kb.TokenNum != 30 {
		t.Fatalf("dataset counters = %d/%d, %v", kb.ChunkNum, kb.TokenNum, err)
	}
	var task entity.IngestionTask
	if err := db.Where("id = ?", "task-1").Take(&task).Error; err != nil || task.Status != common.COMPLETED {
		t.Fatalf("task = %+v, %v", task, err)
	}
}

// TestForkApplyLeavesAnEqualRowAlone pins the no-op cell: a row equal to the
// snapshot and an unchanged parser count as unchanged; no row is written and
// no enrichment marker appears.
func TestForkApplyLeavesAnEqualRowAlone(t *testing.T) {
	db := forkApplyFixture(t, "general", forkApplyProfile,
		forkApplyDoc{"doc-1", "paper.pdf", "pdf", "general", 10, 1, forkApplyProfile})
	if err := db.Exec(`CREATE TRIGGER reject_rewrite BEFORE UPDATE ON fork_document_config
        BEGIN SELECT RAISE(ABORT, 'row rewritten'); END`).Error; err != nil {
		t.Fatal(err)
	}
	result, code, err := forkApply(t, nil)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("apply = %d, %v", code, err)
	}
	assertForkCounts(t, result, 1, 0, 1, 0)
	assertNoEnrichmentMarker(t, db)
}

func assertNoEnrichmentMarker(t *testing.T, db *gorm.DB) {
	t.Helper()
	var markers int64
	if err := db.Model(&entity.Task{}).Count(&markers).Error; err != nil || markers != 0 {
		t.Fatalf("task rows = %d, %v; want no enrichment marker", markers, err)
	}
}

// TestForkApplyMethodChangeByParseState pins the reset-equivalent method
// change against the fork's propagation predicate (chunk_num 0 and progress
// <= 0): never parsed and failed documents are written; one with chunks, and
// one with progress but no chunks, keep parser_id and row and are counted.
func TestForkApplyMethodChangeByParseState(t *testing.T) {
	const row = `{"layout_recognize":"Docling"}`
	db := forkApplyFixture(t, "book", forkApplyProfile,
		forkApplyDoc{"unparsed", "a.pdf", "pdf", "general", 0, 0, row},
		forkApplyDoc{"failed", "b.pdf", "pdf", "general", 0, -1, row},
		forkApplyDoc{"chunks", "c.pdf", "pdf", "general", 5, 1, row},
		forkApplyDoc{"progress", "d.pdf", "pdf", "general", 0, 0.5, row},
	)
	result, code, err := forkApply(t, nil)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("apply = %d, %v", code, err)
	}
	assertForkCounts(t, result, 4, 2, 0, 2)
	for id, want := range map[string][2]string{
		"unparsed": {"book", canonicalForkJSON(t, forkApplyProfile)},
		"failed":   {"book", canonicalForkJSON(t, forkApplyProfile)},
		"chunks":   {"general", canonicalForkJSON(t, row)},
		"progress": {"general", canonicalForkJSON(t, row)},
	} {
		if parserID, got, _, _ := forkDocState(t, db, id); parserID != want[0] || got != want[1] {
			t.Errorf("%s: parser_id %q row %s; want %q %s", id, parserID, got, want[0], want[1])
		}
	}
}

// TestForkApplyConfigResetByParseState pins reset checks (b) and (c) with the
// parser unchanged: an OCR override change, its removal and a template group
// change skip and count parsed documents and are written on unparsed ones.
func TestForkApplyConfigResetByParseState(t *testing.T) {
	const profile = `{"layout_recognize":"DeepDOC","ocr_override":{"mode":"explicit","languages":["en"]},"compilation_template_group_id":["g2"]}`
	rows := map[string]string{
		"ocr":     `{"ocr_override":{"mode":"inherit"},"compilation_template_group_id":["g2"]}`,
		"groups":  `{"ocr_override":{"mode":"explicit","languages":["en"]},"compilation_template_group_id":["g1"]}`,
		"removed": `{"ocr_override":{"mode":"explicit","languages":["en"]},"compilation_template_group_id":["g2"]}`,
	}
	for _, parsed := range []bool{true, false} {
		t.Run(fmt.Sprintf("parsed=%t", parsed), func(t *testing.T) {
			chunks, progress := int64(0), 0.0
			if parsed {
				chunks, progress = 3, 1
			}
			profileText := profile
			db := forkApplyFixture(t, "general", profileText,
				forkApplyDoc{"ocr", "a.pdf", "pdf", "general", chunks, progress, rows["ocr"]},
				forkApplyDoc{"groups", "b.pdf", "pdf", "general", chunks, progress, rows["groups"]},
			)
			result, code, err := forkApply(t, nil)
			if err != nil || code != common.CodeSuccess {
				t.Fatalf("apply = %d, %v", code, err)
			}
			if parsed {
				assertForkCounts(t, result, 2, 0, 0, 2)
			} else {
				assertForkCounts(t, result, 2, 2, 0, 0)
			}
			for _, id := range []string{"ocr", "groups"} {
				want := canonicalForkJSON(t, profileText)
				if parsed {
					want = canonicalForkJSON(t, rows[id])
				}
				if _, got, _, _ := forkDocState(t, db, id); got != want {
					t.Errorf("%s: row %s, want %s", id, got, want)
				}
			}
		})
		t.Run(fmt.Sprintf("removed parsed=%t", parsed), func(t *testing.T) {
			chunks, progress := int64(0), 0.0
			if parsed {
				chunks, progress = 3, 1
			}
			const profileText = `{"layout_recognize":"DeepDOC","compilation_template_group_id":["g2"]}`
			db := forkApplyFixture(t, "general", profileText,
				forkApplyDoc{"removed", "c.pdf", "pdf", "general", chunks, progress, rows["removed"]})
			result, _, err := forkApply(t, nil)
			if err != nil {
				t.Fatal(err)
			}
			want := canonicalForkJSON(t, profileText)
			if parsed {
				assertForkCounts(t, result, 1, 0, 0, 1)
				want = canonicalForkJSON(t, rows["removed"])
			} else {
				assertForkCounts(t, result, 1, 1, 0, 0)
			}
			if _, got, _, _ := forkDocState(t, db, "removed"); got != want {
				t.Errorf("row %s, want %s", got, want)
			}
		})
	}
}

// TestForkApplyPlansFromTheLockedRow pins R1 #3: a document PATCH that
// commits enable_vision_rag=false after the preflight read and before the
// row lock survives (kept keys come from the locked row).
func TestForkApplyPlansFromTheLockedRow(t *testing.T) {
	db := forkApplyFixture(t, "general", `{"layout_recognize":"DeepDOC","enable_vision_rag":true}`,
		forkApplyDoc{"doc-1", "a.pdf", "pdf", "general", 0, 0, `{"layout_recognize":"Docling","enable_vision_rag":true}`})
	svc := testDocumentService(t)
	svc.afterForkApplyPreflight = func(tx *gorm.DB) {
		if err := tx.Exec("UPDATE fork_document_config SET parser_config = ? WHERE doc_id = ?",
			`{"layout_recognize":"Docling","enable_vision_rag":false}`, "doc-1").Error; err != nil {
			t.Fatal(err)
		}
	}
	if _, code, err := forkApply(t, svc); err != nil || code != common.CodeSuccess {
		t.Fatalf("apply = %d, %v", code, err)
	}
	if _, row, _, _ := forkDocState(t, db, "doc-1"); row != `{"enable_vision_rag":false,"layout_recognize":"DeepDOC"}` {
		t.Fatalf("row = %s; want the PATCH's false kept", row)
	}
}

// TestForkApplyKeepsTheRowsEnrichmentKeys pins R2-1: a profile and a row that
// differ in the enrichment-override keys leave the row's keys as they are and
// write no enrichment marker.
func TestForkApplyKeepsTheRowsEnrichmentKeys(t *testing.T) {
	db := forkApplyFixture(t, "general",
		`{"layout_recognize":"DeepDOC","artifact_enrichment_enabled":true,"artifact_enrichment_vlm_model":"vlm-a","artifact_heading_prefix_enabled":true}`,
		forkApplyDoc{"doc-1", "a.pdf", "pdf", "general", 4, 1, `{"layout_recognize":"Docling","artifact_enrichment_enabled":false}`})
	if _, code, err := forkApply(t, nil); err != nil || code != common.CodeSuccess {
		t.Fatalf("apply = %d, %v", code, err)
	}
	if _, row, _, _ := forkDocState(t, db, "doc-1"); row != `{"artifact_enrichment_enabled":false,"layout_recognize":"DeepDOC"}` {
		t.Fatalf("row = %s", row)
	}
	assertNoEnrichmentMarker(t, db)
}

// TestForkApplyRefusesBeforeAnyWrite pins L31 and rc3's task check on the
// fork branch: a document without a fork row refuses the request by name
// (CodeDataError, ErrNoDocumentConfig) and an active task with CodeConflict;
// nothing is written either way.
func TestForkApplyRefusesBeforeAnyWrite(t *testing.T) {
	for _, tc := range []struct {
		name     string
		noRow    bool
		task     string
		wantCode common.ErrorCode
	}{
		{"no fork row", true, "", common.CodeDataError},
		{"running task", false, common.RUNNING, common.CodeConflict},
	} {
		t.Run(tc.name, func(t *testing.T) {
			last := forkApplyDoc{"doc-b", "b.pdf", "pdf", "general", 0, 0, `{}`}
			if tc.noRow {
				last.row = ""
			}
			db := forkApplyFixture(t, "book", forkApplyProfile,
				forkApplyDoc{"doc-a", "a.pdf", "pdf", "general", 0, 0, `{}`}, last)
			if tc.task != "" {
				insertTestIngestionTaskWithStatus(t, "task-1", "user-1", "doc-b", "kb-1", tc.task)
			}
			result, code, err := forkApply(t, nil)
			if err == nil || code != tc.wantCode || result != nil {
				t.Fatalf("apply = %+v, %d, %v; want code %d", result, code, err, tc.wantCode)
			}
			if tc.noRow && !errors.Is(err, dao.ErrNoDocumentConfig) {
				t.Fatalf("err = %v; want ErrNoDocumentConfig", err)
			}
			if parserID, row, _, _ := forkDocState(t, db, "doc-a"); parserID != "general" || row != "{}" {
				t.Fatalf("doc-a written: %s %s", parserID, row)
			}
			if _, ok := forkRowText(t, "doc-b"); ok == tc.noRow {
				t.Fatal("a fork row was created or removed")
			}
		})
	}
}

// TestForkApplyCountsAMixedDataset pins total = updated + unchanged +
// reparse_required on one dataset holding every outcome.
func TestForkApplyCountsAMixedDataset(t *testing.T) {
	forkApplyFixture(t, "general", forkApplyProfile,
		forkApplyDoc{"updated", "a.pdf", "pdf", "general", 0, 0, `{}`},
		forkApplyDoc{"unchanged", "b.pdf", "pdf", "general", 2, 1, forkApplyProfile},
		forkApplyDoc{"reparse", "c.png", "visual", "general", 2, 1, `{}`},
	)
	result, code, err := forkApply(t, nil)
	if err != nil || code != common.CodeSuccess {
		t.Fatalf("apply = %d, %v", code, err)
	}
	assertForkCounts(t, result, 3, 1, 1, 1)
}

// TestForkApplyRollsBackAcrossPages pins the one transaction on the fork
// branch: a row write failing on the 201st document leaves the first 200
// documents' parser_id and rows as they were.
func TestForkApplyRollsBackAcrossPages(t *testing.T) {
	docs := make([]forkApplyDoc, 201)
	for i := range docs {
		docs[i] = forkApplyDoc{fmt.Sprintf("doc-%03d", i), "a.pdf", "pdf", "general", 0, 0, `{}`}
	}
	db := forkApplyFixture(t, "book", forkApplyProfile, docs...)
	if err := db.Exec(`CREATE TRIGGER reject_fork_row BEFORE UPDATE OF parser_config ON fork_document_config
        WHEN OLD.doc_id = 'doc-200' BEGIN SELECT RAISE(ABORT, 'write failure'); END`).Error; err != nil {
		t.Fatal(err)
	}
	if result, _, err := forkApply(t, nil); err == nil || !strings.Contains(err.Error(), "write failure") || result != nil {
		t.Fatalf("apply = %+v, %v; want the write failure", result, err)
	}
	var changed int64
	if err := db.Model(&entity.Document{}).Where("parser_id <> ?", "general").Count(&changed).Error; err != nil || changed != 0 {
		t.Fatalf("parser_id writes survived: %d, %v", changed, err)
	}
	if err := db.Table("fork_document_config").Where("parser_config <> ?", "{}").Count(&changed).Error; err != nil || changed != 0 {
		t.Fatalf("row writes survived: %d, %v", changed, err)
	}
}

// TestForkApplyFollowsTheL18LockOrder pins the lock order on a config-only
// fixture: every document row, the knowledgebase row, the profile row, then
// the fork rows. (The parser_id write re-touches a document row held since
// the start; the statement recorder cannot express a re-touch, so the
// method-change path is pinned by behaviour, not here.)
func TestForkApplyFollowsTheL18LockOrder(t *testing.T) {
	db := forkApplyFixture(t, "general", forkApplyProfile,
		forkApplyDoc{"doc-1", "a.pdf", "pdf", "general", 0, 0, `{}`},
		forkApplyDoc{"doc-2", "b.pdf", "pdf", "general", 3, 1, `{}`})
	locks := locktest.Record(t, db)
	if _, code, err := forkApply(t, nil); err != nil || code != common.CodeSuccess {
		t.Fatalf("apply = %d, %v", code, err)
	}
	locks.AssertSequence(t, "document", "knowledgebase", "fork_dataset_profile", "fork_document_config")
}

// TestForkApplyParserConfigLocksAllDocumentsBeforeTasks pins P2 of the
// lock-order design (B.2 item 2): on 201 documents (two pages), each with a
// terminal ingestion task, every document row is locked before any task row,
// and the tasks are locked by id, in id order (task ids here run against the
// document order), so the transaction cannot wait in a cycle with admin user
// delete (documents, then tasks).
func TestForkApplyParserConfigLocksAllDocumentsBeforeTasks(t *testing.T) {
	docs := make([]forkApplyDoc, 201)
	for i := range docs {
		docs[i] = forkApplyDoc{fmt.Sprintf("doc-%03d", i), "a.pdf", "pdf", "general", 0, 0, `{}`}
	}
	db := forkApplyFixture(t, "general", forkApplyProfile, docs...)
	var wantTaskIDs []string
	for i := range docs {
		id := fmt.Sprintf("task-%03d", len(docs)-1-i)
		insertTestIngestionTaskWithStatus(t, id, "user-1", docs[i].id, "kb-1", common.COMPLETED)
		wantTaskIDs = append(wantTaskIDs, id)
	}
	sort.Strings(wantTaskIDs)
	var lockSQL []string
	var lockVars []string
	if err := db.Callback().Query().After("gorm:query").Register("test:task-locks", func(tx *gorm.DB) {
		if _, locking := tx.Statement.Clauses["FOR"]; locking && tx.Statement.Table == "ingestion_task" {
			lockSQL = append(lockSQL, tx.Statement.SQL.String())
			for _, v := range tx.Statement.Vars {
				if id, ok := v.(string); ok {
					lockVars = append(lockVars, id)
				}
			}
		}
	}); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = db.Callback().Query().Remove("test:task-locks") })
	locks := locktest.Record(t, db)
	if _, code, err := forkApply(t, nil); err != nil || code != common.CodeSuccess {
		t.Fatalf("apply = %d, %v", code, err)
	}
	locks.AssertSequence(t, "document", "ingestion_task", "knowledgebase", "fork_dataset_profile", "fork_document_config")
	for _, sql := range lockSQL {
		if strings.Contains(sql, "document_id") || !strings.Contains(sql, "id IN") || !strings.Contains(sql, "ORDER BY id") {
			t.Fatalf("task lock SQL %q; want the rows locked by id, in id order", sql)
		}
	}
	if !slices.Equal(lockVars, wantTaskIDs) {
		t.Fatalf("task lock ids %v; want every task id, sorted", lockVars)
	}
}

// TestForkApplyChecksPermissionFirst pins the routing's grant check: another
// tenant's user gets the hidden not-found before any lock or write.
func TestForkApplyChecksPermissionFirst(t *testing.T) {
	db := forkApplyFixture(t, "book", forkApplyProfile,
		forkApplyDoc{"doc-1", "a.pdf", "pdf", "general", 0, 0, `{}`})
	locks := locktest.Record(t, db)
	result, code, err := testDocumentService(t).ApplyDatasetParserConfig(
		documentTestActorContext(t.Context(), "outsider", "tenant-other"), "kb-1", nil)
	if code != common.CodeNotFound || err == nil || err.Error() != "Resource not found" || result != nil {
		t.Fatalf("outsider apply = %+v, %d, %v; want CodeNotFound, Resource not found", result, code, err)
	}
	locks.AssertSequence(t)
	if parserID, row, _, _ := forkDocState(t, db, "doc-1"); parserID != "general" || row != "{}" {
		t.Fatalf("doc written: %s %s", parserID, row)
	}
}

// TestForkApplyRechecksTheGrantBeforeWriting pins diff review r1 #1: a team
// member whose membership is removed after the routing's unlocked check (its
// user_tenant row deleted inside the transaction) gets the hidden not-found
// and nothing is written. The control shows the member's grant passes
// without the revocation.
func TestForkApplyRechecksTheGrantBeforeWriting(t *testing.T) {
	for _, revoke := range []bool{false, true} {
		t.Run(fmt.Sprintf("revoke=%v", revoke), func(t *testing.T) {
			db := forkApplyFixture(t, "book", forkApplyProfile,
				forkApplyDoc{"doc-1", "a.pdf", "pdf", "general", 0, 0, `{}`})
			status := string(entity.StatusValid)
			if err := db.Create(&entity.User{ID: "member-1", Nickname: "member", Email: "member-1@test.com"}).Error; err != nil {
				t.Fatal(err)
			}
			if err := db.Create(&entity.UserTenant{ID: "member-1_tenant-1", UserID: "member-1", TenantID: "tenant-1",
				Role: "normal", InvitedBy: "user-1", Status: &status}).Error; err != nil {
				t.Fatal(err)
			}
			svc := testDocumentService(t)
			if revoke {
				svc.afterForkApplyPreflight = func(tx *gorm.DB) {
					if err := tx.Exec("DELETE FROM user_tenant WHERE user_id = ?", "member-1").Error; err != nil {
						t.Fatal(err)
					}
				}
			}
			result, code, err := svc.ApplyDatasetParserConfig(
				documentTestActorContext(t.Context(), "member-1", "tenant-1"), "kb-1", nil)
			parserID, row, _, _ := forkDocState(t, db, "doc-1")
			if !revoke {
				if err != nil || code != common.CodeSuccess || parserID != "book" {
					t.Fatalf("member apply = %+v, %d, %v; parser %s", result, code, err, parserID)
				}
				return
			}
			if code != common.CodeNotFound || err == nil || err.Error() != "Resource not found" || result != nil {
				t.Fatalf("revoked apply = %+v, %d, %v; want CodeNotFound, Resource not found", result, code, err)
			}
			if parserID != "general" || row != "{}" {
				t.Fatalf("doc written: %s %s", parserID, row)
			}
		})
	}
}
