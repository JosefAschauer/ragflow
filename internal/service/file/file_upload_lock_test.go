package file

import (
	"errors"
	"mime/multipart"
	"testing"

	"ragflow/internal/dao"
	"ragflow/internal/entity"

	"gorm.io/gorm"
)

// Pins of upload and folder create under the parent lock, RC-153 unit 3 U8
// (docs/develop/audits/rc153_items13_20261116/design.md §6 U8, §7 "U8").
// Uploads go into F = folder-o on the move fixture, as the owner.

func (f *moveFixture) upload(t *testing.T, folderID, name, data string) ([]map[string]interface{}, error) {
	t.Helper()
	fh := makeUploadInfoHeader(t, name, []byte(data))
	// The multipart parser keeps only the base name; a path upload (a folder
	// drop) carries its directories in Filename.
	fh.Filename = name
	return f.files.UploadFile(guardCtx(t, guardOwner), folderID, []*multipart.FileHeader{fh}, 1<<20)
}

func (f *moveFixture) uploadedRow(t *testing.T, result []map[string]interface{}) entity.File {
	t.Helper()
	if len(result) != 1 {
		t.Fatalf("upload result %v, want one File", result)
	}
	return f.loadFile(t, result[0]["id"].(string))
}

// UP1: the key an upload chooses is free of objects and of File rows of the
// folder; the bytes another row or object holds stay.
func TestUpload_UP1_KeyAvoidsObjectsAndRows(t *testing.T) {
	t.Run("an object at the key", func(t *testing.T) {
		f := newMoveFixture(t)
		f.putObject(t, guardFO, "up.txt", "existing bytes")
		result, err := f.upload(t, guardFO, "up.txt", "new bytes")
		if err != nil {
			t.Fatal(err)
		}
		row := f.uploadedRow(t, result)
		if guardLocation(row.Location) == "up.txt" {
			t.Fatal("upload took the key of an existing object")
		}
		if data, _ := f.objectBytes(t, guardFO, "up.txt"); data != "existing bytes" {
			t.Fatalf("existing object overwritten: %q", data)
		}
	})
	t.Run("a File row naming the key, no object", func(t *testing.T) {
		f := newMoveFixture(t)
		row := guardFile("names-up", guardFO, guardTenant, guardOwner, "other.txt", "txt", string(entity.FileSourceLocal))
		key := "up.txt"
		row.Location = &key
		if err := f.db.Create(&row).Error; err != nil {
			t.Fatal(err)
		}
		result, err := f.upload(t, guardFO, "up.txt", "new bytes")
		if err != nil {
			t.Fatal(err)
		}
		uploaded := f.uploadedRow(t, result)
		if guardLocation(uploaded.Location) == key {
			t.Fatal("upload took a key another File row names")
		}
		if got := f.readThroughFile(t, uploaded.ID); got != "new bytes" {
			t.Fatalf("upload reads %q", got)
		}
	})
}

// UP2: the row insert fails after the Put: the upload's own object goes.
// UP2b: a File row naming that key appears before the rollback: it stays.
func TestUpload_UP2_FailedInsertReleasesItsObject(t *testing.T) {
	for _, named := range []bool{false, true} {
		name := "UP2 unnamed"
		if named {
			name = "UP2b named by another row"
		}
		t.Run(name, func(t *testing.T) {
			f := newMoveFixture(t)
			injected := errors.New("injected insert failure")
			if err := f.db.Callback().Create().Before("gorm:create").Register("test:fail-file-insert", func(tx *gorm.DB) {
				if tx.Statement.Table == "file" {
					_ = tx.AddError(injected)
				}
			}); err != nil {
				t.Fatal(err)
			}
			if named {
				uploadRollbackSeam = func(bucket, key string) {
					if err := f.db.Callback().Create().Remove("test:fail-file-insert"); err != nil {
						t.Fatal(err)
					}
					row := guardFile("names-key", bucket, guardTenant, guardOwner, "other.txt", "txt", string(entity.FileSourceLocal))
					row.Location = &key
					if err := f.db.Create(&row).Error; err != nil {
						t.Fatal(err)
					}
				}
				t.Cleanup(func() { uploadRollbackSeam = nil })
			}
			if _, err := f.upload(t, guardFO, "up.txt", "new bytes"); !errors.Is(err, injected) {
				t.Fatalf("upload err %v, want the injected failure", err)
			}
			_, present := f.objectBytes(t, guardFO, "up.txt")
			if present != named {
				t.Fatalf("object present %v, want %v", present, named)
			}
			var rows int64
			if err := f.db.Model(&entity.File{}).Where("name = ?", "up.txt").Count(&rows).Error; err != nil || rows != 0 {
				t.Fatalf("rows named up.txt: %d, %v", rows, err)
			}
		})
	}
}

// UP4: the parent folder is deleted after the unlocked check: upload and
// folder create answer parent-gone and write nothing.
func TestUpload_UP4_ParentGoneUnderTheLock(t *testing.T) {
	deleteG := func(f *moveFixture) func() {
		return func() {
			if err := f.db.Where("id = ?", bucketG).Delete(&entity.File{}).Error; err != nil {
				t.Fatal(err)
			}
		}
	}
	t.Run("upload", func(t *testing.T) {
		f := newMoveFixture(t)
		parentPrecheckSeam = deleteG(f)
		t.Cleanup(func() { parentPrecheckSeam = nil })
		f.mover.puts = 0
		if _, err := f.upload(t, bucketG, "up.txt", "new bytes"); !errors.Is(err, dao.ErrParentFolderGone) {
			t.Fatalf("upload err %v, want ErrParentFolderGone", err)
		}
		if f.mover.puts != 0 {
			t.Fatalf("puts %d, want none", f.mover.puts)
		}
		var rows int64
		if err := f.db.Model(&entity.File{}).Where("parent_id = ?", bucketG).Count(&rows).Error; err != nil || rows != 0 {
			t.Fatalf("rows under the deleted folder: %d, %v", rows, err)
		}
	})
	t.Run("upload into a new subfolder", func(t *testing.T) {
		f := newMoveFixture(t)
		parentPrecheckSeam = deleteG(f)
		t.Cleanup(func() { parentPrecheckSeam = nil })
		if _, err := f.upload(t, bucketG, "top/sub/up.txt", "new bytes"); !errors.Is(err, dao.ErrParentFolderGone) {
			t.Fatalf("upload err %v, want ErrParentFolderGone", err)
		}
		var rows int64
		if err := f.db.Model(&entity.File{}).Where("parent_id = ?", bucketG).Count(&rows).Error; err != nil || rows != 0 {
			t.Fatalf("rows under the deleted folder: %d, %v", rows, err)
		}
	})
	t.Run("folder create", func(t *testing.T) {
		f := newMoveFixture(t)
		parentPrecheckSeam = deleteG(f)
		t.Cleanup(func() { parentPrecheckSeam = nil })
		if _, err := f.files.CreateFolder(guardCtx(t, guardOwner), "new", bucketG, FileTypeFolder); !errors.Is(err, dao.ErrParentFolderGone) {
			t.Fatalf("create folder err %v, want ErrParentFolderGone", err)
		}
		var rows int64
		if err := f.db.Model(&entity.File{}).Where("parent_id = ?", bucketG).Count(&rows).Error; err != nil || rows != 0 {
			t.Fatalf("rows under the deleted folder: %d, %v", rows, err)
		}
	})
}
