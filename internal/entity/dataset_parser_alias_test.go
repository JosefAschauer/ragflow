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

// TestGoParserIDStoresTheAlias pins the one fork-to-storage mapping both fork
// settings routes use (G-N2): naive is stored as general, other ids as given,
// and LegacyParserID inverts it.
func TestGoParserIDStoresTheAlias(t *testing.T) {
	for id, want := range map[string]string{"naive": "general", "general": "general", "paper": "paper", "": ""} {
		if got := GoParserID(id); got != want {
			t.Errorf("GoParserID(%q) = %q, want %q", id, got, want)
		}
	}
	for legacy := range BuiltinParserAliases() {
		if LegacyParserID(GoParserID(legacy)) != legacy {
			t.Errorf("GoParserID(%q) is not inverted by LegacyParserID", legacy)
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
