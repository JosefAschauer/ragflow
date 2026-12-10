//
//  Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
//  Licensed under the Apache License, Version 2.0 (the "License");
//  you may not use this file except in compliance with the License.
//  You may obtain a copy of the License at
//
//      http://www.apache.org/licenses/LICENSE-2.0
//
//  Unless required by applicable law or agreed to in writing, software
//  distributed under the License is distributed on an "AS IS" BASIS,
//  WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
//  See the License for the specific language governing permissions and
//  limitations under the License.
//

package file

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The diff in the wiki page history wire fixture
// (internal/handler/testdata/wiki_commit_wire/detail_input.json) must be what
// the page-edit writer stores, so the web diff pins parse a real diff.
// Regenerating it is opt-in: set WIKI_COMMIT_WIRE_REGEN_DIR to a writable
// directory and copy the written file into testdata by hand.
func TestWikiCommitWireDiff_FixtureIsWriterOutput(t *testing.T) {
	path := filepath.Join("..", "..", "handler", "testdata", "wiki_commit_wire", "detail_input.json")
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read fixture: %v", err)
	}
	var input struct {
		ContentBefore string `json:"content_before"`
		ContentAfter  string `json:"content_after"`
		Diff          string `json:"diff"`
	}
	if err := json.Unmarshal(raw, &input); err != nil {
		t.Fatalf("decode fixture: %v", err)
	}

	got := unifiedDiff(input.ContentBefore, input.ContentAfter)
	if dir := os.Getenv("WIKI_COMMIT_WIRE_REGEN_DIR"); dir != "" {
		input.Diff = got
		out, err := json.MarshalIndent(input, "", "  ")
		if err != nil {
			t.Fatalf("encode fixture: %v", err)
		}
		if err := os.WriteFile(filepath.Join(dir, "detail_input.json"), append(out, '\n'), 0o644); err != nil {
			t.Fatalf("write fixture: %v", err)
		}
		t.Logf("wrote detail_input.json to %s", dir)
		return
	}
	if got != input.Diff {
		t.Fatalf("fixture diff is not the writer's output\ngot:  %q\nwant: %q", got, input.Diff)
	}

	lines := strings.Split(input.Diff, "\n")
	if len(lines) < 3 || !strings.HasPrefix(lines[0], "--- ") || !strings.HasPrefix(lines[1], "+++ ") {
		t.Fatalf("diff must open with ---/+++ headers: %q", input.Diff)
	}
	var hunks, context, added, removed int
	for _, line := range lines[2:] {
		switch {
		case strings.HasPrefix(line, "@@"):
			hunks++
		case strings.HasPrefix(line, "+"):
			added++
		case strings.HasPrefix(line, "-"):
			removed++
		case strings.HasPrefix(line, " "):
			context++
		}
	}
	if hunks == 0 || context == 0 || added == 0 || removed == 0 {
		t.Fatalf("diff needs a hunk, context, added and removed lines: hunks=%d context=%d added=%d removed=%d in %q",
			hunks, context, added, removed, input.Diff)
	}
}
