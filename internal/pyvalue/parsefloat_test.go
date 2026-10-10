package pyvalue

import "testing"

// float() of a str as production's CPython 3.13.11 answers it (ragflow_test,
// 2026-10-10): repr() of the result, "" where float() raises ValueError.
func TestParseFloatIsPythonFloat(t *testing.T) {
	for s, want := range map[string]string{
		" 2.5 ": "2.5", "1_000": "1000.0", "1__0": "", "_1": "", "1_": "", "1_.5": "", "1._5": "", "1e5_0": "1e+50",
		"1_e5": "", "inf": "inf", "-Infinity": "-inf", "+nan": "nan", "-nan": "nan", "NaN": "nan", "infinit": "",
		"1e400": "inf", "-1e400": "-inf", "1e-400": "0.0", "0x10": "", "1.": "1.0", ".5": "0.5", ".": "", "e5": "",
		"1e": "", "1e+": "", "+1.5e-3": "0.0015", "٣.٥": "3.5", " 7 ": "7.0", "\u001c5": "",
		"\u00855\u0085": "5.0", "": "", "  ": "", "1 2": "", "١_٠": "10.0", "+-1": "",
		"12345678901234567890": "1.2345678901234567e+19", "1E5": "100000.0", " -3 ": "-3.0", "7\x7f": "",
		"1.5e3x": "", "٣e٢": "300.0",
	} {
		f, ok := ParseFloat(s)
		got := ""
		if ok {
			got = FloatRepr(f)
		}
		if got != want {
			t.Errorf("ParseFloat(%+q) = %q (ok %v), want %q", s, got, ok, want)
		}
	}
}
