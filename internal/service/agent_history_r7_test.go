package service

import (
	"encoding/json"
	"testing"
)

// add_user_input's text for float queries (production's CPython 3.13.11,
// ragflow_test, 2026-10-10): an integral float64 prints as an int only up to
// 2^53, where every integer literal decodes exactly; -0.0 and larger values
// print as Python's float repr. Keys print sorted and 3.0 as 3 (the recorded
// encoding/json limitations, rebase prompt L34).
func TestAgentHistoryRenderingKeepsLargeAndNegativeZeroFloats(t *testing.T) {
	for query, want := range map[string]string{
		`{"n": 6.02e23}`:            `{"n": 6.02e+23}`,
		`{"n": 6.02e23, "m": 1e16}`: `{"m": 1e+16, "n": 6.02e+23}`,
		`[1e300]`:                   `[1e+300]`,
		`[3.0, -0.0]`:               `[3, -0.0]`,
		`-0.0`:                      `-0.0`,
		`1e16`:                      `1e+16`,
		`9007199254740992`:          `9007199254740992`,
		`9007199254740991`:          `9007199254740991`,
		`-9007199254740992`:         `-9007199254740992`,
	} {
		var decoded any
		if err := json.Unmarshal([]byte(query), &decoded); err != nil {
			t.Fatal(err)
		}
		if got := renderUserHistoryValue(decoded); got != want {
			t.Errorf("rendered user history of %s = %q, want %q", query, got, want)
		}
	}
}
