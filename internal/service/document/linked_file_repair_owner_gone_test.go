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
	"strings"
	"testing"
	"time"

	"ragflow/internal/entity"
)

// ownerGoneCreated is the create time of the owner-gone fixtures' Files; the
// runs set Now relative to it (user delete keep design, R2-9).
var ownerGoneCreated = time.UnixMilli(1_700_000_000_000)

// pastAge is a clock past unmappedFileMinAge for the fixtures' Files.
var pastAge = ownerGoneCreated.Add(2 * unmappedFileMinAge)

// localFile inserts a LOCAL non-folder File in bucket parent at key, of the
// given tenant and creator, created at ownerGoneCreated.
func (r *repairFixture) localFile(id, parent, key, sourceType, tenant, creator string) {
	r.t.Helper()
	file := &entity.File{ID: id, ParentID: parent, TenantID: tenant, CreatedBy: creator, Name: key, Location: &key,
		SourceType: sourceType, Type: "pdf", Size: int64(len(linkSourceBytes))}
	file.CreateTime = ms(ownerGoneCreated.UnixMilli())
	if err := r.db.Create(file).Error; err != nil {
		r.t.Fatal(err)
	}
}

// liveTenant and liveUser write the owner rows a cell needs.
func (r *repairFixture) liveTenant(id string) {
	r.t.Helper()
	if err := r.db.Create(&entity.Tenant{ID: id}).Error; err != nil {
		r.t.Fatal(err)
	}
}

func (r *repairFixture) liveUser(id string) {
	r.t.Helper()
	if err := r.db.Create(&entity.User{ID: id, Nickname: id, Email: id + "@test.com"}).Error; err != nil {
		r.t.Fatal(err)
	}
}

// requireOwners asserts the precondition of a cell: whether the tenant row
// and the creator user row exist.
func (r *repairFixture) requireOwners(tenant string, tenantLive bool, user string, userLive bool) {
	r.t.Helper()
	var tenants, users int64
	if err := r.db.Model(&entity.Tenant{}).Where("id = ?", tenant).Count(&tenants).Error; err != nil {
		r.t.Fatal(err)
	}
	if err := r.db.Model(&entity.User{}).Where("id = ?", user).Count(&users).Error; err != nil {
		r.t.Fatal(err)
	}
	if (tenants == 1) != tenantLive || (users == 1) != userLive {
		r.t.Fatalf("precondition: tenant %s rows = %d (live %v), user %s rows = %d (live %v)", tenant, tenants, tenantLive, user, users, userLive)
	}
}

// repair runs the repair with the guard armed, allowing the named removals.
func (r *repairFixture) repair(opts LinkedFileRepairOptions, allow ...string) *LinkedFileRepairReport {
	r.t.Helper()
	r.guard.allow = map[string]bool{}
	for _, name := range allow {
		r.guard.allow[name] = true
	}
	r.guard.armed = true
	defer func() { r.guard.armed, r.guard.allow = false, nil }()
	report, err := r.svc.documentSvc.RepairLinkedFiles(r.t.Context(), opts)
	if err != nil {
		r.t.Fatal(err)
	}
	return report
}

func (r *repairFixture) ownerGoneEntries(report *LinkedFileRepairReport) []LinkedFileRepairEntry {
	var out []LinkedFileRepairEntry
	for _, e := range report.Entries {
		if e.State == RepairOwnerGone {
			out = append(out, e)
		}
	}
	return out
}

// ownerGoneF writes the state a user delete leaves for fixture X's F after
// user-2's D2 is gone: F (gone-tenant, gone-user) at P/f.pdf with its object,
// no folder row P, and no mapping.
func (r *repairFixture) ownerGoneF() {
	r.t.Helper()
	r.localFile("F", "P", "f.pdf", "", "gone-tenant", "gone-user")
	r.put("P", "f.pdf", linkSourceBytes)
	r.requireOwners("gone-tenant", false, "gone-user", false)
}

// K13: user-2 deletes D2, the last document mapping the kept F of a deleted
// user; the repair reports owner-gone, apply removes P/f.pdf, F's row and the
// empty bucket P, and a second run finds nothing.
func TestRepairLinkedFilesReleasesAnOwnerGoneFile(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	insertUserTenantForAccessCheck(t, "user-1", "tenant-1")
	r.doc("D2", "kb-2", "f.pdf", "f.pdf", ownerGoneCreated.UnixMilli())
	r.localFile("F", "P", "f.pdf", "", "gone-tenant", "gone-user")
	insertTestFile2Document(t, "m-F-D2", "F", "D2")
	r.put("P", "f.pdf", linkSourceBytes)
	r.requireOwners("gone-tenant", false, "gone-user", false)
	deleted, err := r.svc.documentSvc.DeleteDocuments(documentTestContext(t.Context()), []string{"D2"}, false, "kb-2")
	if err != nil || deleted != 1 {
		t.Fatalf("DeleteDocuments = %d, %v; want D2 deleted", deleted, err)
	}
	if r.fileRows("F") != 1 || !r.store.ObjExist(t.Context(), "P", "f.pdf") {
		t.Fatal("precondition: document delete removed the LOCAL File or its object")
	}

	dry := r.repair(LinkedFileRepairOptions{Now: pastAge})
	if got := r.ownerGoneEntries(dry); len(dry.Entries) != 1 || len(got) != 1 || got[0].FileID != "F" || got[0].Bucket != "P" || got[0].Key != "f.pdf" {
		t.Fatalf("dry run entries = %+v, want one owner-gone entry for F at P/f.pdf", dry.Entries)
	}
	if r.fileRows("F") != 1 || !r.store.ObjExist(t.Context(), "P", "f.pdf") {
		t.Fatal("the dry run wrote")
	}

	applied := r.repair(LinkedFileRepairOptions{Apply: true, Now: pastAge}, "P/f.pdf", "P")
	if e := entryOf(t, applied, RepairOwnerGone, "F"); !e.Applied || e.Result != "" || e.Note != "" {
		t.Fatalf("applied entry = %+v, want applied without a note", e)
	}
	if r.store.ObjExist(t.Context(), "P", "f.pdf") {
		t.Fatal("P/f.pdf is still there")
	}
	if r.fileRows("F") != 0 {
		t.Fatal("F's row is still there")
	}
	if r.store.BucketExists(t.Context(), "P") {
		t.Fatal("the empty bucket P is still there")
	}

	if again := r.repair(LinkedFileRepairOptions{Now: pastAge}); len(again.Entries) != 0 {
		t.Fatalf("second dry run entries = %+v, want none", again.Entries)
	}
}

// K14, K15, K21: an unmapped old LOCAL File with a live tenant or a live
// creator is not owner-gone.
func TestRepairLinkedFilesKeepsALocalFileWithALiveOwner(t *testing.T) {
	for _, cell := range []struct {
		name                 string
		tenantLive, userLive bool
	}{
		{"K14 tenant and creator live", true, true},
		{"K15 tenant gone, creator live", false, true},
		{"K21 tenant live, creator gone", true, false},
	} {
		t.Run(cell.name, func(t *testing.T) {
			r := newRepairFixture(t, "kb-2")
			if cell.tenantLive {
				r.liveTenant("t-x")
			}
			if cell.userLive {
				r.liveUser("u-x")
			}
			r.localFile("X", "P", "x.pdf", "", "t-x", "u-x")
			r.put("P", "x.pdf", linkSourceBytes)
			r.requireOwners("t-x", cell.tenantLive, "u-x", cell.userLive)
			report := r.repair(LinkedFileRepairOptions{Apply: true, Now: pastAge})
			if len(report.Entries) != 0 {
				t.Fatalf("entries = %+v, want none", report.Entries)
			}
			if r.fileRows("X") != 1 || !r.store.ObjExist(t.Context(), "P", "x.pdf") {
				t.Fatal("the File or its object was removed")
			}
		})
	}
}

// K16: an owner-gone candidate younger than unmappedFileMinAge is left
// alone.
func TestRepairLinkedFilesKeepsAYoungOwnerGoneFile(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	r.ownerGoneF()
	report := r.repair(LinkedFileRepairOptions{Apply: true, Now: ownerGoneCreated.Add(unmappedFileMinAge / 2)})
	if len(report.Entries) != 0 {
		t.Fatalf("entries = %+v, want none", report.Entries)
	}
	if r.fileRows("F") != 1 || !r.store.ObjExist(t.Context(), "P", "f.pdf") {
		t.Fatal("the young File or its object was removed")
	}
}

// K17: an old unmapped knowledgebase row whose tenant and creator are gone is
// unmapped-file only, not also owner-gone.
func TestRepairLinkedFilesReportsAnOwnerlessDatasetFileOnce(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	r.localFile("H2", "kb-folder", "h2.pdf", string(entity.FileSourceKnowledgebase), "gone-tenant", "gone-user")
	r.requireOwners("gone-tenant", false, "gone-user", false)
	report := r.repair(LinkedFileRepairOptions{Now: pastAge})
	if len(report.Entries) != 1 || report.Entries[0].State != RepairUnmappedFile || report.Entries[0].FileID != "H2" {
		t.Fatalf("entries = %+v, want one unmapped-file entry for H2", report.Entries)
	}
}

// K18: an owner-gone File whose object is already missing loses its row; the
// entry notes the missing object and is no error.
func TestRepairLinkedFilesReleasesAnOwnerGoneFileWithoutItsObject(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	r.localFile("F", "P", "f.pdf", "", "gone-tenant", "gone-user")
	r.requireOwners("gone-tenant", false, "gone-user", false)
	report := r.repair(LinkedFileRepairOptions{Apply: true, Now: pastAge}, "P")
	e := entryOf(t, report, RepairOwnerGone, "F")
	if !e.Applied || e.Result != "" || !strings.Contains(e.Note, "object already missing") {
		t.Fatalf("entry = %+v, want applied with the missing object noted", e)
	}
	if report.Totals["error"] != 0 {
		t.Fatalf("totals = %v, want no error", report.Totals)
	}
	if r.fileRows("F") != 0 {
		t.Fatal("F's row is still there")
	}
}

// K19: a scoped run does not evaluate owner-gone.
func TestRepairLinkedFilesScopedRunSkipsOwnerGone(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	r.ownerGoneF()
	report := r.repair(LinkedFileRepairOptions{Apply: true, Now: pastAge, Datasets: []string{"kb-2"}})
	if len(report.Entries) != 0 {
		t.Fatalf("entries = %+v, want none in a scoped run", report.Entries)
	}
	if r.fileRows("F") != 1 || !r.store.ObjExist(t.Context(), "P", "f.pdf") {
		t.Fatal("a scoped run released the File")
	}
}

// K22: another File row still under P keeps the bucket: the object and the
// row go, RemoveEmptyBucket(P) is not called.
func TestRepairLinkedFilesKeepsTheBucketOfAFolderStillNamed(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	r.ownerGoneF()
	r.localFile("other", "P", "o.pdf", "", "tenant-1", "user-1")
	r.requireOwners("tenant-1", false, "user-1", true) // insertTestKB writes user-1, not tenant-1's row
	report := r.repair(LinkedFileRepairOptions{Apply: true, Now: pastAge}, "P/f.pdf")
	if e := entryOf(t, report, RepairOwnerGone, "F"); !e.Applied || e.Result != "" {
		t.Fatalf("entry = %+v, want applied", e)
	}
	if len(r.ownerGoneEntries(report)) != 1 {
		t.Fatalf("entries = %+v, want only F owner-gone", report.Entries)
	}
	if r.store.ObjExist(t.Context(), "P", "f.pdf") || r.fileRows("F") != 0 {
		t.Fatal("F's object or row is still there")
	}
	if len(r.guard.emptyBuckets) != 0 {
		t.Fatalf("empty-bucket removals = %v, want none", r.guard.emptyBuckets)
	}
}

// K22b: a surviving folder row with id P, and no File under it, keeps the
// bucket: RemoveEmptyBucket(P) is not called.
func TestRepairLinkedFilesKeepsTheBucketOfALiveFolderRow(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	r.ownerGoneF()
	folder := &entity.File{ID: "P", ParentID: "root", TenantID: "tenant-1", CreatedBy: "user-1", Name: "P", Type: "folder"}
	folder.CreateTime = ms(ownerGoneCreated.UnixMilli())
	if err := r.db.Create(folder).Error; err != nil {
		t.Fatal(err)
	}
	report := r.repair(LinkedFileRepairOptions{Apply: true, Now: pastAge}, "P/f.pdf")
	if e := entryOf(t, report, RepairOwnerGone, "F"); !e.Applied || e.Result != "" {
		t.Fatalf("entry = %+v, want applied", e)
	}
	if r.store.ObjExist(t.Context(), "P", "f.pdf") || r.fileRows("F") != 0 {
		t.Fatal("F's object or row is still there")
	}
	if len(r.guard.emptyBuckets) != 0 {
		t.Fatalf("empty-bucket removals = %v, want none", r.guard.emptyBuckets)
	}
}

// K23: an owner-gone File whose object another, mapped File row names (a
// commit's content-addressed key) loses its row; the object stays and the
// entry notes it.
func TestRepairLinkedFilesKeepsAnObjectAnotherFileNames(t *testing.T) {
	r := newRepairFixture(t, "kb-2")
	r.ownerGoneF()
	r.doc("D", "kb-2", "f.pdf", "f.pdf", ownerGoneCreated.UnixMilli())
	r.localFile("G", "P", "f.pdf", "", "tenant-1", "user-1")
	insertTestFile2Document(t, "m-G-D", "G", "D")
	report := r.repair(LinkedFileRepairOptions{Apply: true, Now: pastAge})
	e := entryOf(t, report, RepairOwnerGone, "F")
	if !e.Applied || e.Result != "" || e.Note != "object shared with file G; kept" {
		t.Fatalf("entry = %+v, want applied with the shared object noted", e)
	}
	if r.fileRows("F") != 0 {
		t.Fatal("F's row is still there")
	}
	if !r.store.ObjExist(t.Context(), "P", "f.pdf") {
		t.Fatal("the object G names was removed")
	}
}
