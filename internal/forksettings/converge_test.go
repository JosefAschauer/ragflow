package forksettings

import (
	"errors"
	"testing"
)

// The converge rule's exits the settings golden cannot drive (prod's
// converge_vision_quantization `except Exception` branch): the golden pins the
// rule on scripted answers, these pin an unbuildable name (b15) and a step
// that panics.
func TestConvergeVisionQuantizationUnexpectedErrors(t *testing.T) {
	row := ConvergeRow{TenantID: "t", Generation: 0, Config: map[string]any{"enable_vision_rag": true, "vision_quantization": "int8"}}
	for _, c := range []struct {
		name       string
		collection func(pass int) (string, error)
		read       func(pass int) (string, bool, error)
		want       ConvergeOutcome
		wantReads  int
		wantWrites int
	}{
		{
			name:       "b15 the collection name cannot be built",
			collection: func(int) (string, error) { return "", errors.New("vision generation -1 outside 0..2147483647") },
			want:       ConvergeOutcome{ConvergeUnknown, "int8", "", "unexpected error: vision generation -1 outside 0..2147483647"},
		},
		{
			name: "b15 on a later pass: the earlier read is kept",
			collection: func(pass int) (string, error) {
				if pass > 1 {
					return "", errors.New("no name")
				}
				return "c", nil
			},
			read:      func(int) (string, bool, error) { return "none", true, nil },
			want:      ConvergeOutcome{ConvergeUnknown, "int8", "none", "unexpected error: no name"},
			wantReads: 1, wantWrites: 1,
		},
		{
			name:       "the reader panics on a later pass: UNKNOWN with the earlier read",
			collection: func(int) (string, error) { return "c", nil },
			read: func(pass int) (string, bool, error) {
				if pass > 1 {
					panic("boom")
				}
				return "mismatch", true, nil
			},
			want:      ConvergeOutcome{ConvergeUnknown, "int8", "mismatch", "unexpected error: boom"},
			wantReads: 2, wantWrites: 1,
		},
	} {
		t.Run(c.name, func(t *testing.T) {
			passes, reads, writes := 0, 0, 0
			got := ConvergeVisionQuantization(
				func() (ConvergeRow, bool, error) { passes++; return row, true, nil },
				func(ConvergeRow) (string, error) { return c.collection(passes) },
				func(string) (string, bool, error) { reads++; return c.read(passes) },
				func(string, string) error { writes++; return nil },
			)
			if got != c.want {
				t.Fatalf("outcome = %+v, want %+v", got, c.want)
			}
			if reads != c.wantReads || writes != c.wantWrites {
				t.Fatalf("reads %d, writes %d; want %d, %d", reads, writes, c.wantReads, c.wantWrites)
			}
		})
	}
}
