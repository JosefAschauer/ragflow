package admin

import (
	"context"
	"errors"
	"slices"
	"strings"
	"testing"

	mysqldriver "github.com/go-sql-driver/mysql"
	"gorm.io/gorm"
)

// Pins of user delete under the object-lifetime rule, RC-153 unit 3 U6
// (docs/develop/audits/rc153_items13_20261116/design.md §6 U6, §7 "U6"):
// rows first, then the release of the pairs the row transaction deleted
// (Files and both sides of items). Fixture: the keep fixture (user-1 owns
// tenant t1 with folder P; F, G LOCAL in P; user-2's D2 maps F).

const (
	udHash  = "1111111111111111111111111111111111111111111111111111111111111111"
	udHash2 = "2222222222222222222222222222222222222222222222222222222222222222"
)

func (k *keepFixture) commitRow(id, folder, author string) {
	k.t.Helper()
	k.exec("INSERT INTO file_commit (id, folder_id, author_id, message) VALUES (?, ?, ?, ?)", id, folder, author, "m")
}

func (k *keepFixture) item(id, commit, file, newBucket, newHash, oldBucket, oldHash string) {
	k.t.Helper()
	nullable := func(s string) any {
		if s == "" {
			return nil
		}
		return s
	}
	k.exec("INSERT INTO file_commit_item (id, commit_id, file_id, operation, new_bucket, new_hash, old_bucket, old_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
		id, commit, file, "modify", nullable(newBucket), nullable(newHash), nullable(oldBucket), nullable(oldHash))
}

// UD1, UD2: another author's surviving item names user-1's object, by its new
// side or its old side: the object stays.
func TestDeleteUserKeepsAnObjectAnotherAuthorsHistoryNames(t *testing.T) {
	for _, side := range []string{"new", "old"} {
		t.Run(side, func(t *testing.T) {
			k := newKeepFixture(t)
			k.exec("UPDATE file SET location = ? WHERE id = ?", ".objects/"+udHash, "G")
			k.commitRow("c-other", "folder-of-user-2", "user-2")
			if side == "new" {
				k.item("i-other", "c-other", "x", "P", udHash, "", "")
			} else {
				k.item("i-other", "c-other", "x", "", "", "P", udHash)
			}
			k.mustDelete()
			if k.fileRow("G") != 0 || k.removed("P/.objects/"+udHash) {
				t.Fatalf("G rows = %d, removed = %v; want G's row gone and its object kept", k.fileRow("G"), k.store.files)
			}
		})
	}
}

// UD3: the only namers are the user's File and the user's own commit item,
// both removed: the object goes.
func TestDeleteUserReleasesAnObjectOnlyItsRowsNamed(t *testing.T) {
	k := newKeepFixture(t)
	k.exec("UPDATE file SET location = ? WHERE id = ?", ".objects/"+udHash, "G")
	k.commitRow("c-own", "folder-of-user-2", "user-1")
	k.item("i-own", "c-own", "G", "P", udHash, "", "")
	k.mustDelete()
	if !k.removed("P/.objects/" + udHash) {
		t.Fatalf("removed = %v, want G's object released", k.store.files)
	}
}

// UD4: the history of the user's own folder Q names objects no File names,
// on both sides: they go, and Q's bucket goes.
func TestDeleteUserReleasesTheHistoryObjectsOfItsFolders(t *testing.T) {
	k := newKeepFixture(t)
	k.exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, type) VALUES (?, ?, ?, ?, ?, ?)", "Q", "root-1", "t1", "user-1", "Q", "folder")
	k.commitRow("c-q", "Q", "user-2")
	k.item("i-q", "c-q", "gone", "Q", udHash, "Q", udHash2)
	k.mustDelete()
	if !k.removed("Q/.objects/"+udHash) || !k.removed("Q/.objects/"+udHash2) {
		t.Fatalf("removed = %v, want both sides of Q's history released", k.store.files)
	}
	if !slices.Contains(k.store.emptyBuckets, "Q") {
		t.Fatalf("empty-bucket removals = %v, want Q", k.store.emptyBuckets)
	}
}

// UD5: another tenant's File in another folder with the same content key is
// not touched (two buckets never share).
func TestDeleteUserLeavesTheSameKeyInAnotherBucket(t *testing.T) {
	k := newKeepFixture(t)
	k.exec("UPDATE file SET location = ? WHERE id = ?", ".objects/"+udHash, "G")
	k.exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, location, type) VALUES (?, ?, ?, ?, ?, ?, ?)",
		"Y", "B", "t2", "user-2", "y.pdf", ".objects/"+udHash, "pdf")
	k.mustDelete()
	if k.removed("B/.objects/"+udHash) || !k.removed("P/.objects/"+udHash) {
		t.Fatalf("removed = %v, want only P's object", k.store.files)
	}
}

// UD6 (review F2): the row transaction fails on every attempt (a lock
// conflict each time): no File object is removed.
func TestDeleteUserRemovesNoFileObjectWhenTheRowsStay(t *testing.T) {
	k := newKeepFixture(t)
	if err := k.db.Callback().Delete().Before("gorm:delete").Register("test:fail-file-delete", func(tx *gorm.DB) {
		if tx.Statement.Table == "file" {
			_ = tx.AddError(&mysqldriver.MySQLError{Number: 1213, Message: "injected deadlock"})
		}
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := k.deleteUser(); err == nil {
		t.Fatal("DeleteUser succeeded, want the row transaction's error")
	}
	for _, object := range k.store.files {
		if strings.HasPrefix(object, "P/") {
			t.Fatalf("removed = %v, want no File object removed", k.store.files)
		}
	}
	if k.fileRow("G") != 1 {
		t.Fatal("G's row went")
	}
}

// failingRemoveStorage refuses the removal of one object.
type failingRemoveStorage struct {
	*deletionStorage
	fail string
}

func (s *failingRemoveStorage) Remove(ctx context.Context, bucket, name string, tenantID ...string) error {
	if bucket+"/"+name == s.fail {
		return errors.New("injected remove failure")
	}
	return s.deletionStorage.Remove(ctx, bucket, name, tenantID...)
}

// UD7: rows gone, one release fails: the delete reports the retained object
// and releases the others.
func TestDeleteUserReportsARetainedObject(t *testing.T) {
	k := newKeepFixture(t)
	k.exec("INSERT INTO file (id, parent_id, tenant_id, created_by, name, location, type) VALUES (?, ?, ?, ?, ?, ?, ?)",
		"H", "P", "t1", "user-1", "h.pdf", "h.pdf", "pdf")
	service := NewService()
	service.deleteEngine = &deletionEngine{}
	service.deleteStorage = &failingRemoveStorage{deletionStorage: k.store, fail: "P/g.pdf"}
	result, err := service.DeleteUser(k.t.Context(), "user@example.com")
	if err != nil {
		t.Fatalf("DeleteUser: %v", err)
	}
	if k.fileRow("G") != 0 || k.removed("P/g.pdf") || !k.removed("P/h.pdf") {
		t.Fatalf("G rows = %d, removed = %v; want G's row gone, its object kept, H's object released", k.fileRow("G"), k.store.files)
	}
	if !slices.ContainsFunc(result.DeletedDetails, func(line string) bool { return strings.Contains(line, "kept after a failed release") }) {
		t.Fatalf("details %v, want the retained object reported", result.DeletedDetails)
	}
}
