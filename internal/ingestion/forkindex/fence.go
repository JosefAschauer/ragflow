package forkindex

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
)

// ErrTextWritesFenced reports that a text collection's lexical migration is not
// complete, so ordinary text writes are refused.
var ErrTextWritesFenced = errors.New("forkindex: text lexical migration is active; ordinary writes are fenced")

// TextWriteFence is the fork's is_text_lexical_maintenance_fenced
// (text_lexical_migration.py:168-185) for an ordinary text collection: writable
// when no state row exists or its phase is "complete"; fenced for any other
// phase and for duplicate or corrupt state; a read error is returned as itself.
// The caller decides which collections are ordinary text collections.
func TextWriteFence(store func() StateStore) func(ctx context.Context, collection string) error {
	return func(ctx context.Context, collection string) error {
		name := StatePrefix + collection
		if len(name) > 128 { // system_settings.name is varchar(128); never truncate onto another fence
			return fmt.Errorf("%w: state name for %s exceeds 128 characters", ErrTextWritesFenced, collection)
		}
		rows, err := store().Get(ctx, name)
		if err != nil {
			return err
		}
		if len(rows) == 0 {
			return nil
		}
		if len(rows) != 1 {
			return fmt.Errorf("%w: duplicate durable state for %s", ErrTextWritesFenced, collection)
		}
		var state map[string]any
		if json.Unmarshal([]byte(rows[0].Value), &state) != nil || state == nil {
			return fmt.Errorf("%w: invalid durable state for %s", ErrTextWritesFenced, collection)
		}
		if state["phase"] != "complete" {
			return fmt.Errorf("%w: %s", ErrTextWritesFenced, collection)
		}
		return nil
	}
}
