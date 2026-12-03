package visioncanonical

import (
	"encoding/json"
	"os"
	"testing"
	"unicode/utf8"
)

// modelEndpointCase is one case of vision_sidecar/testdata/model_endpoint_cases.json
// (harness/gen_model_endpoint.py): the sidecar's _model_endpoint on the lab's
// Python. GoRefuses marks a case where Go stays stricter (design D8; none today).
type modelEndpointCase struct {
	Base      string   `json:"base"`
	Schemes   []string `json:"schemes"`
	Host      string   `json:"host"`
	Port      int      `json:"port"`
	Refused   bool     `json:"refused"`
	GoRefuses string   `json:"go_refuses"`
}

// TestModelEndpointMatchesTheSidecar pins ModelEndpoint to
// canonical_index._model_endpoint over CPython 3.13.11's urlsplit, case by case
// (P-PARSERS T2 pins EP1, EP3): host and port where the sidecar answers, ok
// false where it refuses or raises. Go accepting what the sidecar refuses fails
// for every case, marked or not.
func TestModelEndpointMatchesTheSidecar(t *testing.T) {
	raw, err := os.ReadFile("../../vision_sidecar/testdata/model_endpoint_cases.json")
	if err != nil {
		t.Fatal(err)
	}
	var cases []modelEndpointCase
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) < 70 {
		t.Fatalf("%d cases", len(cases))
	}
	for _, c := range cases {
		host, port, ok := ModelEndpoint(c.Base, c.Schemes...)
		base := c.Base
		if len(base) > 80 {
			base = base[:40] + "..." + base[len(base)-20:]
		}
		switch {
		case c.Refused && ok:
			t.Errorf("ModelEndpoint(%q, %v) = %s:%d, the sidecar refuses it", base, c.Schemes, host, port)
		case c.GoRefuses != "":
			if c.Refused || ok {
				t.Errorf("ModelEndpoint(%q, %v): a go_refuses mark on a refused case, or Go accepts it", base, c.Schemes)
			}
		case !c.Refused && (!ok || host != c.Host || port != c.Port):
			t.Errorf("ModelEndpoint(%q, %v) = %q %d %v, the sidecar answers %q %d", base, c.Schemes, host, port, ok, c.Host, c.Port)
		}
	}
}

// TestModelEndpointNFKCOverEveryCodePoint pins urlsplit's NFKC netloc check
// over the whole table (pin EP7): ModelEndpoint refuses
// "http://u" + c + "x@h/" for exactly the code points the lab's Python raises
// on (vision_sidecar/testdata/model_endpoint_nfkc.json), surrogates excluded.
func TestModelEndpointNFKCOverEveryCodePoint(t *testing.T) {
	raw, err := os.ReadFile("../../vision_sidecar/testdata/model_endpoint_nfkc.json")
	if err != nil {
		t.Fatal(err)
	}
	var golden struct {
		Python string     `json:"python"`
		Raises [][2]int32 `json:"raises"`
	}
	if err := json.Unmarshal(raw, &golden); err != nil {
		t.Fatal(err)
	}
	if golden.Python != "3.13.11" || len(golden.Raises) == 0 {
		t.Fatalf("golden from Python %q with %d ranges", golden.Python, len(golden.Raises))
	}
	raises := func(c rune) bool {
		for _, r := range golden.Raises {
			if c >= r[0] && c <= r[1] {
				return true
			}
		}
		return false
	}
	mismatches := 0
	for c := rune(0); c <= utf8.MaxRune; c++ {
		if c >= 0xD800 && c <= 0xDFFF {
			continue
		}
		_, _, ok := ModelEndpoint("http://u"+string(c)+"x@h/", "http", "https")
		if ok == raises(c) {
			if mismatches++; mismatches <= 20 {
				t.Errorf("U+%04X: Go ok %v, Python raises %v", c, ok, raises(c))
			}
		}
	}
	if mismatches > 0 {
		t.Errorf("%d code points differ", mismatches)
	}
}
