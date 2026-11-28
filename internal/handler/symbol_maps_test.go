package handler

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"github.com/gin-gonic/gin"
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

func listedNames(t *testing.T, builtIn []string) []string {
	t.Helper()
	names, err := availableSymbolMapNames(builtIn)
	if err != nil {
		t.Fatalf("listing %v: %v", builtIn, err)
	}
	return names
}

// The listed names are the fork's sorted union of *.json stems (D24 slice A
// S1/S2): a name in both the bundled and the operator directory once, dot
// files with pathlib's stems, no other suffixes, a missing built-in directory
// contributes nothing, RAGFLOW_SYMBOL_MAP_PATHS adds its directory entries
// and a configured map file is skipped (R-10: listed, not probed).
func TestSymbolMapNamesAreTheForks(t *testing.T) {
	root := t.TempDir()
	bundled, operator, extra := filepath.Join(root, "bundled"), filepath.Join(root, "config"), filepath.Join(root, "extra")
	writeSymbolMaps(t, bundled, "tcm.json", "math.json", ".hidden.json", ".json", "notes.txt")
	writeSymbolMaps(t, operator, "tcm.json", "astrology.json")
	writeSymbolMaps(t, extra, "zodiac.json")

	t.Setenv("RAGFLOW_SYMBOL_MAP_PATHS", "")
	if got, want := listedNames(t, []string{bundled, operator}), []string{".hidden", ".json", "astrology", "math", "tcm"}; !reflect.DeepEqual(got, want) {
		t.Fatalf("bundled+config = %v, want %v", got, want)
	}
	if got, want := listedNames(t, []string{bundled, filepath.Join(root, "absent")}), []string{".hidden", ".json", "math", "tcm"}; !reflect.DeepEqual(got, want) {
		t.Fatalf("bundled, config absent = %v, want %v", got, want)
	}
	t.Setenv("RAGFLOW_SYMBOL_MAP_PATHS", extra+string(os.PathListSeparator)+filepath.Join(bundled, "tcm.json"))
	if got, want := listedNames(t, []string{bundled}), []string{".hidden", ".json", "math", "tcm", "zodiac"}; !reflect.DeepEqual(got, want) {
		t.Fatalf("with RAGFLOW_SYMBOL_MAP_PATHS = %v, want %v", got, want)
	}
	if got := listedNames(t, nil); !reflect.DeepEqual(got, []string{"zodiac"}) {
		t.Fatalf("env only = %v", got)
	}
}

// sol F1: configured entries normalise as str(pathlib.PurePosixPath(p)) (checked with python3 -B).
func TestPurePosixPathIsPathlibs(t *testing.T) {
	for in, want := range map[string]string{
		"a//b/./c/": "a/b/c", "a/../b": "a/../b", "//x/y": "//x/y", "///x": "/x", "/": "/", "": ".", ".": ".",
		"./a": "a", "/a/./../b/": "/a/../b",
	} {
		if got := purePosixPath(in); got != want {
			t.Errorf("purePosixPath(%q) = %q, want %q", in, got, want)
		}
	}
}

// unreadableDir is a directory its owner cannot list (the test runs as an
// unprivileged user without CAP_DAC_OVERRIDE).
func unreadableDir(t *testing.T, dir string) {
	t.Helper()
	writeSymbolMaps(t, dir, "tcm.json")
	if err := os.Chmod(dir, 0); err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.Chmod(dir, 0o755) })
	if _, err := os.ReadDir(dir); err == nil {
		t.Fatalf("%s is still readable (running with CAP_DAC_OVERRIDE?)", dir)
	}
}

// R-10 (fork fc9848db9): a location that cannot be listed is the route's
// error, never "no map": each cell's (repr, str) is CPython's OSError from
// os.scandir (verified with python3 -B against the same paths).
func TestSymbolMapListingFailures(t *testing.T) {
	root := t.TempDir()
	bundled := filepath.Join(root, "bundled")
	writeSymbolMaps(t, bundled, "tcm.json")
	unreadable := filepath.Join(root, "unreadable")
	unreadableDir(t, unreadable)
	loop := filepath.Join(root, "loop")
	if err := os.Symlink(loop, loop); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(root, "file")
	if err := os.WriteFile(file, []byte("not a directory"), 0o644); err != nil {
		t.Fatal(err)
	}
	cells := []struct {
		name       string
		builtIn    []string
		configured string
		repr       string
		at         string
	}{
		{"built-in unreadable", []string{unreadable}, "", "PermissionError(13, 'Permission denied')", unreadable},
		{"configured missing", []string{bundled}, filepath.Join(root, "absent"), "FileNotFoundError(2, 'No such file or directory')",
			filepath.Join(root, "absent")},
		{"configured unreadable", []string{bundled}, unreadable, "PermissionError(13, 'Permission denied')", unreadable},
		{"configured symlink loop", []string{bundled}, loop, "OSError(40, 'Too many levels of symbolic links')", loop},
		{"configured under a file", []string{bundled}, filepath.Join(file, "maps"), "NotADirectoryError(20, 'Not a directory')",
			filepath.Join(file, "maps")},
		{"built-in file", []string{file}, "", "NotADirectoryError(20, 'Not a directory')", file},
		// sol F1: pathlib keeps "..", so the kernel resolves "absent/.." and fails; filepath.Clean would list bundled.
		{"configured through a missing ..", nil, root + "/absent/../bundled", "FileNotFoundError(2, 'No such file or directory')",
			root + "/absent/../bundled"},
		// sol F2: Path.exists raises a stat error other than ENOENT/ENOTDIR/EBADF/ELOOP in the dedupe pass, before any
		// listing, so the later location's PermissionError wins over the earlier missing one.
		{"stat refused before listing", nil, filepath.Join(root, "absent") + ":" + filepath.Join(unreadable, "maps"),
			"PermissionError(13, 'Permission denied')", filepath.Join(unreadable, "maps")},
	}
	for _, cell := range cells {
		t.Setenv("RAGFLOW_SYMBOL_MAP_PATHS", cell.configured)
		names, err := availableSymbolMapNames(cell.builtIn)
		osErr, isOS := err.(*pyOSError)
		if names != nil || !isOS {
			t.Errorf("%s: names %v, err %v", cell.name, names, err)
			continue
		}
		if osErr.repr() != cell.repr || osErr.filename != cell.at {
			t.Errorf("%s: repr %s at %s, want %s at %s", cell.name, osErr.repr(), osErr.filename, cell.repr, cell.at)
		}
	}
	// str(e) is "[Errno N] strerror: 'filename'".
	t.Setenv("RAGFLOW_SYMBOL_MAP_PATHS", filepath.Join(root, "absent"))
	_, err := availableSymbolMapNames(nil)
	if osErr, _ := err.(*pyOSError); osErr == nil ||
		osErr.str() != "[Errno 2] No such file or directory: '"+filepath.Join(root, "absent")+"'" {
		t.Errorf("str: %v", err)
	}
}

// R-10: GET /symbol_maps answers a failed listing through
// server_error_response: code 100, message repr(e), data null; a "not_found"
// in str(e) (the path) is its 102 text.
func TestListSymbolMapsAnswersAFailedListing(t *testing.T) {
	gin.SetMode(gin.TestMode)
	root := t.TempDir()
	get := func() map[string]any {
		t.Helper()
		engine := gin.New()
		engine.GET("/symbol_maps", (&DatasetsHandler{}).ListSymbolMaps)
		w := httptest.NewRecorder()
		engine.ServeHTTP(w, httptest.NewRequest("GET", "/symbol_maps", nil))
		if w.Code != http.StatusOK {
			t.Fatalf("HTTP %d: %s", w.Code, w.Body.String())
		}
		var body map[string]any
		if err := json.Unmarshal(w.Body.Bytes(), &body); err != nil {
			t.Fatal(err)
		}
		return body
	}
	t.Setenv("RAGFLOW_SYMBOL_MAP_PATHS", filepath.Join(root, "absent"))
	body := get()
	data, hasData := body["data"]
	if body["code"] != 100.0 || body["message"] != "FileNotFoundError(2, 'No such file or directory')" || !hasData || data != nil {
		t.Errorf("missing configured directory: %v", body)
	}
	t.Setenv("RAGFLOW_SYMBOL_MAP_PATHS", filepath.Join(root, "not_found_maps"))
	if body := get(); body["code"] != 102.0 || body["message"] != "No chunk found! Check the chunk status please!" {
		t.Errorf("not_found in str(e): %v", body)
	}
	writeSymbolMaps(t, filepath.Join(root, "maps"), "zodiac.json")
	t.Setenv("RAGFLOW_SYMBOL_MAP_PATHS", filepath.Join(root, "maps"))
	if body := get(); body["code"] != 0.0 || !reflect.DeepEqual(body["data"], []any{"zodiac"}) {
		t.Errorf("healthy: %v", body)
	}
}
