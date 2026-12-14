//go:build integration

package document

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strings"
	"testing"
	"time"

	"ragflow/internal/dao"
	rfengine "ragflow/internal/engine"
	"ragflow/internal/engine/qdrant"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode/forkmodetest"

	"gorm.io/gorm"
)

// RC-736 U2 on the real router and the lab's qdrant-go: the two image routes
// of a fork dataset, with the rows the test seeds in throwaway collections
// under tenant u7it<run>.... The endpoint and the run id come from the gate's
// runner (U7IT_QDRANT_URL, U7IT_RUN): a private container address, never
// localhost:6333 (production's Qdrant).

var rc736ImageRun = regexp.MustCompile(`^[a-z0-9]{8,24}$`)

type rc736Image struct {
	t        *testing.T
	endpoint string
	tenant   string
	svc      *DocumentService
	store    *fakeUploadStorage
}

// newRC736Image sets up a fork-mode tenant with a fork-profile dataset per id
// (vision generation 1), a document in each, and the real engine installed.
func newRC736Image(t *testing.T, suffix string, datasets ...string) *rc736Image {
	t.Helper()
	endpoint, run := os.Getenv("U7IT_QDRANT_URL"), os.Getenv("U7IT_RUN")
	if endpoint == "" && run == "" {
		t.Skip("U7IT_QDRANT_URL and U7IT_RUN are unset (the lab qdrant-go runner sets them)")
	}
	if !rc736ImageRun.MatchString(run) {
		t.Fatalf("refusing run id %q", run)
	}
	u, err := url.Parse(endpoint)
	if err != nil || u.Scheme != "http" || u.Port() != "6333" {
		t.Fatalf("refusing qdrant endpoint %q", endpoint)
	}
	if ip := net.ParseIP(u.Hostname()); ip == nil || ip.To4() == nil || ip.IsLoopback() || !ip.IsPrivate() {
		t.Fatalf("refusing qdrant endpoint %q: not a private IPv4 container address", endpoint)
	}
	forkmodetest.On(t)
	tenant := "u7it" + run + suffix
	db := setupServiceTestDB(t)
	pushServiceDB(t, db)
	ensureTestTenantOwner(t, tenant, tenant)
	status := string(entity.StatusValid)
	for _, kb := range datasets {
		for _, row := range []any{
			&entity.Knowledgebase{ID: kb, UserID: tenant, TenantID: tenant, Name: kb, EmbdID: "embd", VisionGeneration: 1, Status: &status},
			&entity.ForkDatasetProfile{KbID: kb, Profile: entity.ForkProfileV1},
			&entity.Document{ID: "doc-" + kb[:4], KbID: kb, UserID: tenant, CreatedBy: tenant, ParserConfig: entity.JSONMap{}},
		} {
			if err := db.Create(row).Error; err != nil {
				t.Fatal(err)
			}
		}
	}
	eng, err := rfengine.NewQdrantEngineForIntegration(endpoint, func() *gorm.DB { return db })
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(rfengine.InstallForIntegration(eng))
	svc := NewDocumentService()
	return &rc736Image{t: t, endpoint: endpoint, tenant: tenant, svc: svc, store: useFakeStorage(t)}
}

func (e *rc736Image) ctx() context.Context { return documentTestContextFor(e.t.Context(), e.tenant) }

func (e *rc736Image) raw(method, path string, body any) (int, []byte) {
	e.t.Helper()
	var data []byte
	if body != nil {
		var err error
		if data, err = json.Marshal(body); err != nil {
			e.t.Fatal(err)
		}
	}
	req, err := http.NewRequestWithContext(context.Background(), method, e.endpoint+path, bytes.NewReader(data))
	if err != nil {
		e.t.Fatal(err)
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := (&http.Client{Timeout: 30 * time.Second}).Do(req)
	if err != nil {
		e.t.Fatal(err)
	}
	defer resp.Body.Close()
	out, err := io.ReadAll(resp.Body)
	if err != nil {
		e.t.Fatal(err)
	}
	return resp.StatusCode, out
}

// collection creates the named collection with the points and drops it in the
// cleanup.
func (e *rc736Image) collection(name string, payloads ...map[string]any) {
	e.t.Helper()
	drop := func() {
		if code, body := e.raw(http.MethodDelete, "/collections/"+name, nil); code/100 != 2 && code != http.StatusNotFound {
			e.t.Errorf("drop %s = %d %s", name, code, body)
		}
	}
	drop()
	if code, body := e.raw(http.MethodPut, "/collections/"+name, map[string]any{"vectors": map[string]any{"dense": map[string]any{"size": 2, "distance": "Cosine"}}}); code/100 != 2 {
		e.t.Fatalf("create %s = %d %s", name, code, body)
	}
	e.t.Cleanup(drop)
	points := make([]any, len(payloads))
	for i, payload := range payloads {
		points[i] = map[string]any{"id": i + 1, "vector": map[string]any{"dense": []float64{0.1, 0.2}}, "payload": payload}
	}
	if code, body := e.raw(http.MethodPut, "/collections/"+name+"/points?wait=true", map[string]any{"points": points}); code/100 != 2 {
		e.t.Fatalf("upsert %s = %d %s", name, code, body)
	}
}

func (e *rc736Image) put(bucket, key string, image []byte) {
	e.t.Helper()
	if err := e.store.Put(e.ctx(), bucket, key, image); err != nil {
		e.t.Fatal(err)
	}
}

// both asserts what both URLs answer: the legacy route by image id and the
// document route by document and image id.
func (e *rc736Image) both(docID, imageID string, want []byte, wantNotFound bool) {
	e.t.Helper()
	for name, call := range map[string]func() ([]byte, error){
		"legacy route":   func() ([]byte, error) { return e.svc.GetDocumentImage(e.ctx(), imageID) },
		"document route": func() ([]byte, error) { return e.svc.GetDocumentImageForDocument(e.ctx(), docID, imageID) },
	} {
		got, err := call()
		switch {
		case wantNotFound && !errors.Is(err, ErrDocumentImageNotFound):
			e.t.Errorf("%s = %q, %v; want ErrDocumentImageNotFound", name, got, err)
		case !wantNotFound && (err != nil || !bytes.Equal(got, want)):
			e.t.Errorf("%s = %q, %v; want the image", name, got, err)
		}
	}
}

var imagePNG = []byte("\x89PNG\r\n\x1a\nimage")

// I4: a point of the legacy tenant-wide vision collection carries no kb_id;
// both routes find its image.
func TestRC736I4_LegacyCollectionHitWithoutKbID(t *testing.T) {
	kb := strings.Repeat("a", 32)
	e := newRC736Image(t, "i4", kb)
	imageID := kb + "-legacy.png"
	e.put(kb, "legacy.png", imagePNG)
	e.collection(qdrant.LegacyVisionName(e.tenant), map[string]any{"doc_id": "doc-" + kb[:4], "img_id": imageID})
	e.both("doc-"+kb[:4], imageID, imagePNG, false)
}

// I4x: a legacy point that names a document of another dataset of the same
// tenant (the caller can read both) never proves the image: 404 on both URLs
// and the bytes are not read.
func TestRC736I4x_LegacyHitOnAnotherDatasetsDocument(t *testing.T) {
	kbA, kbB := strings.Repeat("a", 32), strings.Repeat("b", 32)
	e := newRC736Image(t, "i4x", kbA, kbB)
	imageID := kbA + "-shared.png"
	e.put(kbA, "shared.png", imagePNG)
	e.collection(qdrant.LegacyVisionName(e.tenant), map[string]any{"doc_id": "doc-" + kbB[:4], "img_id": imageID})
	e.both("doc-"+kbB[:4], imageID, nil, true)
	if e.store.getCalls != 0 {
		t.Fatalf("storage Get called %d times for an image of another dataset", e.store.getCalls)
	}
}

// I6: an image that only an earlier vision generation holds (the dataset is
// at generation 1, the document's ledger names 0) is served on both URLs.
func TestRC736I6_EarlierVisionGeneration(t *testing.T) {
	kb := strings.Repeat("a", 32)
	e := newRC736Image(t, "i6", kb)
	if err := dao.DB.Create(&entity.Task{ID: "ledger", DocID: "doc-" + kb[:4], VisionGeneration: 0}).Error; err != nil {
		t.Fatal(err)
	}
	imageID := kb + "-gen0.png"
	e.put(kb, "gen0.png", imagePNG)
	earlier, err := qdrant.VisionName(e.tenant, kb, 0)
	if err != nil {
		t.Fatal(err)
	}
	e.collection(earlier, map[string]any{"kb_id": kb, "doc_id": "doc-" + kb[:4], "img_id": imageID})
	e.both("doc-"+kb[:4], imageID, imagePNG, false)
}
