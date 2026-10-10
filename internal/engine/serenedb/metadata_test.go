package serenedb

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"regexp"
	"testing"

	"github.com/DATA-DOG/go-sqlmock"
)

// A metadata update encoding/json refuses is an error, and the stored record is
// not rewritten (review_round7 N1: metaFieldsJSON answered "{}" and the UPDATE
// replaced the document's whole metadata with it).
func TestUpdateMetadataRefusesAnUnencodableRecord(t *testing.T) {
	for _, stored := range []bool{true, false} {
		db, mock, err := sqlmock.New()
		if err != nil {
			t.Fatal(err)
		}
		mock.ExpectQuery(regexp.QuoteMeta("SELECT 1 FROM information_schema.tables")).WillReturnRows(sqlmock.NewRows([]string{"?column?"}).AddRow(1))
		rows := sqlmock.NewRows([]string{"meta_fields"})
		if stored {
			rows.AddRow(`{"old":"v"}`)
		}
		mock.ExpectQuery(regexp.QuoteMeta("SELECT meta_fields FROM")).WillReturnRows(rows)
		write := mock.ExpectExec("(UPDATE|INSERT INTO) ").WillReturnResult(sqlmock.NewResult(0, 1))
		e := &serenedbEngine{db: db}
		err = e.UpdateMetadata(context.Background(), "docA", "kb1", map[string]interface{}{"n": math.Inf(1)}, "t1")
		var unsupported *json.UnsupportedValueError
		if !errors.As(err, &unsupported) {
			t.Fatalf("stored=%v: UpdateMetadata = %v, want the encoding error", stored, err)
		}
		if mock.ExpectationsWereMet() == nil {
			t.Fatalf("stored=%v: the metadata row was written: %v", stored, write)
		}
		_ = db.Close()
	}
}

func TestInsertMetadataRefusesAnUnencodableRecord(t *testing.T) {
	db, mock, err := sqlmock.New()
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	mock.ExpectQuery(regexp.QuoteMeta("SELECT 1 FROM information_schema.tables")).WillReturnRows(sqlmock.NewRows([]string{"?column?"}).AddRow(1))
	e := &serenedbEngine{db: db}
	_, err = e.InsertMetadata(context.Background(), []map[string]interface{}{
		{"id": "docA", "kb_id": "kb1", "meta_fields": map[string]interface{}{"ok": "v"}},
		{"id": "docB", "kb_id": "kb1", "meta_fields": map[string]interface{}{"n": math.NaN()}},
	}, "t1")
	var unsupported *json.UnsupportedValueError
	if !errors.As(err, &unsupported) {
		t.Fatalf("InsertMetadata = %v, want the encoding error", err)
	}
	if err := mock.ExpectationsWereMet(); err != nil {
		t.Fatalf("unexpected statements: %v", err)
	}
}
