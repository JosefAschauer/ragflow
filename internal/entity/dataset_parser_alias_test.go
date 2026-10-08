package entity

import "testing"

func TestLegacyParserIDInvertsTheAliasTable(t *testing.T) {
	for id, want := range map[string]string{"general": "naive", "naive": "naive", "paper": "paper", "": ""} {
		if got := LegacyParserID(id); got != want {
			t.Errorf("LegacyParserID(%q) = %q, want %q", id, got, want)
		}
	}
	for legacy, canonical := range BuiltinParserAliases() {
		if LegacyParserID(canonical) != legacy {
			t.Errorf("alias %s -> %s is not inverted", legacy, canonical)
		}
	}
}
