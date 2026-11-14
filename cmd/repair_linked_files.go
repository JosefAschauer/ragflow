package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"

	"ragflow/internal/server/bootstrap"
	"ragflow/internal/service/document"
	"ragflow/internal/storage"
)

// runRepairLinkedFiles runs --repair-linked-files after the database is open:
// object storage, then the repair. Each entry's line goes to stdout as soon as
// it is decided or written, the totals line last. It returns the exit code: 1
// when the run failed or was refused, 2 when an applied write failed.
func runRepairLinkedFiles(ctx context.Context, args *bootstrap.ServerArgs, stdout, stderr io.Writer) int {
	if err := storage.Init(ctx); err != nil {
		fmt.Fprintf(stderr, "repair-linked-files: object storage: %v\n", err)
		return 1
	}
	defer storage.CloseStorage()
	report := newRepairReportWriter(stdout)
	result, err := document.NewDocumentService().RepairLinkedFiles(ctx, document.LinkedFileRepairOptions{
		Apply: args.RepairApply, Datasets: args.RepairDatasets, OnEntry: report.entry})
	if err != nil {
		fmt.Fprintf(stderr, "repair-linked-files: %v\n", err)
		return 1
	}
	if err := report.totals(result, args.RepairApply); err != nil {
		fmt.Fprintf(stderr, "repair-linked-files: write report: %v\n", err)
		return 1
	}
	if result.Totals["error"] > 0 {
		return 2
	}
	return 0
}

// repairReportWriter writes one JSON line per entry, then one totals line
// (map keys in sorted order, as encoding/json writes them).
type repairReportWriter struct {
	enc *json.Encoder
	err error
}

func newRepairReportWriter(w io.Writer) *repairReportWriter {
	return &repairReportWriter{enc: json.NewEncoder(w)}
}

func (r *repairReportWriter) entry(e document.LinkedFileRepairEntry) {
	if r.err == nil {
		r.err = r.enc.Encode(e)
	}
}

func (r *repairReportWriter) totals(report *document.LinkedFileRepairReport, apply bool) error {
	if r.err != nil {
		return r.err
	}
	return r.enc.Encode(struct {
		Totals map[string]int `json:"totals"`
		Apply  bool           `json:"apply"`
	}{report.Totals, apply})
}
