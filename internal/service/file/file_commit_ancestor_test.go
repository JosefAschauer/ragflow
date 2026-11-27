package file

import (
	"testing"

	"ragflow/internal/entity"
	"ragflow/internal/permission"
)

// Pins of RC-193 (G2a): every row between a commit target and the commit
// folder is a folder of the commit folder's tenant. This is the fork's cell
// P-T12 with the outcome flipped: a tenant-t file under another tenant's
// folder inside the commit folder was accepted and is denied.
//
// Every target is a LOCAL file of guardTenant that O created, so G2-G5 pass
// and a refusal comes from the ancestors alone (each refusing cell asserts
// that precondition with requireUpdate).

// ancestorFolder is a folder row O created.
func ancestorFolder(id, parentID, tenantID, sourceType string) entity.File {
	return guardFile(id, parentID, tenantID, guardOwner, id, FileTypeFolder, sourceType)
}

// ancestorTarget is a LOCAL file of guardTenant that O created.
func ancestorTarget(id, parentID string) entity.File {
	return guardFile(id, parentID, guardTenant, guardOwner, id+".txt", "txt", string(entity.FileSourceLocal))
}

func (f *commitGuardFixture) seedFiles(t *testing.T, rows ...entity.File) {
	t.Helper()
	for i := range rows {
		if err := f.db.Create(&rows[i]).Error; err != nil {
			t.Fatalf("seed file %s: %v", rows[i].ID, err)
		}
	}
}

type ancestorCell struct {
	name   string
	rows   []entity.File
	folder string // commit folder; guardFO when empty
	target string
	denied bool
}

// ancestorCells is the shape table: chain shape x the row that breaks it.
func ancestorCells() []ancestorCell {
	local := string(entity.FileSourceLocal)
	chain := func(top, middle, bottom entity.File) []entity.File {
		return []entity.File{top, middle, bottom, ancestorTarget("a-deep", "a3")}
	}
	own := func(id, parentID string) entity.File { return ancestorFolder(id, parentID, guardTenant, local) }
	foreign := func(id, parentID string) entity.File { return ancestorFolder(id, parentID, guardForeignTenant, local) }
	notFolder := func(id, parentID string) entity.File {
		return guardFile(id, parentID, guardTenant, guardOwner, id, "txt", local)
	}
	return []ancestorCell{
		// A1: no row between target and commit folder.
		{name: "A1 target directly under the commit folder", target: "fo"},
		// A2: one folder of the tenant between them (also P21).
		{name: "A2 same-tenant folder between", target: "fo-nested"},
		// A3: three folders of the tenant between them.
		{name: "A3 deep same-tenant chain", rows: chain(own("a1", guardFO), own("a2", "a1"), own("a3", "a2")), target: "a-deep"},
		// A4: the fork's P-T12, flipped.
		{name: "A4 foreign-tenant folder between", rows: []entity.File{foreign("x1", guardFO), ancestorTarget("a-under-x", "x1")}, target: "a-under-x", denied: true},
		// A5-A7: the foreign folder at each level of a deep chain.
		{name: "A5 deep chain, foreign folder next to the commit folder", rows: chain(foreign("a1", guardFO), own("a2", "a1"), own("a3", "a2")), target: "a-deep", denied: true},
		{name: "A6 deep chain, foreign folder in the middle", rows: chain(own("a1", guardFO), foreign("a2", "a1"), own("a3", "a2")), target: "a-deep", denied: true},
		{name: "A7 deep chain, foreign folder as the target's parent", rows: chain(own("a1", guardFO), own("a2", "a1"), foreign("a3", "a2")), target: "a-deep", denied: true},
		// A8-A9: a row between them that is not a folder.
		{name: "A8 non-folder row between", rows: []entity.File{notFolder("n1", guardFO), ancestorTarget("a-under-n", "n1")}, target: "a-under-n", denied: true},
		{name: "A9 deep chain, non-folder row in the middle", rows: chain(own("a1", guardFO), notFolder("a2", "a1"), own("a3", "a2")), target: "a-deep", denied: true},
		// A10: the rule ends at the commit folder; a foreign folder above it
		// is not judged.
		{name: "A10 foreign-tenant folder above the commit folder", rows: []entity.File{foreign("x-above", guardFO), own("c-below", "x-above"), ancestorTarget("a-in-c", "c-below")}, folder: "c-below", target: "a-in-c"},
		// A11-A13: the source of a row between them is not judged.
		{name: "A11 skill_space folder between", rows: []entity.File{ancestorFolder("s1", guardFO, guardTenant, "skill_space"), ancestorTarget("a-under-s", "s1")}, target: "a-under-s"},
		{name: "A12 system folder between", rows: []entity.File{ancestorFolder("s1", guardFO, guardTenant, "system"), ancestorTarget("a-under-s", "s1")}, target: "a-under-s"},
		{name: "A13 knowledgebase folder between", rows: []entity.File{ancestorFolder("s1", guardFO, guardTenant, string(entity.FileSourceKnowledgebase)), ancestorTarget("a-under-s", "s1")}, target: "a-under-s"},
	}
}

// runAncestorCells runs every cell for add, modify and rename on a fixture of
// its own.
func runAncestorCells(t *testing.T, newFixture func(t *testing.T, cell int) *commitGuardFixture) {
	for i, cell := range ancestorCells() {
		folder := cell.folder
		if folder == "" {
			folder = guardFO
		}
		t.Run(cell.name, func(t *testing.T) {
			f := newFixture(t, i)
			f.seedFiles(t, cell.rows...)
			f.requireUpdate(t, guardOwner, permission.ResourceKindFolder, folder)
			f.requireUpdate(t, guardOwner, permission.ResourceKindFile, cell.target)
			changes := []entity.FileChange{guardAdd(cell.target), guardModify(cell.target), guardRename(cell.target, "renamed-"+cell.target+".txt")}
			for _, change := range changes {
				before := f.snapshot(t)
				commit, err := f.commit(t, guardOwner, folder, change)
				if cell.denied {
					f.assertRefused(t, before, err, permission.ErrPermissionDenied)
					continue
				}
				if err != nil {
					t.Fatalf("%s: %v", change.Operation, err)
				}
				if change.Operation == "rename" {
					f.assertRenamed(t, commit, cell.target, change.NewName)
				} else {
					f.assertModified(t, commit, change, before.puts)
				}
			}
		})
	}
}

// P24: the shape table on SQLite.
func TestCommitAuthz_P24_AncestorsUpToCommitFolder(t *testing.T) {
	runAncestorCells(t, func(t *testing.T, _ int) *commitGuardFixture { return newCommitGuardFixture(t) })
}

// P25: a target under a foreign folder refuses the whole commit before the
// first object write, also behind a valid change.
func TestCommitAuthz_P25_AncestorRefusalBeforeObjectWrites(t *testing.T) {
	f := newCommitGuardFixture(t)
	f.seedFiles(t, ancestorFolder("x1", guardFO, guardForeignTenant, ""), ancestorTarget("a-under-x", "x1"))
	f.requireUpdate(t, guardOwner, permission.ResourceKindFile, "a-under-x")
	before := f.snapshot(t)
	_, err := f.commit(t, guardOwner, guardFO, guardAdd("fo"), guardModify("a-under-x"))
	f.assertRefused(t, before, err, permission.ErrPermissionDenied)
}

// P26: a row between target and commit folder that the same commit names as a
// delete ID is judged like any other. "d1" is live and in the folder's tree
// state, so the walk gets its row from the delete set and loads it no second
// time. A folder of the tenant passes the ancestor rule and the commit is
// refused for the live delete, as before; a foreign folder is denied.
func TestCommitAuthz_P26_AncestorNamedAsDeleteID(t *testing.T) {
	const tree = `{"d1":{"hash":"hd","location":".objects/hd","name":"d1","size":3,"status":"1","parent_id":"folder-o"}}`
	for _, tc := range []struct {
		name   string
		tenant string
		want   error
	}{
		{"folder of the tenant", guardTenant, ErrDeleteLiveFile},
		{"foreign folder", guardForeignTenant, permission.ErrPermissionDenied},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := newCommitGuardFixture(t)
			f.seedFiles(t, ancestorFolder("d1", guardFO, tc.tenant, ""), ancestorTarget("a-under-d", "d1"))
			f.seedCommit(t, "seed-d1", guardFO, tree)
			f.requireUpdate(t, guardOwner, permission.ResourceKindFile, "a-under-d")
			before := f.snapshot(t)
			_, err := f.commit(t, guardOwner, guardFO, guardDelete("d1"), guardModify("a-under-d"))
			f.assertRefused(t, before, err, tc.want)
		})
	}
}
