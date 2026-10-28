package handler

import (
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

func writeSymbolMaps(t *testing.T, dir string, names ...string) {
	t.Helper()
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	for _, name := range names {
		if err := os.WriteFile(filepath.Join(dir, name), []byte("{}"), 0o644); err != nil {
			t.Fatal(err)
		}
	}
}

// The listed names are the fork's sorted union of *.json stems (D24 slice A
// S1/S2): a name in both the bundled and the operator directory once, dot
// files with pathlib's stems, no other suffixes, a missing directory contributes nothing, and
// RAGFLOW_SYMBOL_MAP_PATHS adds its directory entries.
func TestSymbolMapNamesAreTheForks(t *testing.T) {
	root := t.TempDir()
	bundled, operator, extra := filepath.Join(root, "bundled"), filepath.Join(root, "config"), filepath.Join(root, "extra")
	writeSymbolMaps(t, bundled, "tcm.json", "math.json", ".hidden.json", ".json", "notes.txt")
	writeSymbolMaps(t, operator, "tcm.json", "astrology.json")
	writeSymbolMaps(t, extra, "zodiac.json")

	t.Setenv("RAGFLOW_SYMBOL_MAP_PATHS", "")
	if got, want := symbolMapNames(symbolMapDirs([]string{bundled, operator})), []string{".hidden", ".json", "astrology", "math", "tcm"}; !reflect.DeepEqual(got, want) {
		t.Fatalf("bundled+config = %v, want %v", got, want)
	}
	if got, want := symbolMapNames(symbolMapDirs([]string{bundled, filepath.Join(root, "absent")})), []string{".hidden", ".json", "math", "tcm"}; !reflect.DeepEqual(got, want) {
		t.Fatalf("bundled, config absent = %v, want %v", got, want)
	}
	t.Setenv("RAGFLOW_SYMBOL_MAP_PATHS", extra+string(os.PathListSeparator)+filepath.Join(bundled, "tcm.json"))
	if got, want := symbolMapNames(symbolMapDirs([]string{bundled})), []string{".hidden", ".json", "math", "tcm", "zodiac"}; !reflect.DeepEqual(got, want) {
		t.Fatalf("with RAGFLOW_SYMBOL_MAP_PATHS = %v, want %v", got, want)
	}
	if got := symbolMapNames(symbolMapDirs(nil)); !reflect.DeepEqual(got, []string{"zodiac"}) {
		t.Fatalf("env only = %v", got)
	}
}
