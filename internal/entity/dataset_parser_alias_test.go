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

func TestBuiltinParserAliasesAreOneToOne(t *testing.T) {
	aliases := BuiltinParserAliases()
	canonicals := map[string]string{}
	for legacy, canonical := range aliases {
		if other, dup := canonicals[canonical]; dup {
			t.Errorf("legacy ids %q and %q both alias to %q", other, legacy, canonical)
		}
		canonicals[canonical] = legacy
		if _, chained := aliases[canonical]; chained {
			t.Errorf("canonical id %q is itself a legacy key", canonical)
		}
		if legacy == canonical {
			t.Errorf("alias %q maps to itself", legacy)
		}
	}
	if len(legacyByCanonical) != len(aliases) {
		t.Errorf("inverse has %d entries, table has %d", len(legacyByCanonical), len(aliases))
	}
}
