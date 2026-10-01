package main

import (
	"os"
	"path/filepath"
	"testing"
)

func TestHashPathDoesNotExposeContents(t *testing.T) {
	root := t.TempDir()
	if err := os.WriteFile(filepath.Join(root, "sample"), []byte("secret-content"), 0600); err != nil {
		t.Fatal(err)
	}
	record, err := hashPath(root, "sample")
	if err != nil {
		t.Fatal(err)
	}
	if record.SHA256 == "" || record.SHA256 == "secret-content" || record.Path != "sample" {
		t.Fatalf("unsafe or empty record: %+v", record)
	}
	missing, err := hashPath(root, "deleted")
	if err != nil || missing.State != "deleted" || missing.SHA256 != "" {
		t.Fatalf("deleted file record: %+v, %v", missing, err)
	}
}
