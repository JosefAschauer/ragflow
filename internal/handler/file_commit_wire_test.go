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

package handler

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"ragflow/internal/common"
	"ragflow/internal/entity"
)

// The wiki page history wire: the bodies the two dataset commit read routes
// answer, pinned as goldens that the web history UI tests serve as their
// transport answer. The service answers from the fixture inputs in
// testdata/wiki_commit_wire; every field is populated and distinct.
//
// Regenerating the goldens is opt-in: set WIKI_COMMIT_WIRE_REGEN_DIR to a
// writable directory and copy the written files into testdata by hand.

const wikiCommitWireDir = "testdata/wiki_commit_wire"

func readWikiCommitWire(t *testing.T, name string, into interface{}) {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(wikiCommitWireDir, name))
	if err != nil {
		t.Fatalf("read %s: %v", name, err)
	}
	if err := json.Unmarshal(raw, into); err != nil {
		t.Fatalf("decode %s: %v", name, err)
	}
}

// assertWikiCommitWireGolden compares the response body with the golden as
// JSON values, or writes the body when regeneration is requested.
func assertWikiCommitWireGolden(t *testing.T, w *httptest.ResponseRecorder, golden string) {
	t.Helper()
	if w.Code != http.StatusOK {
		t.Fatalf("expected HTTP 200, got %d: %s", w.Code, w.Body.String())
	}
	var got interface{}
	if err := json.Unmarshal(w.Body.Bytes(), &got); err != nil {
		t.Fatalf("decode response: %v", err)
	}
	if dir := os.Getenv("WIKI_COMMIT_WIRE_REGEN_DIR"); dir != "" {
		out, err := json.MarshalIndent(got, "", "  ")
		if err != nil {
			t.Fatalf("encode golden: %v", err)
		}
		if err := os.WriteFile(filepath.Join(dir, golden), append(out, '\n'), 0o644); err != nil {
			t.Fatalf("write golden: %v", err)
		}
		t.Logf("wrote %s to %s", golden, dir)
		return
	}
	var want interface{}
	readWikiCommitWire(t, golden, &want)
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("%s: response body differs from the golden\ngot:  %s\nwant: %s", golden, mustJSON(got), mustJSON(want))
	}
}

func mustJSON(v interface{}) string {
	out, _ := json.Marshal(v)
	return string(out)
}

func TestWikiCommitWire_ListGolden(t *testing.T) {
	var input struct {
		Total   int64                    `json:"total"`
		Commits []*entity.WikiPageCommit `json:"commits"`
	}
	readWikiCommitWire(t, "list_input.json", &input)

	r, mock := setupFileCommitTest("user-1")
	var gotDataset, gotPageType, gotSlug string
	mock.listPageCommitsFn = func(ctx context.Context, datasetID, pageType, slug string, page, pageSize int) ([]*entity.WikiPageCommit, int64, error) {
		gotDataset, gotPageType, gotSlug = datasetID, pageType, slug
		return input.Commits, input.Total, nil
	}

	// The web history sheet sends exactly one query param, slug=<page_type>/<slug>.
	w := httptest.NewRecorder()
	req, _ := http.NewRequest("GET", "/api/v1/datasets/kb-1/commits?slug=topic%2Fharbor-lights", nil)
	r.ServeHTTP(w, req)

	if gotDataset != "kb-1" || gotPageType != "topic" || gotSlug != "harbor-lights" {
		t.Fatalf("page commit lookup: dataset=%q page_type=%q slug=%q", gotDataset, gotPageType, gotSlug)
	}
	assertWikiCommitWireGolden(t, w, "list.golden.json")
}

func TestWikiCommitWire_DetailGolden(t *testing.T) {
	var detail entity.WikiPageCommitDetail
	readWikiCommitWire(t, "detail_commit.json", &detail)
	var input struct {
		ContentBefore string `json:"content_before"`
		ContentAfter  string `json:"content_after"`
		Diff          string `json:"diff"`
	}
	readWikiCommitWire(t, "detail_input.json", &input)
	detail.ContentAfter = input.ContentAfter
	detail.Diff = input.Diff
	if detail.Title == detail.Comments {
		t.Fatalf("fixture title and comments must differ")
	}

	r, mock := setupFileCommitTest("user-1")
	title := detail.Title
	mock.getCommitFn = func(ctx context.Context, commitID string) (*entity.FileCommit, error) {
		// Page-edit commits are scoped by dataset id and carry a title.
		return &entity.FileCommit{ID: commitID, FolderID: "kb-1", Message: title, Title: &title}, nil
	}
	var gotDataset, gotCommit string
	mock.getPageCommitDetailFn = func(ctx context.Context, datasetID, commitID string) (*entity.WikiPageCommitDetail, error) {
		gotDataset, gotCommit = datasetID, commitID
		return &detail, nil
	}

	w := httptest.NewRecorder()
	req, _ := http.NewRequest("GET", "/api/v1/datasets/kb-1/commits/"+detail.ID, nil)
	r.ServeHTTP(w, req)

	if gotDataset != "kb-1" || gotCommit != detail.ID {
		t.Fatalf("page commit detail lookup: dataset=%q commit=%q", gotDataset, gotCommit)
	}
	if code := decodeCode(t, w); code != float64(common.CodeSuccess) {
		t.Fatalf("expected code %d, got %v: %s", common.CodeSuccess, code, w.Body.String())
	}
	assertWikiCommitWireGolden(t, w, "detail.golden.json")
}
