package route

import (
	"context"
	"encoding/json"
	"fmt"
	"reflect"
	"sort"
	"strings"
	"testing"
	"time"

	"ragflow/internal/entity"
	"ragflow/internal/forkquery"

	"gorm.io/gorm"
)

// WP17 U4 pins of the fork route's access on the tag's checker (L29: the
// dataset check, forkquery.DatasetReadable) and the readable-document
// narrowing (RV-1), over the golden world on SQLite. Each test is one cell of
// the U4 shape table; the checker is real.

// Users and documents the pins add to the golden world. u4Member is a normal
// member of tenant TA, u4Admin an admin of TA.
const (
	u4Member = "0d0000000000000000000000000000a1"
	u4Admin  = "0d0000000000000000000000000000a2"
	// u4Foreign is a valid document of KB1 created by u4Member, u4ForeignOff
	// a disabled one; u4OwnOff is a disabled document of KB1 created by TA.
	u4Foreign    = "d0c0aa01d0c0aa01d0c0aa01d0c0aa01"
	u4ForeignOff = "d0c0aa02d0c0aa02d0c0aa02d0c0aa02"
	u4OwnOff     = "d0c0aa03d0c0aa03d0c0aa03d0c0aa03"
	u4OwnOff2    = "d0c0aa04d0c0aa04d0c0aa04d0c0aa04"
	u4MemberKB   = "c0ffeeaac0ffeeaac0ffeeaac0ffeeaa"
)

func u4Exec(t *testing.T, db *gorm.DB, sql string, args ...any) {
	t.Helper()
	if err := db.Exec(sql, args...).Error; err != nil {
		t.Fatal(err)
	}
}

func u4Membership(t *testing.T, db *gorm.DB, userID, tenantID, role string) {
	t.Helper()
	valid := string(entity.StatusValid)
	if err := db.Create(&entity.UserTenant{ID: "ut-u4-" + userID[len(userID)-2:] + "-" + tenantID[:4], UserID: userID,
		TenantID: tenantID, Role: role, InvitedBy: tenantID, Status: &valid}).Error; err != nil {
		t.Fatal(err)
	}
}

func u4Document(t *testing.T, db *gorm.DB, id, kbID, createdBy, status string) {
	t.Helper()
	if err := db.Create(&entity.Document{ID: id, KbID: kbID, ParserID: "naive", ParserConfig: entity.JSONMap{}, Type: "pdf",
		CreatedBy: createdBy, Name: strp(id[:8]), Status: strp(status)}).Error; err != nil {
		t.Fatal(err)
	}
}

// u4Registered records the delegations the route registers.
func u4Registered(v *t1) *[]forkquery.Delegation {
	got := &[]forkquery.Delegation{}
	v.deleg.register = func(d forkquery.Delegation) { *got = append(*got, d) }
	return got
}

func u4WantResponse(t *testing.T, got, want Response) {
	t.Helper()
	if got.Status != want.Status || string(got.Body) != string(want.Body) {
		t.Errorf("answer %d %s, want %d %s", got.Status, got.Body, want.Status, want.Body)
	}
}

func u4WantCode0(t *testing.T, v *t1, resp Response) {
	t.Helper()
	if body := bodyOf(t, resp); resp.Status != 200 || fmt.Sprint(body["code"]) != "0" {
		t.Fatalf("answer %d %s, want code 0", resp.Status, resp.Body)
	}
	if len(v.worker.frames) != 1 {
		t.Fatalf("worker called %d times", len(v.worker.frames))
	}
}

func u4Sorted(ids []string) []string {
	out := append([]string(nil), ids...)
	sort.Strings(out)
	return out
}

func u4SetTeam(t *testing.T, v *t1) {
	t.Helper()
	u4Exec(t, v.db, "UPDATE knowledgebase SET permission = ? WHERE id = ?", string(entity.TenantPermissionTeam), v.g.IDMap["KB1"])
}

// M1: an admin of the tenant reads its team dataset on the fork route.
func TestU4AdminReadsTeamDataset(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4SetTeam(t, v)
	u4Membership(t, v.db, u4Admin, v.g.IDMap["TA"], "admin")
	req := request(t, v.g, v.c)
	req.UserID = u4Admin
	u4WantCode0(t, v, v.shell.Serve(context.Background(), req))
}

// M2 (dropped as a deviation, PLAN §1 D8): in the !ee build a feature-role id
// is no membership, so its member is denied a team dataset, as in the fork.
func TestU4FeatureRoleMemberDenied(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4SetTeam(t, v)
	u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "feature-reader")
	req := request(t, v.g, v.c)
	req.UserID = u4Member
	wantAnswer(t, v.shell.Serve(context.Background(), req), 200, "102", "You don't own the dataset "+v.g.IDMap["KB1"]+".")
}

// M4: a normal member of a disabled tenant keeps its team datasets.
func TestU4MemberOfDisabledTenantReadsTeamDataset(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4SetTeam(t, v)
	u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "normal")
	u4Exec(t, v.db, "UPDATE tenant SET status = ? WHERE id = ?", string(entity.StatusInvalid), v.g.IDMap["TA"])
	req := request(t, v.g, v.c)
	req.UserID = u4Member
	u4WantCode0(t, v, v.shell.Serve(context.Background(), req))
}

// M5: the tenant owner does not read a member's private dataset.
func TestU4OwnerDeniedMembersPrivateDataset(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "normal")
	var kb entity.Knowledgebase
	if err := v.db.Where("id = ?", v.g.IDMap["KB1"]).Take(&kb).Error; err != nil {
		t.Fatal(err)
	}
	kb.ID, kb.Name, kb.CreatedBy, kb.Permission = u4MemberKB, "kb-member", u4Member, string(entity.TenantPermissionMe)
	if err := v.db.Create(&kb).Error; err != nil {
		t.Fatal(err)
	}
	req := requestWith(t, v, map[string]any{"dataset_ids": []string{u4MemberKB}})
	wantAnswer(t, v.shell.Serve(context.Background(), req), 200, "102", "You don't own the dataset "+u4MemberKB+".")
}

// M6: a dataset of a tenant without an active owner is an error (a failed
// read), not a denial.
func TestU4NoActiveOwnerIsAnError(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	ta := v.g.IDMap["TA"]
	u4Exec(t, v.db, "DELETE FROM user_tenant WHERE user_id = ? AND tenant_id = ?", ta, ta)
	u4WantResponse(t, v.serve(t), failed(FailStore).answer())
	if len(v.worker.frames) != 0 {
		t.Errorf("worker called")
	}
}

// H-blank: a blank dataset id keeps the fork's denial.
func TestU4BlankDatasetIDIsADenial(t *testing.T) {
	for _, id := range []string{"", "  "} {
		v := newT1(t, "T1 text, one dataset")
		req := requestWith(t, v, map[string]any{"dataset_ids": []string{id}})
		wantAnswer(t, v.shell.Serve(context.Background(), req), 200, "102", "You don't own the dataset "+id+".")
	}
}

// u4ForeignDocuments makes every document of the dataset kbKey a document
// created by u4Member: the request user TA reads none of them in its private
// dataset.
func u4ForeignDocuments(t *testing.T, v *t1, kbKey string) {
	t.Helper()
	u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "normal")
	u4Exec(t, v.db, "UPDATE document SET created_by = ? WHERE kb_id = ?", u4Member, v.g.IDMap[kbKey])
}

// RV-1 (a)1: nothing readable answers the empty result without a worker call;
// the delegation is registered unrestricted and released.
func TestU4EmptyReadableSetAnswersEmpty(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4ForeignDocuments(t, v, "KB1")
	registered := u4Registered(v)
	u4WantResponse(t, v.serve(t), emptyResult())
	if len(v.worker.frames) != 0 {
		t.Errorf("worker called %d times", len(v.worker.frames))
	}
	if len(*registered) != 1 || (*registered)[0].Documents != nil || v.deleg.released != 1 {
		t.Errorf("registered %+v, released %d; want one unrestricted delegation, released", *registered, v.deleg.released)
	}
}

// RV-1 (a)1-reg: an empty scope still validates the delegation: a vision
// generation the registry refuses answers the delegation failure, as today.
func TestU4EmptyScopeStillValidatesTheDelegation(t *testing.T) {
	v := newT1(t, "V1 vision")
	u4ForeignDocuments(t, v, "KBV")
	setVisionGeneration(t, v.db, v.g.IDMap["KBV"], -1)
	u4WantResponse(t, v.serve(t), failed(FailDelegation).answer())
	if len(v.worker.frames) != 0 {
		t.Errorf("worker called")
	}
}

// RV-1 (a)1-flags: on an empty scope toc_enhance is refused, as after a worker answer.
func TestU4EmptyScopeRefusesTocEnhance(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4ForeignDocuments(t, v, "KB1")
	resp := v.shell.Serve(context.Background(), requestWith(t, v, map[string]any{"toc_enhance": true}))
	u4WantResponse(t, resp, refused(RefuseTocEnhance).answer())
	if len(v.worker.frames) != 0 || v.deleg.released != 1 {
		t.Errorf("worker called %d times, released %d", len(v.worker.frames), v.deleg.released)
	}
}

// RV-1 (a)1-flags: on an empty scope use_kg is refused, as after a worker answer.
func TestU4EmptyScopeRefusesUseKG(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4ForeignDocuments(t, v, "KB1")
	resp := v.shell.Serve(context.Background(), requestWith(t, v, map[string]any{"use_kg": true}))
	u4WantResponse(t, resp, refused(RefuseUseKG).answer())
	if len(v.worker.frames) != 0 || v.deleg.released != 1 {
		t.Errorf("worker called %d times, released %d", len(v.worker.frames), v.deleg.released)
	}
}

// RV-1 (a)2: a user who reads every document, a readable disabled one
// included, is unrestricted.
func TestU4FullReadabilityIsUnrestricted(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4Document(t, v.db, u4OwnOff, v.g.IDMap["KB1"], v.g.IDMap["TA"], string(entity.StatusInvalid))
	registered := u4Registered(v)
	u4WantCode0(t, v, v.serve(t))
	frame := v.worker.frames[0]
	if frame.Documents != nil || frame.Params.DocIDs != nil || len(*registered) != 1 || (*registered)[0].Documents != nil {
		t.Errorf("documents %v doc_ids %v registered %+v; want unrestricted", frame.Documents, frame.Params.DocIDs, *registered)
	}
}

// RV-1 (a)3: a valid document another user created in the private dataset is
// outside the scope; the scope lists the readable ones.
func TestU4ImplicitScopeExcludesForeignDocument(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "normal")
	u4Document(t, v.db, u4Foreign, v.g.IDMap["KB1"], u4Member, string(entity.StatusValid))
	u4WantCode0(t, v, v.serve(t))
	want := u4Sorted([]string{v.g.IDMap["D1"], v.g.IDMap["D2"]})
	if got := v.worker.frames[0].Documents; !reflect.DeepEqual(u4Sorted(got), want) {
		t.Errorf("documents %v, want %v", got, want)
	}
}

// RV-1 (a)3: a disabled document the user cannot read forces the explicit
// list though every valid document is readable.
func TestU4UnreadableDisabledDocumentForcesAList(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "normal")
	u4Document(t, v.db, u4ForeignOff, v.g.IDMap["KB1"], u4Member, string(entity.StatusInvalid))
	u4WantCode0(t, v, v.serve(t))
	want := u4Sorted([]string{v.g.IDMap["D1"], v.g.IDMap["D2"]})
	if got := v.worker.frames[0].Documents; !reflect.DeepEqual(u4Sorted(got), want) {
		t.Errorf("documents %v, want %v", got, want)
	}
}

// RV-1 scope: the narrowed scope is one slice for the delegation, the frame,
// the worker's doc_ids and the response scope check: a worker answer naming a
// document of the dataset outside the scope fails the release.
func TestU4ScopeReachesEveryConsumer(t *testing.T) {
	for _, tc := range []struct {
		name, golden string
		fields       func(v *t1) map[string]any
		setup        func(t *testing.T, v *t1)
		want         func(v *t1) []string
		from, to     func(v *t1) string
	}{
		{
			name: "implicit", golden: "T1 text, one dataset",
			fields: func(*t1) map[string]any { return nil },
			setup: func(t *testing.T, v *t1) {
				u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "normal")
				u4Document(t, v.db, u4Foreign, v.g.IDMap["KB1"], u4Member, string(entity.StatusValid))
			},
			want: func(v *t1) []string { return u4Sorted([]string{v.g.IDMap["D1"], v.g.IDMap["D2"]}) },
			from: func(v *t1) string { return v.g.IDMap["D2"] },
			to:   func(*t1) string { return u4Foreign },
		},
		{
			name: "explicit", golden: "T3 document_ids",
			fields: func(v *t1) map[string]any {
				return map[string]any{"document_ids": []string{v.g.IDMap["D1"], u4OwnOff}}
			},
			setup: func(t *testing.T, v *t1) {
				u4Document(t, v.db, u4OwnOff, v.g.IDMap["KB1"], v.g.IDMap["TA"], string(entity.StatusInvalid))
			},
			want: func(v *t1) []string { return []string{v.g.IDMap["D1"]} },
			from: func(v *t1) string { return v.g.IDMap["D1"] },
			to:   func(*t1) string { return u4OwnOff },
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			v := newT1(t, tc.golden)
			tc.setup(t, v)
			registered := u4Registered(v)
			from, to := `"doc_id":"`+tc.from(v)+`","doc_name"`, `"doc_id":"`+tc.to(v)+`","doc_name"`
			v.answerWith(func(_ *RetrieveFrame, golden *WorkerResult) (*WorkerResult, error) {
				text := string(golden.Ranks)
				if !strings.Contains(text, from) {
					t.Fatalf("ranks lack %s: %s", from, text)
				}
				golden.Ranks = json.RawMessage(strings.Replace(text, from, to, 1))
				return golden, nil
			})
			resp := v.shell.Serve(context.Background(), requestWith(t, v, tc.fields(v)))
			wantAnswer(t, resp, 200, "100", labMessage(failed(FailScope)))
			if len(v.worker.frames) != 1 || len(*registered) != 1 {
				t.Fatalf("frames %d registered %d", len(v.worker.frames), len(*registered))
			}
			frame, want := v.worker.frames[0], tc.want(v)
			if !reflect.DeepEqual(u4Sorted(frame.Documents), want) || !reflect.DeepEqual(frame.Params.DocIDs, frame.Documents) ||
				!reflect.DeepEqual((*registered)[0].Documents, frame.Documents) {
				t.Errorf("frame documents %v, doc_ids %v, registered %v; want %v in all three",
					frame.Documents, frame.Params.DocIDs, (*registered)[0].Documents, want)
			}
		})
	}
}

// RV-1 (b): an explicit valid document the user cannot read is refused with
// the fork's text.
func TestU4ExplicitForeignDocumentRefused(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "normal")
	u4Document(t, v.db, u4Foreign, v.g.IDMap["KB1"], u4Member, string(entity.StatusValid))
	resp := v.shell.Serve(context.Background(), requestWith(t, v, map[string]any{"document_ids": []string{u4Foreign}}))
	wantAnswer(t, resp, 200, "102", "The datasets don't own the document "+u4Foreign)
	if len(v.worker.frames) != 0 {
		t.Errorf("worker called")
	}
}

// RV-1 (d): an explicit disabled document the user cannot read is refused.
func TestU4ExplicitForeignDisabledDocumentRefused(t *testing.T) {
	v := newT1(t, "T3 document_ids")
	u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "normal")
	u4Document(t, v.db, u4ForeignOff, v.g.IDMap["KB1"], u4Member, string(entity.StatusInvalid))
	resp := v.shell.Serve(context.Background(), requestWith(t, v,
		map[string]any{"document_ids": []string{v.g.IDMap["D1"], u4ForeignOff}}))
	wantAnswer(t, resp, 200, "102", "The datasets don't own the document "+u4ForeignOff)
}

// RV-1 (d): an explicit disabled document the user reads is dropped.
func TestU4ExplicitReadableDisabledDocumentDropped(t *testing.T) {
	v := newT1(t, "T3 document_ids")
	u4Document(t, v.db, u4OwnOff, v.g.IDMap["KB1"], v.g.IDMap["TA"], string(entity.StatusInvalid))
	resp := v.shell.Serve(context.Background(), requestWith(t, v,
		map[string]any{"document_ids": []string{u4OwnOff, v.g.IDMap["D1"]}}))
	u4WantCode0(t, v, resp)
	if got := v.worker.frames[0].Documents; !reflect.DeepEqual(got, []string{v.g.IDMap["D1"]}) {
		t.Errorf("documents %v, want only D1", got)
	}
}

// RV-1 (d)-all: every explicit document dropped is the empty scope: the empty
// result, no worker call, the delegation registered unrestricted and released.
func TestU4AllExplicitDocumentsDroppedAnswersEmpty(t *testing.T) {
	v := newT1(t, "T1 text, one dataset")
	u4Document(t, v.db, u4OwnOff, v.g.IDMap["KB1"], v.g.IDMap["TA"], string(entity.StatusInvalid))
	u4Document(t, v.db, u4OwnOff2, v.g.IDMap["KB1"], v.g.IDMap["TA"], string(entity.StatusInvalid))
	registered := u4Registered(v)
	resp := v.shell.Serve(context.Background(), requestWith(t, v, map[string]any{"document_ids": []string{u4OwnOff, u4OwnOff2}}))
	u4WantResponse(t, resp, emptyResult())
	if len(v.worker.frames) != 0 {
		t.Errorf("worker called %d times", len(v.worker.frames))
	}
	if len(*registered) != 1 || (*registered)[0].Documents != nil || v.deleg.released != 1 {
		t.Errorf("registered %+v, released %d; want one unrestricted delegation, released", *registered, v.deleg.released)
	}
}

// C1-bg: the evaluation jobs call RetrieveLegs with a background context (no
// identity, no tenant); the route attaches the run's user, so the readable set
// is computed for it.
func TestU4RetrieveLegsBackgroundContextNarrows(t *testing.T) {
	v := probeT1(t)
	u4Membership(t, v.db, u4Member, v.g.IDMap["TA"], "normal")
	u4Document(t, v.db, u4Foreign, v.g.IDMap["KB1"], u4Member, string(entity.StatusValid))
	if _, err := v.shell.RetrieveLegs(context.Background(), v.g.IDMap["TA"], time.Time{},
		jobPayload(v.g.IDMap["KB1"], "cold herb decoction"), legsOf()); err != nil {
		t.Fatalf("RetrieveLegs: %v", err)
	}
	want := u4Sorted([]string{v.g.IDMap["D1"], v.g.IDMap["D2"]})
	if len(v.worker.frames) != 1 || !reflect.DeepEqual(u4Sorted(v.worker.frames[0].Documents), want) {
		t.Fatalf("frames %d; want one frame scoped to %v", len(v.worker.frames), want)
	}
}
