//
// Copyright 2026 The InfiniFlow Authors. All Rights Reserved.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.
//

package connector

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"
)

// rc68Connector builds a WebDAV connector over a stubbed listing, without a server.
func rc68Connector(t *testing.T, files []webdavFile) *WebDAVConnector {
	t.Helper()
	c := webDAVTestConnector(t, "http://dav.example.test", false, 10)
	c.listFiles = func(ctx context.Context, target string) ([]webdavFile, error) { return files, nil }
	return c
}

func rc68File(name string, size int64) webdavFile {
	return webdavFile{
		url:         "http://dav.example.test/docs/" + name,
		size:        size,
		hasSize:     true,
		modified:    time.Date(2026, 1, 3, 0, 0, 0, 0, time.UTC),
		hasModified: true,
	}
}

var rc68Window = SyncRequest{FromBeginning: true, WindowEnd: time.Date(2026, 1, 7, 0, 0, 0, 0, time.UTC)}

// rc68SyncDocs opens a sync and drains every batch.
func rc68SyncDocs(t *testing.T, c *WebDAVConnector, request SyncRequest) (SyncSession, []SourceDocument) {
	t.Helper()
	session, err := c.OpenSync(t.Context(), request)
	if err != nil {
		t.Fatalf("OpenSync failed: %v", err)
	}
	t.Cleanup(func() { _ = session.Close() })
	var docs []SourceDocument
	for {
		batch, err := session.NextBatch(t.Context())
		if errors.Is(err, io.EOF) {
			return session, docs
		}
		if err != nil {
			t.Fatalf("NextBatch failed: %v", err)
		}
		docs = append(docs, batch.Documents...)
	}
}

func rc68Names(docs []SourceDocument) string {
	names := make([]string, 0, len(docs))
	for _, d := range docs {
		names = append(names, d.SemanticIdentifier)
	}
	return strings.Join(names, ",")
}

// W1: the listing makes lazy documents and never downloads.
func TestRC68W1_OpenSyncIsLazy(t *testing.T) {
	c := rc68Connector(t, []webdavFile{rc68File("a.txt", 3), rc68File("b.txt", 4), rc68File("c.txt", 5)})
	c.downloadFile = func(ctx context.Context, fileURL string) ([]byte, error) {
		t.Errorf("downloadFile called at open for %s", fileURL)
		return []byte("x"), nil
	}
	_, docs := rc68SyncDocs(t, c, rc68Window)
	if len(docs) != 3 {
		t.Fatalf("docs = %d, want 3", len(docs))
	}
	for i, d := range docs {
		name := fmt.Sprintf("%c.txt", 'a'+i)
		if d.Blob != nil || d.Fingerprint != "" {
			t.Errorf("%s: blob %q fingerprint %q, want nil and empty", name, d.Blob, d.Fingerprint)
		}
		wantRef := FetchReference{Key: "http://dav.example.test/docs/" + name, SizeHint: int64(3 + i)}
		if d.FetchRef == nil || *d.FetchRef != wantRef {
			t.Errorf("%s: FetchRef = %+v, want %+v", name, d.FetchRef, wantRef)
		}
	}
}

func rc68FilterListing() []webdavFile {
	return []webdavFile{
		rc68File("zero.txt", 0),
		rc68File("atcap.txt", maxWebDAVResponseSize),
		rc68File("overcap.txt", maxWebDAVResponseSize+1),
	}
}

// W2: size 0 and size over the download cap are dropped; the cap itself stays (threshold above the cap).
func TestRC68W2_SyncFilterDropsZeroAndOverCap(t *testing.T) {
	c := rc68Connector(t, rc68FilterListing())
	c.sizeThreshold = maxWebDAVResponseSize * 2
	_, docs := rc68SyncDocs(t, c, rc68Window)
	if got := rc68Names(docs); got != "atcap.txt" {
		t.Fatalf("sync docs = %q, want only atcap.txt", got)
	}
}

// W3: with the default 20 MiB threshold the lower bound wins.
func TestRC68W3_DefaultThresholdBelowCap(t *testing.T) {
	c := rc68Connector(t, []webdavFile{
		rc68File("atthreshold.txt", defaultWebDAVSizeThreshold),
		rc68File("overthreshold.txt", defaultWebDAVSizeThreshold+1),
	})
	c.sizeThreshold = defaultWebDAVSizeThreshold
	_, docs := rc68SyncDocs(t, c, rc68Window)
	if got := rc68Names(docs); got != "atthreshold.txt" {
		t.Fatalf("sync docs = %q, want only atthreshold.txt", got)
	}
}

// W4: prune keeps its threshold-only filter, a superset of what sync delivers.
func TestRC68W4_PruneRetainsWhatSyncDrops(t *testing.T) {
	c := rc68Connector(t, rc68FilterListing())
	c.sizeThreshold = maxWebDAVResponseSize * 2
	session, err := c.OpenPrune(t.Context(), PruneRequest{})
	if err != nil {
		t.Fatalf("OpenPrune failed: %v", err)
	}
	defer session.Close()
	batch, err := session.NextBatch(t.Context())
	if err != nil {
		t.Fatalf("NextBatch failed: %v", err)
	}
	var got []string
	for _, d := range batch.Documents {
		got = append(got, d.SourceID[strings.LastIndex(d.SourceID, "/")+1:])
	}
	want := "atcap.txt,overcap.txt,zero.txt"
	if strings.Join(got, ",") != want {
		t.Fatalf("prune retains %v, want %s", got, want)
	}
}

func rc68Session(t *testing.T, c *WebDAVConnector) (Fetcher, FetchReference) {
	t.Helper()
	session, _ := rc68SyncDocs(t, c, rc68Window)
	fetcher, ok := session.(Fetcher)
	if !ok {
		t.Fatalf("session %T is not a Fetcher", session)
	}
	return fetcher, FetchReference{Key: "http://dav.example.test/docs/a.txt", SizeHint: 5}
}

// W5: a 404 status error (a pointer, as client.download returns it) is the gone sentinel.
func TestRC68W5_Fetch404IsGone(t *testing.T) {
	c := rc68Connector(t, []webdavFile{rc68File("a.txt", 5)})
	c.downloadFile = func(ctx context.Context, fileURL string) ([]byte, error) {
		return nil, &webdavStatusError{status: http.StatusNotFound, url: fileURL}
	}
	fetcher, ref := rc68Session(t, c)
	_, err := fetcher.Fetch(t.Context(), ref)
	if !errors.Is(err, ErrSourceDocumentGone) {
		t.Fatalf("Fetch err = %v, want ErrSourceDocumentGone", err)
	}
	if !strings.Contains(err.Error(), ref.Key) {
		t.Fatalf("error %q does not name the URL", err)
	}
}

// W5r: a real 404 through the real client.download reaches the sentinel.
func TestRC68W5r_Real404IsGone(t *testing.T) {
	files := map[string]webdavTestFile{
		"/":                {isDir: true},
		"/notes/":          {isDir: true},
		"/notes/here.txt":  {content: "x", size: 1, hasSize: true, modified: "Fri, 02 Jan 2026 00:00:00 GMT"},
		"/notes/vanish.md": {content: "y", size: 1, hasSize: true, modified: "Fri, 02 Jan 2026 00:00:00 GMT"},
	}
	server, _, _ := newWebDAVTestServer(t, files)
	c := webDAVTestConnector(t, server.URL, false, 10)
	session, docs := rc68SyncDocs(t, c, rc68Window)
	if len(docs) != 2 {
		t.Fatalf("docs = %d, want 2", len(docs))
	}
	var here, vanish *FetchReference
	for _, doc := range docs {
		switch doc.FetchRef.Key {
		case server.URL + "/notes/here.txt":
			here = doc.FetchRef
		case server.URL + "/notes/vanish.md":
			vanish = doc.FetchRef
		}
	}
	if here == nil || vanish == nil {
		t.Fatalf("listing refs = %+v, %+v, want both listed files", docs[0].FetchRef, docs[1].FetchRef)
	}
	// The listing came from the server; the file is deleted between listing and fetch.
	delete(files, "/notes/vanish.md")
	_, err := session.(Fetcher).Fetch(t.Context(), *vanish)
	if !errors.Is(err, ErrSourceDocumentGone) {
		t.Fatalf("Fetch of a real 404 = %v, want ErrSourceDocumentGone", err)
	}
	if blob, err := session.(Fetcher).Fetch(t.Context(), *here); err != nil || string(blob) != "x" {
		t.Fatalf("Fetch of an existing file = %q, %v", blob, err)
	}
}

// W6: every other failure stays a plain per-document error.
func TestRC68W6_OtherErrorsAreNotGone(t *testing.T) {
	cases := map[string]error{
		"403":       &webdavStatusError{status: http.StatusForbidden},
		"410":       &webdavStatusError{status: http.StatusGone},
		"500":       &webdavStatusError{status: http.StatusInternalServerError},
		"transport": errors.New("connection reset"),
	}
	for name, injected := range cases {
		t.Run(name, func(t *testing.T) {
			c := rc68Connector(t, []webdavFile{rc68File("a.txt", 5)})
			c.downloadFile = func(ctx context.Context, fileURL string) ([]byte, error) { return nil, injected }
			fetcher, ref := rc68Session(t, c)
			_, err := fetcher.Fetch(t.Context(), ref)
			if err == nil || errors.Is(err, ErrSourceDocumentGone) {
				t.Fatalf("Fetch err = %v, want a non-gone error", err)
			}
			if !errors.Is(err, injected) {
				t.Fatalf("Fetch err = %v, want the injected error unchanged", err)
			}
		})
	}
}

// W7: an empty body for a file listed with bytes is an error.
func TestRC68W7_EmptyBodyIsError(t *testing.T) {
	c := rc68Connector(t, []webdavFile{rc68File("a.txt", 5)})
	c.downloadFile = func(ctx context.Context, fileURL string) ([]byte, error) { return nil, nil }
	fetcher, ref := rc68Session(t, c)
	_, err := fetcher.Fetch(t.Context(), ref)
	if err == nil || errors.Is(err, ErrSourceDocumentGone) {
		t.Fatalf("Fetch err = %v, want a non-gone error", err)
	}
}

// W8: the oversize error is a per-document error, not gone.
func TestRC68W8_OversizeIsNotGone(t *testing.T) {
	c := rc68Connector(t, []webdavFile{rc68File("a.txt", 5)})
	oversize := fmt.Errorf("webdav response exceeds maximum size of %d bytes", maxWebDAVResponseSize)
	c.downloadFile = func(ctx context.Context, fileURL string) ([]byte, error) { return nil, oversize }
	fetcher, ref := rc68Session(t, c)
	_, err := fetcher.Fetch(t.Context(), ref)
	if err == nil || errors.Is(err, ErrSourceDocumentGone) || !errors.Is(err, oversize) {
		t.Fatalf("Fetch err = %v, want the oversize error, not gone", err)
	}
}

// W9: the downloaded bytes are returned unchanged.
func TestRC68W9_FetchReturnsBytes(t *testing.T) {
	c := rc68Connector(t, []webdavFile{rc68File("a.txt", 5)})
	c.downloadFile = func(ctx context.Context, fileURL string) ([]byte, error) { return []byte("hello"), nil }
	fetcher, ref := rc68Session(t, c)
	blob, err := fetcher.Fetch(t.Context(), ref)
	if err != nil || string(blob) != "hello" {
		t.Fatalf("Fetch = %q, %v", blob, err)
	}
}

// W10: resume finds an anchor whose download fails; nothing is downloaded at open.
func TestRC68W10_ResumeAnchorWithFailingDownload(t *testing.T) {
	c := rc68Connector(t, []webdavFile{rc68File("a.txt", 1), rc68File("b.txt", 1), rc68File("c.txt", 1)})
	c.batchSize = 1
	c.downloadFile = func(ctx context.Context, fileURL string) ([]byte, error) {
		return nil, errors.New("download must not run at open")
	}
	anchor := c.sourceID("http://dav.example.test/docs/b.txt")
	request := rc68Window
	request.Resume = &SyncCheckpoint{Cursor: anchor, SourceID: anchor}
	session, err := c.OpenSync(t.Context(), request)
	if err != nil {
		t.Fatalf("OpenSync with resume failed: %v", err)
	}
	defer session.Close()
	batch, err := session.NextBatch(t.Context())
	if err != nil {
		t.Fatalf("NextBatch failed: %v", err)
	}
	if len(batch.Documents) != 1 || batch.Documents[0].SemanticIdentifier != "c.txt" {
		t.Fatalf("first batch after resume = %v, want c.txt", rc68Names(batch.Documents))
	}
}

// W12: a body that grows past the cap after the listing is a per-document error, through the real client.
func TestRC68W12_BodyOverCapAtFetchIsNotGone(t *testing.T) {
	content := strings.Repeat("x", maxWebDAVResponseSize+1)
	server, _, getRequests := newWebDAVTestServer(t, map[string]webdavTestFile{
		"/":                {isDir: true},
		"/notes/":          {isDir: true},
		"/notes/large.txt": {content: content, size: 10, hasSize: true, modified: "Fri, 02 Jan 2026 00:00:00 GMT"},
	})
	c := webDAVTestConnector(t, server.URL, false, 10)
	session, docs := rc68SyncDocs(t, c, rc68Window)
	if len(docs) != 1 || len(*getRequests) != 0 {
		t.Fatalf("docs = %d, GETs at open = %d; want 1 and 0", len(docs), len(*getRequests))
	}
	_, err := session.(Fetcher).Fetch(t.Context(), *docs[0].FetchRef)
	if err == nil || errors.Is(err, ErrSourceDocumentGone) {
		t.Fatalf("Fetch err = %v, want a non-gone size error", err)
	}
	if !strings.Contains(err.Error(), "exceeds maximum size") {
		t.Fatalf("Fetch err = %v, want the size cap error", err)
	}
}

// FP: the golden literal that the document-package integration test stores as the eager fingerprint.
func TestRC68FP_ContentFingerprintGolden(t *testing.T) {
	const golden = "2b38d6a6a608a53332157607e60a5cdf"
	if got := contentFingerprint([]byte("rc68 golden fingerprint bytes")); got != golden {
		t.Fatalf("contentFingerprint = %s, want %s", got, golden)
	}
}
