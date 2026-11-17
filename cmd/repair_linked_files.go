package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"os"

	"ragflow/internal/server/bootstrap"
	"ragflow/internal/service/document"
	"ragflow/internal/storage"
)

// runRepairLinkedFiles runs --repair-linked-files after the database is open:
// object storage, then the repair into the --report file. It returns the exit
// code: 1 when the run failed or was refused, 2 when an applied write failed.
func runRepairLinkedFiles(ctx context.Context, args *bootstrap.ServerArgs, stderr io.Writer) int {
	if err := storage.Init(ctx); err != nil {
		fmt.Fprintf(stderr, "repair-linked-files: object storage: %v\n", err)
		return 1
	}
	defer storage.CloseStorage()
	return repairLinkedFilesToReport(ctx, args, stderr, document.NewDocumentService().RepairLinkedFiles)
}

// repairLinkedFilesToReport creates the report file (it must not exist), then
// runs repair. Each entry's line goes to the file as soon as it is decided or
// written, the totals line last. The logs share stdout, so the report never
// goes there.
func repairLinkedFilesToReport(ctx context.Context, args *bootstrap.ServerArgs, stderr io.Writer,
	repair func(context.Context, document.LinkedFileRepairOptions) (*document.LinkedFileRepairReport, error)) int {
	file, err := os.OpenFile(args.RepairReport, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o644)
	if err != nil {
		fmt.Fprintf(stderr, "repair-linked-files: report: %v\n", err)
		return 1
	}
	code := writeRepairReport(ctx, args, stderr, file, repair)
	if err := file.Sync(); err != nil {
		fmt.Fprintf(stderr, "repair-linked-files: report: %v\n", err)
		code = max(code, 1)
	}
	if err := file.Close(); err != nil {
		fmt.Fprintf(stderr, "repair-linked-files: report: %v\n", err)
		code = max(code, 1)
	}
	return code
}

func writeRepairReport(ctx context.Context, args *bootstrap.ServerArgs, stderr, w io.Writer,
	repair func(context.Context, document.LinkedFileRepairOptions) (*document.LinkedFileRepairReport, error)) int {
	report := newRepairReportWriter(w)
	result, err := repair(ctx, document.LinkedFileRepairOptions{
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
