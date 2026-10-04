package forkindex

import (
	"context"
	"errors"
	"strings"
	"testing"
)

type fenceStore struct {
	rows []StateRow
	err  error
}

func (s fenceStore) Get(context.Context, string) ([]StateRow, error) { return s.rows, s.err }
func (fenceStore) Insert(context.Context, StateRow) error            { return nil }
func (fenceStore) Update(context.Context, StateRow) error            { return nil }
func (fenceStore) Delete(context.Context, string) error              { return nil }

// TestTextWriteFenceFollowsTheFork pins is_text_lexical_maintenance_fenced.
func TestTextWriteFenceFollowsTheFork(t *testing.T) {
	readErr := errors.New("db down")
	row := func(value string) StateRow { return StateRow{Name: StatePrefix + "c", Value: value} }
	for name, c := range map[string]struct {
		store  fenceStore
		fenced bool
		err    error
	}{
		"no state":         {store: fenceStore{}},
		"complete":         {store: fenceStore{rows: []StateRow{row(`{"phase":"complete","collection":"c"}`)}}},
		"in progress":      {store: fenceStore{rows: []StateRow{row(`{"phase":"backfill"}`)}}, fenced: true},
		"no phase":         {store: fenceStore{rows: []StateRow{row(`{}`)}}, fenced: true},
		"corrupt":          {store: fenceStore{rows: []StateRow{row(`not json`)}}, fenced: true},
		"not an object":    {store: fenceStore{rows: []StateRow{row(`["complete"]`)}}, fenced: true},
		"duplicate":        {store: fenceStore{rows: []StateRow{row(`{"phase":"complete"}`), row(`{"phase":"complete"}`)}}, fenced: true},
		"read error stays": {store: fenceStore{err: readErr}, err: readErr},
	} {
		t.Run(name, func(t *testing.T) {
			err := TextWriteFence(func() StateStore { return c.store })(context.Background(), "c")
			switch {
			case c.err != nil:
				if !errors.Is(err, c.err) || errors.Is(err, ErrTextWritesFenced) {
					t.Fatalf("err = %v, want the read error itself", err)
				}
			case c.fenced != errors.Is(err, ErrTextWritesFenced):
				t.Fatalf("err = %v, fenced want %v", err, c.fenced)
			case !c.fenced && err != nil:
				t.Fatalf("err = %v, want writable", err)
			}
		})
	}
	long := strings.Repeat("x", 128)
	if err := TextWriteFence(func() StateStore { return fenceStore{} })(context.Background(), long); !errors.Is(err, ErrTextWritesFenced) {
		t.Fatalf("over-long state name: err = %v, want fenced", err)
	}
}
