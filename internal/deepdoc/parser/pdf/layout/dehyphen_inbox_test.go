package layout

import (
	"testing"

	pdf "ragflow/internal/deepdoc/parser/pdf/type"
)

// TestDehyphenateInBoxWithoutRestoredSpaces pins the in-box cleaning of a box
// with no merge-restored space: the garbage pass runs first, the line-break
// hyphen pass runs on its result. The expected values are the outputs before
// RestoredSpaces existed.
func TestDehyphenateInBoxWithoutRestoredSpaces(t *testing.T) {
	for _, tc := range []struct{ in, want string }{
		{"re- covery", "recovery"},
		{"re- \ufffdcovery", "recovery"},
		{"re- \u00adcovery", "recovery"},
		{"a\u00ad- b", "ab"},
		{"a\u00ad b- c", "abc"},
		{"a-\u00ad b", "a-b"},
		{"a- b- c", "ab- c"},
		{"re-\tcovery", "recovery"},
		{"pre\ufffd cip", "precip"},
		{"pre- and post-", "preand post-"},
		{"lithium-ion", "lithium-ion"},
		// No U+FFFD, U+00AD or '-': the early return keeps a U+2010 break.
		{"x\u2010 y", "x\u2010 y"},
		{"x\u2010 y- z", "xy- z"},
	} {
		out := Dehyphenate([]pdf.TextBox{mkHyphenBox(tc.in, 100, 1, 1)})
		if len(out) != 1 || out[0].Text != tc.want {
			t.Errorf("Dehyphenate(%+q) = %+q, want %+q", tc.in, out[0].Text, tc.want)
		}
	}
}
