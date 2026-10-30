package api

import (
	"os"
	"path/filepath"
	"testing"
)

// The embedding check compares a candidate's stored key with the key the
// query workers read (R7): Go reads the same file the same way.
func TestReadForkModelKey(t *testing.T) {
	dir := t.TempDir()
	if key, err := readForkModelKey(filepath.Join(dir, "absent")); err != nil || key != "" {
		t.Fatalf("absent: %q %v", key, err)
	}
	path := filepath.Join(dir, "model-api-key")
	if err := os.WriteFile(path, []byte(" key-1\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if key, err := readForkModelKey(path); err != nil || key != "key-1" {
		t.Fatalf("present: %q %v", key, err)
	}
	if _, err := readForkModelKey(dir); err == nil {
		t.Fatal("an unreadable key was read as empty")
	}
	if err := os.WriteFile(path, []byte{0xff}, 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := readForkModelKey(path); err == nil {
		t.Fatal("a key that is not UTF-8 was read")
	}
}
