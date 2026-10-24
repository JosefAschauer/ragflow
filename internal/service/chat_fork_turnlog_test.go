package service

import (
	"testing"

	"go.uber.org/zap"
	"go.uber.org/zap/zapcore"
	"go.uber.org/zap/zaptest/observer"

	"ragflow/internal/common"
	"ragflow/internal/forkanswer"
	"ragflow/internal/forkquery/worker"
)

// observeTurnLog captures the "fork answer turn" entries for the test.
func observeTurnLog(t *testing.T) *observer.ObservedLogs {
	t.Helper()
	core, logs := observer.New(zapcore.DebugLevel)
	previous := common.Logger
	common.Logger = zap.New(core)
	t.Cleanup(func() { common.Logger = previous })
	return logs
}

// P34-P36 (s3c_design.md §2.6): the turn log carries the worker's retire flag
// on a refused turn, with or without a terminal, and is a Warn for every turn
// that does not end final.
func TestForkTurnLogRetireAndLevel(t *testing.T) {
	for name, c := range map[string]struct {
		terminal *forkanswer.Terminal
		err      error
		ledger   []string
		outcome  string
		retire   bool
		level    zapcore.Level
	}{
		"P34 refusal with a retiring terminal": {&forkanswer.Terminal{Type: "refused", Retire: true}, nil, []string{"filter"}, forkanswer.FailGateway, true, zapcore.WarnLevel},
		"P35 refusal without a terminal":       {nil, worker.ErrCrashed, []string{"filter"}, forkanswer.FailGateway, false, zapcore.WarnLevel},
		"P36 final turn":                       {finalTerminal(persistOf(persistMessage, persistReference)), nil, nil, "final", false, zapcore.InfoLevel},
	} {
		t.Run(name, func(t *testing.T) {
			logs := observeTurnLog(t)
			f := newForkFixture(t, forkDialog(), forkRows, true)
			f.ans.script = []forkStep{{event: event1}}
			f.ans.terminal, f.ans.err = c.terminal, c.err
			f.reg.refused = c.ledger
			// A non-stream turn returns its answer as an error value too
			// (RouteSuccess); the outcome field tells them apart.
			_, _ = f.runGuarded(t, forkBodyMsg1, false)
			entries := logs.FilterMessage("fork answer turn").All()
			if len(entries) != 1 {
				t.Fatalf("%d turn log entries", len(entries))
			}
			fields := entries[0].ContextMap()
			if entries[0].Level != c.level || fields["outcome"] != c.outcome || fields["retire"] != c.retire {
				t.Fatalf("level %v fields %v, want %v outcome %s retire %v", entries[0].Level, fields, c.level, c.outcome, c.retire)
			}
		})
	}
}
