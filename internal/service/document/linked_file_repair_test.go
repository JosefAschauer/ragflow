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

package document

import (
	"context"
	"errors"
	"sort"
	"strings"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/storage"
)

// objectGuardStorage fails the test on any write that could remove or
// overwrite an object, once armed, except the removals allow names
// ("bucket/key" for an object, "bucket" for an empty bucket: owner-gone).
type objectGuardStorage struct {
	storage.Storage
	t            *testing.T
	armed        bool
	allow        map[string]bool
	emptyBuckets []string
}

func (g *objectGuardStorage) RemoveEmptyBucket(ctx context.Context, bucket string) error {
	g.emptyBuckets = append(g.emptyBuckets, bucket)
	if g.armed && !g.allow[bucket] {
		g.t.Errorf("repair removed the empty bucket %s", bucket)
	}
	return g.Storage.RemoveEmptyBucket(ctx, bucket)
}

func (g *objectGuardStorage) Put(ctx context.Context, bucket, fnm string, data []byte, tenantID ...string) error {
	if g.armed {
		g.t.Errorf("repair wrote %s/%s with Put", bucket, fnm)
	}
	return g.Storage.Put(ctx, bucket, fnm, data, tenantID...)
}

func (g *objectGuardStorage) Remove(ctx context.Context, bucket, fnm string, tenantID ...string) error {
	if g.armed && !g.allow[bucket+"/"+fnm] {
		g.t.Errorf("repair removed %s/%s", bucket, fnm)
	}
	return g.Storage.Remove(ctx, bucket, fnm, tenantID...)
}

func (g *objectGuardStorage) RemoveBucket(ctx context.Context, bucket string) error {
	if g.armed {
		g.t.Errorf("repair removed bucket %s", bucket)
	}
	return g.Storage.RemoveBucket(ctx, bucket)
}

// ObjectExists refuses an empty key, as an object store does: the repair
// never stats the key of a virtual document.
func (g *objectGuardStorage) ObjectExists(ctx context.Context, bucket, fnm string) (bool, error) {
	if fnm == "" {
		return false, errors.New("object name cannot be empty")
	}
	return g.Storage.ObjectExists(ctx, bucket, fnm)
}

func (g *objectGuardStorage) Copy(ctx context.Context, srcBucket, srcPath, destBucket, destPath string) bool {
	if g.armed {
		if exists, err := g.Storage.ObjectExists(ctx, destBucket, destPath); err != nil {
			g.t.Errorf("probe %s/%s before the copy: %v", destBucket, destPath, err)
		} else if exists {
			g.t.Errorf("repair copied over the object %s/%s", destBucket, destPath)
		}
	}
	return g.Storage.Copy(ctx, srcBucket, srcPath, destBucket, destPath)
}

// repairFixture is a linkFixture whose storage refuses object removal and
// overwrite once the repair runs.
type repairFixture struct {
	*linkFixture
	guard *objectGuardStorage
}

func newRepairFixture(t *testing.T, kbs ...string) *repairFixture {
	t.Helper()
	f := newLinkFixture(t, kbs...)
	guard := &objectGuardStorage{Storage: f.store.Storage, t: t}
	f.store.Storage = guard
	return &repairFixture{linkFixture: f, guard: guard}
}

func (r *repairFixture) run(apply bool, datasets ...string) *LinkedFileRepairReport {
	r.t.Helper()
	r.guard.armed = true
	defer func() { r.guard.armed = false }()
	report, err := r.svc.documentSvc.RepairLinkedFiles(r.t.Context(), LinkedFileRepairOptions{Apply: apply, Datasets: datasets})
	if err != nil {
		r.t.Fatal(err)
	}
	return report
}

// legacy writes the RC-146 shape: the owner document src-doc of kb-a at
// a.pdf with its File, and a later link document of kb-b mapped to the same
// File and naming the same key.
func (r *repairFixture) legacy(linkID string) {
	r.t.Helper()
	r.doc("src-doc", "kb-a", "a.pdf", "a.pdf", 1000)
	r.doc(linkID, "kb-b", "a.pdf", "a.pdf", 3000)
	r.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-doc", linkID)
}

func entryOf(t *testing.T, report *LinkedFileRepairReport, state, id string) LinkedFileRepairEntry {
	t.Helper()
	for _, e := range report.Entries {
		if e.State == state && (e.DocumentID == id || (e.DocumentID == "" && e.FileID == id) || (state == RepairUnmappedFile && e.FileID == id)) {
			return e
		}
	}
	t.Fatalf("no %s entry for %s in %+v", state, id, report.Entries)
	return LinkedFileRepairEntry{}
}

// plan reduces a report to its decided states, for comparing two runs.
func plan(report *LinkedFileRepairReport) []string {
	var out []string
	for _, e := range report.Entries {
		out = append(out, e.State+"|"+e.FileID+"|"+e.MappingID+"|"+e.DocumentID)
	}
	sort.Strings(out)
	return out
}

func (r *repairFixture) mappedFile(docID string) entity.File { return r.fileOf(docID) }

func (r *repairFixture) docLocation(id string) string {
	r.t.Helper()
	var doc entity.Document
	if err := r.db.Where("id = ?", id).Take(&doc).Error; err != nil {
		r.t.Fatal(err)
	}
	return deref(doc.Location)
}

// assertOwnRow asserts the document maps to its own File row in its
// dataset's folder, at the document's key.
func (r *repairFixture) assertOwnRow(docID, kb string) entity.File {
	r.t.Helper()
	file := r.fileOf(docID)
	if file.ID == "src-file" || deref(file.Location) != r.docLocation(docID) || file.SourceType != string(entity.FileSourceKnowledgebase) {
		r.t.Fatalf("File row of %s = %+v, want its own row at its key", docID, file)
	}
	var folder entity.File
	if err := r.db.Where("id = ?", file.ParentID).Take(&folder).Error; err != nil || folder.Name != "Dataset "+kb {
		r.t.Fatalf("File row of %s is under %+v, %v; want the folder of %s", docID, folder, err, kb)
	}
	return file
}

// assertOwnerKept asserts the owner's File row is unchanged and maps only
// the owner (R3).
func (r *repairFixture) assertOwnerKept() {
	r.t.Helper()
	file := r.fileOf("src-doc")
	if file.ID != "src-file" || file.ParentID != "folder-src-file" {
		r.t.Fatalf("owner File = %+v, want src-file unchanged", file)
	}
	if mappings := r.mappingsOfFile("src-file"); len(mappings) != 1 {
		r.t.Fatalf("owner File mappings = %d, want one", len(mappings))
	}
}

// P26: one fixture per state. Each runs dry, then applies: both runs plan the
// same states, the dry run writes nothing, no object is removed or
// overwritten, and a second run finds nothing left to move.
func TestRepairLinkedFilesStates(t *testing.T) {
	for _, test := range []struct {
		name   string
		setup  func(*repairFixture)
		state  string
		id     string
		verify func(*repairFixture, LinkedFileRepairEntry)
	}{
		{name: "owner undecided", state: RepairOwnerUndecided, id: "link", setup: func(r *repairFixture) {
			r.doc("src-doc", "kb-a", "a.pdf", "a.pdf", 1000)
			r.doc("link", "kb-b", "a.pdf", "a.pdf", 1500)
			r.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-doc", "link")
			r.put("kb-a", "a.pdf", linkSourceBytes)
		}, verify: func(r *repairFixture, e LinkedFileRepairEntry) {
			if len(r.mappingsOfFile("src-file")) != 2 {
				r.t.Fatal("an undecided File's mappings were moved")
			}
			if e.OwnerGone {
				r.t.Fatalf("entry %+v reports the owner gone, want undecided only", e)
			}
		}},
		{name: "colliding", state: RepairColliding, id: "link", setup: func(r *repairFixture) {
			r.legacy("link")
			r.doc("upload", "kb-b", "upload.pdf", "a.pdf", 500)
			r.put("kb-a", "a.pdf", linkSourceBytes)
			r.put("kb-b", "a.pdf", "upload bytes")
		}, verify: func(r *repairFixture, e LinkedFileRepairEntry) {
			if !e.Reparse || e.NewKey == "" || r.docLocation("link") != e.NewKey {
				r.t.Fatalf("colliding entry %+v, link at %q; want a fresh key and reparse", e, r.docLocation("link"))
			}
			if r.read("kb-b", e.NewKey) != linkSourceBytes || r.read("kb-b", "a.pdf") != "upload bytes" {
				r.t.Fatal("colliding copy did not land on its own key beside the upload")
			}
			r.assertOwnRow("link", "kb-b")
			r.assertOwnerKept()
		}},
		{name: "colliding, source lost", state: RepairCollidingSourceLost, id: "link", setup: func(r *repairFixture) {
			r.legacy("link")
			r.doc("upload", "kb-b", "upload.pdf", "a.pdf", 500)
			r.put("kb-b", "a.pdf", "upload bytes")
		}, verify: func(r *repairFixture, _ LinkedFileRepairEntry) {
			if r.fileOf("link").ID != "src-file" || r.docLocation("link") != "a.pdf" {
				r.t.Fatal("a report-only pair was changed")
			}
		}},
		{name: "adopted", state: RepairAdopted, id: "link", setup: func(r *repairFixture) {
			r.legacy("link")
			r.put("kb-a", "a.pdf", linkSourceBytes)
			r.put("kb-b", "a.pdf", linkSourceBytes)
		}, verify: func(r *repairFixture, e LinkedFileRepairEntry) {
			if e.Reparse || e.NewKey != "" {
				r.t.Fatalf("adopted entry %+v, want no copy and no reparse", e)
			}
			r.assertOwnRow("link", "kb-b")
			r.assertOwnerKept()
		}},
		{name: "adopted, bytes differ", state: RepairAdoptedDiffers, id: "link", setup: func(r *repairFixture) {
			r.legacy("link")
			r.put("kb-a", "a.pdf", linkSourceBytes)
			r.put("kb-b", "a.pdf", "other bytes")
		}, verify: func(r *repairFixture, _ LinkedFileRepairEntry) {
			r.assertOwnRow("link", "kb-b")
			if r.read("kb-b", "a.pdf") != "other bytes" {
				r.t.Fatal("the differing object was changed")
			}
		}},
		{name: "adopted, unverified", state: RepairAdoptedUnverified, id: "link", setup: func(r *repairFixture) {
			r.legacy("link")
			r.put("kb-b", "a.pdf", "link bytes")
		}, verify: func(r *repairFixture, _ LinkedFileRepairEntry) {
			r.assertOwnRow("link", "kb-b")
			r.assertOwnerKept()
		}},
		{name: "copied", state: RepairCopied, id: "link", setup: func(r *repairFixture) {
			r.legacy("link")
			r.put("kb-a", "a.pdf", linkSourceBytes)
		}, verify: func(r *repairFixture, e LinkedFileRepairEntry) {
			if !e.Reparse || r.read("kb-b", "a.pdf") != linkSourceBytes {
				r.t.Fatalf("copied entry %+v, want the source copied to the key and reparse", e)
			}
			r.assertOwnRow("link", "kb-b")
			r.assertOwnerKept()
		}},
		{name: "source lost", state: RepairSourceLost, id: "link", setup: func(r *repairFixture) {
			r.legacy("link")
		}, verify: func(r *repairFixture, e LinkedFileRepairEntry) {
			if e.OwnerGone || r.fileOf("link").ID != "src-file" {
				r.t.Fatalf("source-lost entry %+v changed or reported the owner gone", e)
			}
		}},
		{name: "source lost, owner gone", state: RepairSourceLost, id: "link", setup: func(r *repairFixture) {
			r.doc("link", "kb-b", "a.pdf", "a.pdf", 3000)
			r.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "link")
		}, verify: func(r *repairFixture, e LinkedFileRepairEntry) {
			if !e.OwnerGone {
				r.t.Fatalf("entry %+v, want owner_gone", e)
			}
		}},
		{name: "owner gone, adopted, File left unmapped", state: RepairAdoptedUnverified, id: "link", setup: func(r *repairFixture) {
			r.doc("link", "kb-b", "a.pdf", "a.pdf", 3000)
			r.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "link")
			r.put("kb-b", "a.pdf", "link bytes")
		}, verify: func(r *repairFixture, _ LinkedFileRepairEntry) {
			r.assertOwnRow("link", "kb-b")
			if r.fileRows("src-file") != 0 {
				r.t.Fatal("the File this run left unmapped was kept")
			}
		}},
		{name: "virtual key, rows only", state: RepairRowsOnly, id: "link", setup: func(r *repairFixture) {
			r.doc("src-doc", "kb-a", "v.txt", "", 1000)
			r.doc("link", "kb-b", "v.txt", "", 3000)
			r.doc("other-virtual", "kb-b", "w.txt", "", 500)
			r.file("src-file", "v.txt", "", "knowledgebase", 2000, "src-doc", "link")
		}, verify: func(r *repairFixture, _ LinkedFileRepairEntry) {
			r.assertOwnRow("link", "kb-b")
			r.assertOwnerKept()
		}},
		{name: "mapping without a File, object present", state: RepairAdoptedUnverified, id: "link", setup: func(r *repairFixture) {
			r.doc("link", "kb-b", "a.pdf", "a.pdf", 3000)
			insertTestFile2Document(r.t, "dangling", "gone-file", "link")
			r.put("kb-b", "a.pdf", "link bytes")
		}, verify: func(r *repairFixture, e LinkedFileRepairEntry) {
			if !e.FileMissing || !e.OwnerGone {
				r.t.Fatalf("entry %+v, want file_missing and owner_gone", e)
			}
			r.assertOwnRow("link", "kb-b")
		}},
		{name: "mapping without a File, colliding", state: RepairCollidingSourceLost, id: "link", setup: func(r *repairFixture) {
			r.doc("link", "kb-b", "a.pdf", "a.pdf", 3000)
			r.doc("upload", "kb-b", "upload.pdf", "a.pdf", 500)
			insertTestFile2Document(r.t, "dangling", "gone-file", "link")
			r.put("kb-b", "a.pdf", "upload bytes")
		}, verify: func(r *repairFixture, _ LinkedFileRepairEntry) {
			if mappings := r.mappingsOfFile("gone-file"); len(mappings) != 1 {
				r.t.Fatal("a report-only dangling mapping was moved")
			}
		}},
		{name: "mapping without a document", state: RepairMissingDocument, id: "gone-doc", setup: func(r *repairFixture) {
			r.doc("src-doc", "kb-a", "a.pdf", "a.pdf", 1000)
			r.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-doc", "gone-doc")
			r.file("orphan-file", "o.pdf", "o.pdf", "knowledgebase", 2000, "gone-doc-2")
		}, verify: func(r *repairFixture, _ LinkedFileRepairEntry) {
			r.assertOwnerKept()
			if r.fileRows("orphan-file") != 0 {
				r.t.Fatal("a File left without mappings by the repair was kept")
			}
		}},
	} {
		t.Run(test.name, func(t *testing.T) {
			r := newRepairFixture(t, "kb-a", "kb-b")
			test.setup(r)
			before := r.snapshotRows()
			dry := r.run(false)
			if got := entryOf(t, dry, test.state, test.id); got.Applied {
				t.Fatal("dry run applied")
			}
			if after := r.snapshotRows(); after != before {
				t.Fatalf("dry run changed rows: %s -> %s", before, after)
			}
			applied := r.run(true)
			if a, d := plan(applied), plan(dry); len(a) != len(d) || !equalStrings(a, d) {
				t.Fatalf("apply planned %v, dry run %v", a, d)
			}
			entry := entryOf(t, applied, test.state, test.id)
			if movesMapping(test.state) && (!entry.Applied || entry.Result != "") {
				t.Fatalf("entry %+v, want applied", entry)
			}
			if !movesMapping(test.state) && test.state != RepairMissingDocument && entry.Applied {
				t.Fatalf("report-only entry %+v applied", entry)
			}
			test.verify(r, entry)
			for _, e := range r.run(false).Entries {
				if movesMapping(e.State) || e.State == RepairMissingDocument || e.State == RepairUnmappedFile {
					t.Fatalf("second run still plans %+v", e)
				}
			}
		})
	}
}

// snapshotRows is a fingerprint of the rows the repair writes.
func (r *repairFixture) snapshotRows() string {
	r.t.Helper()
	var files, mappings []string
	var rows []struct{ ID, Location string }
	if err := r.db.Table("file").Select("id, COALESCE(location, '') AS location").Order("id").Find(&rows).Error; err != nil {
		r.t.Fatal(err)
	}
	for _, row := range rows {
		files = append(files, row.ID+"@"+row.Location)
	}
	var f2d []struct{ ID, FileID, DocumentID string }
	if err := r.db.Table("file2document").Select("id, COALESCE(file_id, '') AS file_id, COALESCE(document_id, '') AS document_id").Order("id").Find(&f2d).Error; err != nil {
		r.t.Fatal(err)
	}
	for _, row := range f2d {
		mappings = append(mappings, row.ID+":"+row.FileID+">"+row.DocumentID)
	}
	var docs []struct{ ID, Location string }
	if err := r.db.Table("document").Select("id, COALESCE(location, '') AS location").Order("id").Find(&docs).Error; err != nil {
		r.t.Fatal(err)
	}
	out := ""
	for _, part := range [][]string{files, mappings} {
		for _, s := range part {
			out += s + ";"
		}
		out += "|"
	}
	for _, d := range docs {
		out += d.ID + "@" + d.Location + ";"
	}
	return out
}

func equalStrings(a, b []string) bool {
	for i := range a {
		if a[i] != b[i] {
			return false
		}
	}
	return true
}

// P26 unmapped-file cells: an old row goes; a fresh row, a folder and a row
// of another source type stay.
func TestRepairLinkedFilesUnmappedFiles(t *testing.T) {
	r := newRepairFixture(t, "kb-a")
	r.file("old-file", "o.pdf", "o.pdf", "knowledgebase", 2000)
	r.file("fresh-file", "f.pdf", "f.pdf", "knowledgebase", time.Now().UnixMilli())
	r.file("skill-file", "s.pdf", "s.pdf", "skill_space", 2000)
	folder := &entity.File{ID: "kb-folder", ParentID: "root", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: "Dataset kb-a",
		Type: "folder", SourceType: string(entity.FileSourceKnowledgebase)}
	folder.CreateTime = ms(2000)
	if err := r.db.Create(folder).Error; err != nil {
		t.Fatal(err)
	}
	report := r.run(true)
	if len(report.Entries) != 1 || report.Entries[0].FileID != "old-file" || !report.Entries[0].Applied {
		t.Fatalf("entries = %+v, want only the old row", report.Entries)
	}
	for id, want := range map[string]int64{"old-file": 0, "fresh-file": 1, "skill-file": 1, "kb-folder": 1} {
		if got := r.fileRows(id); got != want {
			t.Fatalf("File %s rows = %d, want %d", id, got, want)
		}
	}
}

// P26 stale cells: rows or a destination object that changed after the
// snapshot make the pair stale; nothing is written for it.
func TestRepairLinkedFilesStaleWrites(t *testing.T) {
	t.Run("rows changed", func(t *testing.T) {
		r := newRepairFixture(t, "kb-a", "kb-b")
		r.legacy("link")
		r.put("kb-b", "a.pdf", "link bytes")
		snap, report, err := r.svc.documentSvc.planLinkedFileRepair(t.Context(), r.store, LinkedFileRepairOptions{})
		if err != nil {
			t.Fatal(err)
		}
		if err := r.db.Model(&entity.Document{}).Where("id = ?", "link").Update("location", "moved.pdf").Error; err != nil {
			t.Fatal(err)
		}
		r.guard.armed = true
		r.svc.documentSvc.applyLinkedFileRepair(t.Context(), r.store, snap, report, LinkedFileRepairOptions{Apply: true})
		if e := entryOf(t, report, RepairAdoptedUnverified, "link"); e.Result != RepairStale || e.Applied {
			t.Fatalf("entry %+v, want stale", e)
		}
		if r.fileOf("link").ID != "src-file" || r.nonFolderFiles() != 1 {
			t.Fatal("a stale pair was written")
		}
	})
	t.Run("destination object appeared", func(t *testing.T) {
		r := newRepairFixture(t, "kb-a", "kb-b")
		r.legacy("link")
		r.put("kb-a", "a.pdf", linkSourceBytes)
		snap, report, err := r.svc.documentSvc.planLinkedFileRepair(t.Context(), r.store, LinkedFileRepairOptions{})
		if err != nil {
			t.Fatal(err)
		}
		r.put("kb-b", "a.pdf", "late upload")
		r.guard.armed = true
		r.svc.documentSvc.applyLinkedFileRepair(t.Context(), r.store, snap, report, LinkedFileRepairOptions{Apply: true})
		if e := entryOf(t, report, RepairCopied, "link"); e.Result != RepairStale || e.Applied {
			t.Fatalf("entry %+v, want stale", e)
		}
		if r.read("kb-b", "a.pdf") != "late upload" || r.fileOf("link").ID != "src-file" {
			t.Fatal("the late object or the pair was changed")
		}
	})
}

// P27: a renamed dataset whose File sits under a folder with the old name:
// no dataset matches the folder, the create-time owner stands.
func TestRepairLinkedFilesRenamedDatasetIsSound(t *testing.T) {
	r := newRepairFixture(t, "kb-a")
	r.oldNameFolder()
	report := r.run(false)
	if e := entryOf(t, report, RepairSound, "src-doc"); e.FileID != "src-file" {
		t.Fatalf("entry %+v, want the owner pair sound", e)
	}
}

// P28: as P27, plus a dataset created after the File that reuses the old
// name and holds an object at the key: it is not the owner's dataset.
func TestRepairLinkedFilesIgnoresANewerDatasetOfTheFolderName(t *testing.T) {
	r := newRepairFixture(t, "kb-a", "kb-new")
	r.oldNameFolder()
	if err := r.db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-new").Update("name", "Old name").Error; err != nil {
		t.Fatal(err)
	}
	r.put("kb-new", "a.pdf", "new dataset bytes")
	report := r.run(true)
	entryOf(t, report, RepairSound, "src-doc")
	if r.store.copies.Load() != 0 {
		t.Fatalf("copies = %d, want none", r.store.copies.Load())
	}
}

// oldNameFolder writes the owner pair of kb-a under a folder named after the
// dataset's former name.
func (r *repairFixture) oldNameFolder() {
	r.t.Helper()
	folder := &entity.File{ID: "folder-src-file", ParentID: "root", TenantID: "tenant-1", CreatedBy: "tenant-1", Name: "Old name",
		Type: "folder", SourceType: string(entity.FileSourceKnowledgebase)}
	folder.CreateTime = ms(500)
	if err := r.db.Create(folder).Error; err != nil {
		r.t.Fatal(err)
	}
	if err := r.db.Model(&entity.Knowledgebase{}).Where("id = ?", "kb-a").Update("create_time", 100).Error; err != nil {
		r.t.Fatal(err)
	}
	r.doc("src-doc", "kb-a", "a.pdf", "a.pdf", 1000)
	r.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-doc")
	r.put("kb-a", "a.pdf", linkSourceBytes)
}

// P29: two legacy documents of one dataset name the same key from different
// sources, with no object there: both are colliding, each copied to its own
// fresh key.
func TestRepairLinkedFilesSplitsTwoDocumentsOfOneKey(t *testing.T) {
	r := newRepairFixture(t, "kb-a", "kb-c", "kb-b")
	r.doc("src-a", "kb-a", "a.pdf", "a.pdf", 1000)
	r.doc("src-c", "kb-c", "a.pdf", "a.pdf", 1000)
	r.doc("link-a", "kb-b", "a.pdf", "a.pdf", 3000)
	r.doc("link-c", "kb-b", "a(1).pdf", "a.pdf", 3000)
	r.file("file-a", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-a", "link-a")
	r.file("file-c", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-c", "link-c")
	r.put("kb-a", "a.pdf", "bytes of a")
	r.put("kb-c", "a.pdf", "bytes of c")
	report := r.run(true)
	keys := map[string]bool{}
	for doc, want := range map[string]string{"link-a": "bytes of a", "link-c": "bytes of c"} {
		e := entryOf(t, report, RepairColliding, doc)
		if !e.Applied || e.NewKey == "" || keys[e.NewKey] {
			t.Fatalf("entry %+v, want its own fresh key", e)
		}
		keys[e.NewKey] = true
		if got := r.read("kb-b", e.NewKey); got != want {
			t.Fatalf("%s reads %q, want %q", doc, got, want)
		}
	}
}

// A scoped run plans only pairs of the listed datasets, and no File or
// mapping without a dataset.
func TestRepairLinkedFilesScope(t *testing.T) {
	r := newRepairFixture(t, "kb-a", "kb-b", "kb-c")
	r.legacy("link")
	r.doc("link-c", "kb-c", "a.pdf", "a.pdf", 3000)
	insertTestFile2Document(t, "f2d-c", "src-file", "link-c")
	r.file("old-file", "o.pdf", "o.pdf", "knowledgebase", 2000)
	report := r.run(false, "kb-c")
	for _, e := range report.Entries {
		if e.Dataset != "kb-c" {
			t.Fatalf("scoped run planned %+v", e)
		}
	}
	entryOf(t, report, RepairSourceLost, "link-c")
}

// The state precedence of a non-owner pair.
func TestClassifyRepairPair(t *testing.T) {
	for _, test := range []struct {
		key   string
		facts pairFacts
		want  string
	}{
		{"k", pairFacts{undecided: true, named: true, object: true, source: true}, RepairOwnerUndecided},
		{"", pairFacts{undecided: true}, RepairOwnerUndecided},
		{"", pairFacts{named: true, object: true, source: true}, RepairRowsOnly},
		{"k", pairFacts{named: true, object: true, source: true, bytesEqual: true}, RepairColliding},
		{"k", pairFacts{named: true, object: true}, RepairCollidingSourceLost},
		{"k", pairFacts{object: true, source: true, bytesEqual: true}, RepairAdopted},
		{"k", pairFacts{object: true, source: true}, RepairAdoptedDiffers},
		{"k", pairFacts{object: true}, RepairAdoptedUnverified},
		{"k", pairFacts{source: true}, RepairCopied},
		{"k", pairFacts{}, RepairSourceLost},
	} {
		if got := classifyRepairPair(test.key, test.facts); got != test.want {
			t.Errorf("classifyRepairPair(%q, %+v) = %s, want %s", test.key, test.facts, got, test.want)
		}
	}
}

// planThenApply plans, lets change run against the planned rows, then
// applies the plan.
func (r *repairFixture) planThenApply(change func()) *LinkedFileRepairReport {
	r.t.Helper()
	snap, report, err := r.svc.documentSvc.planLinkedFileRepair(r.t.Context(), r.store, LinkedFileRepairOptions{})
	if err != nil {
		r.t.Fatal(err)
	}
	change()
	r.guard.armed = true
	defer func() { r.guard.armed = false }()
	r.svc.documentSvc.applyLinkedFileRepair(r.t.Context(), r.store, snap, report, LinkedFileRepairOptions{Apply: true})
	return report
}

// Guards that keep a planned write from acting on rows that changed after the
// plan: a File planned unmapped keeps its row while its mapping could not move;
// a document that reappears keeps its mapping; a mapping repointed meanwhile
// is not moved, and no new File id is reported for it.
func TestRepairLinkedFilesStaleGuards(t *testing.T) {
	t.Run("File planned unmapped keeps its row", func(t *testing.T) {
		r := newRepairFixture(t, "kb-b")
		r.doc("link", "kb-b", "a.pdf", "a.pdf", 3000)
		r.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "link")
		r.put("kb-b", "a.pdf", "link bytes")
		report := r.planThenApply(func() {
			if err := r.db.Model(&entity.Document{}).Where("id = ?", "link").Update("location", "moved.pdf").Error; err != nil {
				t.Fatal(err)
			}
		})
		if e := entryOf(t, report, RepairAdoptedUnverified, "link"); e.Result != RepairStale {
			t.Fatalf("pair %+v, want stale", e)
		}
		if e := entryOf(t, report, RepairUnmappedFile, "src-file"); e.Result != RepairStale {
			t.Fatalf("unmapped-file %+v, want stale", e)
		}
		if r.fileRows("src-file") != 1 || r.fileOf("link").ID != "src-file" {
			t.Fatal("the still-mapped File row was deleted")
		}
	})
	t.Run("missing document reappears", func(t *testing.T) {
		r := newRepairFixture(t, "kb-a")
		r.doc("src-doc", "kb-a", "a.pdf", "a.pdf", 1000)
		r.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-doc", "gone-doc")
		report := r.planThenApply(func() { r.doc("gone-doc", "kb-a", "g.pdf", "g.pdf", 1500) })
		if e := entryOf(t, report, RepairMissingDocument, "gone-doc"); e.Result != RepairStale {
			t.Fatalf("entry %+v, want stale", e)
		}
		if len(r.mappingsOfFile("src-file")) != 2 {
			t.Fatal("the mapping of the reappeared document was deleted")
		}
	})
	t.Run("mapping repointed", func(t *testing.T) {
		r := newRepairFixture(t, "kb-a", "kb-b")
		r.legacy("link")
		r.put("kb-b", "a.pdf", "link bytes")
		files := r.nonFolderFiles()
		report := r.planThenApply(func() {
			if err := r.db.Model(&entity.File2Document{}).Where("document_id = ?", "link").Update("file_id", "other-file").Error; err != nil {
				t.Fatal(err)
			}
		})
		e := entryOf(t, report, RepairAdoptedUnverified, "link")
		if e.Result != RepairStale || e.NewFile != "" {
			t.Fatalf("entry %+v, want stale without a new File id", e)
		}
		if r.nonFolderFiles() != files {
			t.Fatal("a File row was written for a stale pair")
		}
	})
}

// F2: a mapping whose file_id is NULL or empty names no File; both are
// repaired like a missing File.
func TestRepairLinkedFilesMappingWithoutFileID(t *testing.T) {
	for name, fileID := range map[string]*string{"null": nil, "empty": new(string)} {
		t.Run(name, func(t *testing.T) {
			r := newRepairFixture(t, "kb-b")
			r.doc("link", "kb-b", "a.pdf", "a.pdf", 3000)
			docID := "link"
			if err := r.db.Create(&entity.File2Document{ID: "dangling", FileID: fileID, DocumentID: &docID}).Error; err != nil {
				t.Fatal(err)
			}
			r.put("kb-b", "a.pdf", "link bytes")
			e := entryOf(t, r.run(true), RepairAdoptedUnverified, "link")
			if !e.Applied || e.NewFile == "" {
				t.Fatalf("entry %+v, want applied", e)
			}
			r.assertOwnRow("link", "kb-b")
		})
	}
}

// F3: each entry reaches OnEntry once it is written, before the next one is.
func TestRepairLinkedFilesStreamsEachWrittenEntry(t *testing.T) {
	r := newRepairFixture(t, "kb-a", "kb-c", "kb-b")
	r.doc("src-a", "kb-a", "a.pdf", "a.pdf", 1000)
	r.doc("src-c", "kb-c", "a.pdf", "a.pdf", 1000)
	r.doc("link-a", "kb-b", "a.pdf", "a.pdf", 3000)
	r.doc("link-c", "kb-b", "c.pdf", "a.pdf", 3000)
	r.file("file-a", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-a", "link-a")
	r.file("file-c", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-c", "link-c")
	r.put("kb-a", "a.pdf", "bytes of a")
	r.put("kb-c", "a.pdf", "bytes of c")
	var seen []string
	r.guard.armed = true
	report, err := r.svc.documentSvc.RepairLinkedFiles(t.Context(), LinkedFileRepairOptions{Apply: true, OnEntry: func(e LinkedFileRepairEntry) {
		if e.State != RepairColliding {
			return
		}
		if !e.Applied || r.docLocation(e.DocumentID) != e.NewKey {
			t.Errorf("entry %+v reached OnEntry before its write", e)
		}
		if len(seen) == 0 {
			other := map[string]string{"link-a": "link-c", "link-c": "link-a"}[e.DocumentID]
			if r.docLocation(other) != "a.pdf" {
				t.Errorf("the next pair was written before entry %s was handed on", e.DocumentID)
			}
		}
		seen = append(seen, e.DocumentID)
	}})
	r.guard.armed = false
	if err != nil {
		t.Fatal(err)
	}
	if len(seen) != 2 || report.Totals[RepairColliding] != 2 {
		t.Fatalf("streamed %v, totals %v", seen, report.Totals)
	}
}

// F4: apply refuses while an ingestion task is active or a task row is in
// progress (a visual-graph due marker aside); the dry run still reports.
func TestRepairLinkedFilesApplyRefusesWhileTasksRun(t *testing.T) {
	for _, test := range []struct {
		name   string
		setup  func(*repairFixture)
		refuse bool
	}{
		{name: "ingestion task running", refuse: true, setup: func(r *repairFixture) {
			insertTestIngestionTaskWithStatus(r.t, "it-1", "user-1", "link", "kb-b", "RUNNING")
		}},
		{name: "task row in progress", refuse: true, setup: func(r *repairFixture) {
			r.task("t-1", "", 0.5)
		}},
		{name: "visual-graph due marker and finished rows", setup: func(r *repairFixture) {
			r.task("t-vg", "visual_graph_due", 0.5)
			r.task("t-done", "", 1)
			r.task("t-failed", "", -1)
			insertTestIngestionTaskWithStatus(r.t, "it-2", "user-1", "link", "kb-b", "COMPLETED")
		}},
	} {
		t.Run(test.name, func(t *testing.T) {
			r := newRepairFixture(t, "kb-a", "kb-b")
			r.legacy("link")
			r.put("kb-b", "a.pdf", "link bytes")
			test.setup(r)
			if _, err := r.svc.documentSvc.RepairLinkedFiles(t.Context(), LinkedFileRepairOptions{}); err != nil {
				t.Fatalf("dry run: %v", err)
			}
			_, err := r.svc.documentSvc.RepairLinkedFiles(t.Context(), LinkedFileRepairOptions{Apply: true})
			if test.refuse {
				if err == nil || !strings.Contains(err.Error(), "apply refused") {
					t.Fatalf("apply: %v, want a refusal", err)
				}
				if r.fileOf("link").ID != "src-file" {
					t.Fatal("a refused apply wrote")
				}
				return
			}
			if err != nil {
				t.Fatalf("apply: %v", err)
			}
			r.assertOwnRow("link", "kb-b")
		})
	}
}

func (r *repairFixture) task(id, taskType string, progress float64) {
	r.t.Helper()
	if err := r.db.Create(&entity.Task{ID: id, DocID: "link", TaskType: taskType, Progress: progress}).Error; err != nil {
		r.t.Fatal(err)
	}
}

// F7: a File without a create time has an undecided owner; its pairs are
// report-only.
func TestRepairLinkedFilesFileWithoutCreateTime(t *testing.T) {
	r := newRepairFixture(t, "kb-a", "kb-b")
	r.legacy("link")
	r.put("kb-a", "a.pdf", linkSourceBytes)
	if err := r.db.Exec("UPDATE file SET create_time = NULL WHERE id = ?", "src-file").Error; err != nil {
		t.Fatal(err)
	}
	report := r.run(true)
	for _, id := range []string{"src-doc", "link"} {
		if e := entryOf(t, report, RepairOwnerUndecided, id); e.Applied || e.OwnerGone {
			t.Fatalf("entry %+v, want report-only owner-undecided", e)
		}
	}
	if len(r.mappingsOfFile("src-file")) != 2 {
		t.Fatal("pairs of an undecided File were moved")
	}
}

// F1 (iii): a scoped run plans no mapping whose document is missing.
func TestRepairLinkedFilesScopeSkipsMissingDocuments(t *testing.T) {
	r := newRepairFixture(t, "kb-a")
	r.doc("src-doc", "kb-a", "a.pdf", "a.pdf", 1000)
	r.file("src-file", "a.pdf", "a.pdf", "knowledgebase", 2000, "src-doc", "gone-doc")
	for _, e := range r.run(false, "kb-a").Entries {
		if e.State == RepairMissingDocument {
			t.Fatalf("scoped run planned %+v", e)
		}
	}
	entryOf(t, r.run(false), RepairMissingDocument, "gone-doc")
}
