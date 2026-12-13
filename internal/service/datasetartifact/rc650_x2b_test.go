package datasetartifact

import (
	"errors"
	"fmt"
	"slices"
	"strings"
	"sync/atomic"
	"testing"

	"gorm.io/gorm"

	"ragflow/internal/dao"
	"ragflow/internal/entity"
	"ragflow/internal/forkmode"
	"ragflow/internal/forkmode/forkmodetest"
)

// RC-650 X2b: a fork document's wiki eligibility is its compile binding
// (fork_document_config row, else the dataset profile), judged as the compile
// judges it: the template's Kind column, its tenant and its status.

const (
	x2bTenant = "t1"
	x2bKB     = "kb1"
	x2bGroupK = "compilation_template_group_id"
)

// x2bFixture is a fork dataset on SQLite: the wiki alteration service, the
// fork tables migrated, fork mode on, and (profile true) a fork profile whose
// config is profileConfig.
func x2bFixture(t *testing.T, profile bool, profileConfig map[string]any) *DatasetArtifactService {
	t.Helper()
	svc, _ := newWikiAlterationTest(t)
	forkmodetest.On(t)
	if profile {
		row := &entity.ForkDatasetProfile{KbID: x2bKB, Profile: entity.ForkProfileV1, ParserConfig: entity.JSONMap(profileConfig)}
		if err := dao.DB.Create(row).Error; err != nil {
			t.Fatal(err)
		}
	}
	return svc
}

func x2bGroup(t *testing.T, id, tenant, status string) {
	t.Helper()
	row := &entity.CompilationTemplateGroup{ID: id, TenantID: tenant, Name: id, Scope: "tenant", Status: sptr(status)}
	if err := dao.DB.Create(row).Error; err != nil {
		t.Fatal(err)
	}
}

// x2bTemplate stores a template of group (the compile reads it by Kind) with
// the given tenant, status, Kind column and config.kind ("" for none).
func x2bTemplate(t *testing.T, id, group, tenant, status, kind, configKind string, createTime int64) {
	t.Helper()
	cfg := entity.JSONMap{}
	if configKind != "" {
		cfg["kind"] = configKind
	}
	row := &entity.CompilationTemplate{ID: id, UserID: "u1", TenantID: sptr(tenant), GroupID: sptr(group), Name: id,
		Kind: kind, Config: cfg, Status: sptr(status)}
	row.CreateTime = &createTime
	if err := dao.DB.Create(row).Error; err != nil {
		t.Fatal(err)
	}
}

// x2bValidGroup stores a valid group of the tenant with one template each of
// the named kinds (ids <group>-<n>, creation order as listed).
func x2bValidGroup(t *testing.T, group string, kinds ...string) {
	t.Helper()
	x2bGroup(t, group, x2bTenant, "1")
	for i, kind := range kinds {
		x2bTemplate(t, group+"-"+string(rune('a'+i)), group, x2bTenant, "1", kind, "", int64(100+i))
	}
}

func x2bRow(t *testing.T, doc string, config map[string]any) {
	t.Helper()
	row := &entity.ForkDocumentConfig{DocID: doc, KbID: x2bKB, ParserConfig: entity.JSONMap(config)}
	if err := dao.DB.Create(row).Error; err != nil {
		t.Fatal(err)
	}
}

func x2bDoc(t *testing.T, id, status string, cfg entity.JSONMap) {
	t.Helper()
	if cfg == nil {
		cfg = entity.JSONMap{}
	}
	insertWikiDoc(t, id, x2bKB, x2bTenant, status, nil, cfg)
}

func x2bAlteration(t *testing.T, svc *DatasetArtifactService, involved ...string) *WikiAlteration {
	t.Helper()
	if len(involved) > 0 {
		setWikiSearchInvolved(svc, involved...)
	}
	got, err := svc.GetWikiAlteration(t.Context(), x2bTenant, x2bKB)
	if err != nil {
		t.Fatalf("GetWikiAlteration: %v", err)
	}
	return got
}

func x2bIDs(t *testing.T, what string, got []string, want ...string) {
	t.Helper()
	if len(got) == 0 && len(want) == 0 {
		return
	}
	if !slices.Equal(got, want) {
		t.Fatalf("%s = %v, want %v", what, got, want)
	}
}

func x2bBound(group string) map[string]any { return map[string]any{x2bGroupK: group} }

// P1: a document bound to a group holding a valid wiki template is eligible.
func TestRC650X2bP1_BoundDocumentNewlyUploaded(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	x2bValidGroup(t, "g1", "wiki")
	x2bDoc(t, "d1", "1", nil)
	x2bRow(t, "d1", x2bBound("g1"))
	var union []string
	if err := dao.DB.Callback().Query().After("gorm:query").Register("x2b_union_sql", func(c *gorm.DB) {
		if c.Statement != nil && c.Statement.Table == "compilation_template" && !strings.Contains(c.Statement.SQL.String(), "group_id") {
			union = append(union, fmt.Sprintf("%s vars=%v", c.Statement.SQL.String(), c.Statement.Vars))
		}
	}); err != nil {
		t.Fatal(err)
	}
	got := x2bAlteration(t, svc)
	// The union load is one query with every value bound.
	if len(union) != 1 || !strings.Contains(union[0], "id IN (") || !strings.Contains(union[0], "tenant_id = ?") ||
		!strings.Contains(union[0], "status = ?") || strings.Contains(strings.SplitN(union[0], " vars=", 2)[0], "g1-a") {
		t.Fatalf("union load = %v", union)
	}
	t.Logf("union load: %s", union[0])
	x2bIDs(t, "NewlyUploadedDocIDs", got.NewlyUploadedDocIDs, "d1")
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs, "d1")
	x2bIDs(t, "RemovedDocIDs", got.RemovedDocIDs)
}

// P1i: the same document, already compiled into a merged page: neither side.
func TestRC650X2bP1i_InvolvedBoundDocumentIsNotRemoved(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	x2bValidGroup(t, "g1", "wiki")
	x2bDoc(t, "d1", "1", nil)
	x2bRow(t, "d1", x2bBound("g1"))
	got := x2bAlteration(t, svc, "d1")
	x2bIDs(t, "RemovedDocIDs", got.RemovedDocIDs)
	x2bIDs(t, "NewlyUploadedDocIDs", got.NewlyUploadedDocIDs)
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs, "d1")
}

// P1r: an involved document whose fork row is now unbound is Removed, although
// the profile binds a wiki group (the row wins).
func TestRC650X2bP1r_UnboundInvolvedDocumentIsRemoved(t *testing.T) {
	svc := x2bFixture(t, true, x2bBound("g1"))
	x2bValidGroup(t, "g1", "wiki")
	x2bDoc(t, "d1", "1", nil)
	x2bRow(t, "d1", map[string]any{})
	got := x2bAlteration(t, svc, "d1")
	x2bIDs(t, "RemovedDocIDs", got.RemovedDocIDs, "d1")
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs)
}

// P2: bound only to a non-wiki template.
func TestRC650X2bP2_NonWikiTemplateNotEligible(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	x2bValidGroup(t, "g1", "tree")
	x2bDoc(t, "d1", "1", nil)
	x2bRow(t, "d1", x2bBound("g1"))
	got := x2bAlteration(t, svc)
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs)
	x2bIDs(t, "NewlyUploadedDocIDs", got.NewlyUploadedDocIDs)
}

// P2m: wiki and tree templates in the group, both creation orders.
func TestRC650X2bP2m_MixedTemplatesEligibleInEitherOrder(t *testing.T) {
	for name, kinds := range map[string][]string{"wiki first": {"wiki", "tree"}, "tree first": {"tree", "wiki"}} {
		t.Run(name, func(t *testing.T) {
			svc := x2bFixture(t, true, nil)
			x2bValidGroup(t, "g1", kinds...)
			x2bDoc(t, "d1", "1", nil)
			x2bRow(t, "d1", x2bBound("g1"))
			got := x2bAlteration(t, svc)
			x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs, "d1")
		})
	}
}

// P2k: the Kind column decides, not config.kind (the compile's rule).
func TestRC650X2bP2k_KindColumnNotConfigKind(t *testing.T) {
	for _, c := range []struct {
		name, kind, configKind string
		want                   []string
	}{
		{"Kind wiki, config tree", "wiki", "tree", []string{"d1"}},
		{"Kind tree, config wiki", "tree", "wiki", nil},
		{"Kind padded and cased", " Wiki ", "", []string{"d1"}},
	} {
		t.Run(c.name, func(t *testing.T) {
			svc := x2bFixture(t, true, nil)
			x2bGroup(t, "g1", x2bTenant, "1")
			x2bTemplate(t, "g1-a", "g1", x2bTenant, "1", c.kind, c.configKind, 1)
			x2bDoc(t, "d1", "1", nil)
			x2bRow(t, "d1", x2bBound("g1"))
			got := x2bAlteration(t, svc)
			x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs, c.want...)
		})
	}
}

// P3: no fork row and a profile without groups: not bound.
func TestRC650X2bP3_ProfileWithoutGroupsNotEligible(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	x2bValidGroup(t, "g1", "wiki")
	x2bDoc(t, "d1", "1", nil)
	got := x2bAlteration(t, svc, "d1")
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs)
	x2bIDs(t, "RemovedDocIDs", got.RemovedDocIDs, "d1")
}

// P4: a disabled document (status "0") is never eligible on the fork path.
func TestRC650X2bP4_DisabledDocumentSkipped(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	x2bValidGroup(t, "g1", "wiki")
	x2bDoc(t, "d0", "0", nil)
	x2bDoc(t, "d1", "1", nil)
	x2bRow(t, "d0", x2bBound("g1"))
	x2bRow(t, "d1", x2bBound("g1"))
	got := x2bAlteration(t, svc)
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs, "d1")
}

// P5a: no fork row: the profile's binding.
func TestRC650X2bP5a_ProfileBindingFallback(t *testing.T) {
	svc := x2bFixture(t, true, x2bBound("g1"))
	x2bValidGroup(t, "g1", "wiki")
	x2bDoc(t, "d1", "1", nil)
	got := x2bAlteration(t, svc)
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs, "d1")
}

// P5b: a fork row without groups, or with an invalid group, wins over a
// profile that binds a wiki group.
func TestRC650X2bP5b_RowWithoutGroupsWinsOverProfile(t *testing.T) {
	for name, config := range map[string]map[string]any{
		"empty row":            {},
		"row with bad group":   x2bBound("g-off"),
		"row with missing one": x2bBound("g-gone"),
	} {
		t.Run(name, func(t *testing.T) {
			svc := x2bFixture(t, true, x2bBound("g1"))
			x2bValidGroup(t, "g1", "wiki")
			x2bGroup(t, "g-off", x2bTenant, "0")
			x2bTemplate(t, "g-off-a", "g-off", x2bTenant, "1", "wiki", "", 1)
			x2bDoc(t, "d1", "1", nil)
			x2bRow(t, "d1", config)
			got := x2bAlteration(t, svc)
			x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs)
		})
	}
}

// P6t: a wiki template of another tenant in a valid local group: the union
// load keeps the tenant filter the compile has.
func TestRC650X2bP6t_ForeignTenantTemplateNotEligible(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	x2bGroup(t, "g1", x2bTenant, "1")
	x2bTemplate(t, "g1-a", "g1", "t-other", "1", "wiki", "", 1)
	x2bDoc(t, "d1", "1", nil)
	x2bRow(t, "d1", x2bBound("g1"))
	got := x2bAlteration(t, svc)
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs)
}

// P6s: control, a wiki template with invalid status (the binding drops it).
func TestRC650X2bP6s_InvalidTemplateNotEligible(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	x2bGroup(t, "g1", x2bTenant, "1")
	x2bTemplate(t, "g1-a", "g1", x2bTenant, "0", "wiki", "", 1)
	x2bDoc(t, "d1", "1", nil)
	x2bRow(t, "d1", x2bBound("g1"))
	got := x2bAlteration(t, svc)
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs)
}

// P7: an upstream wiki template id in the document's parser_config column
// does not make an unbound fork document eligible.
func TestRC650X2bP7_UpstreamKeyIgnoredOnForkDocument(t *testing.T) {
	for name, withRow := range map[string]bool{"unbound row": true, "no row": false} {
		t.Run(name, func(t *testing.T) {
			svc := x2bFixture(t, true, nil)
			insertWikiTemplate(t, "up-wiki", x2bTenant, "wiki")
			x2bDoc(t, "d1", "1", entity.JSONMap{"compilation_template_id": "up-wiki"})
			if withRow {
				x2bRow(t, "d1", map[string]any{})
			}
			got := x2bAlteration(t, svc)
			x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs)
		})
	}
}

// x2bFailRead fails every query of table whose SQL satisfies match, and
// reports through the returned counter how often it fired.
func x2bFailRead(t *testing.T, table string, match func(sql string) bool) *atomic.Int32 {
	t.Helper()
	var fired atomic.Int32
	err := dao.DB.Callback().Query().After("gorm:query").Register("x2b_fail_"+t.Name(), func(c *gorm.DB) {
		if c.Statement == nil || c.Statement.Table != table || c.Error != nil {
			return
		}
		if match == nil || match(strings.ToLower(c.Statement.SQL.String())) {
			fired.Add(1)
			c.AddError(errors.New("forced " + table + " failure"))
		}
	})
	if err != nil {
		t.Fatal(err)
	}
	return &fired
}

// P8: each read fails alone and the alteration fails with it.
func TestRC650X2bP8p_ProfileReadErrorReturned(t *testing.T) {
	svc := x2bFixture(t, true, x2bBound("g1"))
	x2bValidGroup(t, "g1", "wiki")
	x2bDoc(t, "d1", "1", nil)
	fired := x2bFailRead(t, "fork_dataset_profile", nil)
	got, err := svc.GetWikiAlteration(t.Context(), x2bTenant, x2bKB)
	if err == nil {
		t.Fatalf("no error; result %+v", got)
	}
	if fired.Load() == 0 {
		t.Fatal("the hook never fired")
	}
}

func TestRC650X2bP8b_BindingReadErrorReturned(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	x2bValidGroup(t, "g1", "wiki")
	x2bDoc(t, "d1", "1", nil)
	x2bRow(t, "d1", x2bBound("g1"))
	fired := x2bFailRead(t, "fork_document_config", nil)
	got, err := svc.GetWikiAlteration(t.Context(), x2bTenant, x2bKB)
	if err == nil {
		t.Fatalf("no error; result %+v", got)
	}
	if fired.Load() == 0 {
		t.Fatal("the hook never fired")
	}
}

// P8u fails only the union template load: the binding's own template read
// filters by group_id, the union load by id.
func TestRC650X2bP8u_UnionLoadErrorReturned(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	x2bValidGroup(t, "g1", "wiki")
	x2bDoc(t, "d1", "1", nil)
	x2bRow(t, "d1", x2bBound("g1"))
	fired := x2bFailRead(t, "compilation_template", func(sql string) bool { return !strings.Contains(sql, "group_id") })
	got, err := svc.GetWikiAlteration(t.Context(), x2bTenant, x2bKB)
	if err == nil {
		t.Fatalf("no error; result %+v", got)
	}
	if fired.Load() == 0 {
		t.Fatal("the hook never fired")
	}
}

// P9: control, a dataset without a profile keeps the upstream rule.
func TestRC650X2bP9_NonForkDatasetUpstreamRule(t *testing.T) {
	svc := x2bFixture(t, false, nil)
	insertWikiTemplate(t, "up-wiki", x2bTenant, "wiki")
	x2bDoc(t, "d1", "1", entity.JSONMap{"compilation_template_id": "up-wiki"})
	x2bDoc(t, "d2", "1", entity.JSONMap{"chunk_strategy": "naive"})
	got := x2bAlteration(t, svc)
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs, "d1")
}

// P9f: control, fork mode off with a profile row present: the upstream rule.
func TestRC650X2bP9f_ForkModeOffUpstreamRule(t *testing.T) {
	svc := x2bFixture(t, true, nil)
	restore := forkmode.Set(false)
	defer restore()
	insertWikiTemplate(t, "up-wiki", x2bTenant, "wiki")
	x2bDoc(t, "d1", "1", entity.JSONMap{"compilation_template_id": "up-wiki"})
	got := x2bAlteration(t, svc)
	x2bIDs(t, "EligibleDocIDs", got.EligibleDocIDs, "d1")
}
