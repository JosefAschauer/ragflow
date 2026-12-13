package engine

import (
	"bufio"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"path"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"testing"
)

// RC-650 X1 P2: the compile-site inventory. Every call of a chunk verb or of an engine helper in the compile and
// source scope is a row of testdata/compile_sites.tsv with a class; a new site fails until it is classified, and a
// row without a site fails until it is removed. The scan is syntactic (go/parser, no type check, build tags ignored).

// siteScope is relative to internal/: directories are scanned recursively, files singly.
var siteScopeDirs = []string{
	"ingestion/knowledge_compile", "ingestion/task", "service/document", "service/dataset",
	"service/datasetartifact", "service/wikisearch", "agentic_rag",
}

var siteScopeFiles = []string{
	"service/nlp/datasetnav.go", "service/user_delete.go", "ingestion/service/fork_document.go",
	"ingestion/service/ingestion_service.go", "server/bootstrap/agent.go", "ingestion/forkrun/purge.go",
}

var siteVerbs = map[string]bool{
	"CreateChunkStore": true, "InsertChunks": true, "UpdateChunks": true, "DeleteChunks": true,
	"DropChunkStore": true, "ChunkStoreExists": true, "Search": true, "GetChunk": true,
}

var siteHelpers = map[string]bool{"Get": true, "WalkRows": true, "VisitChunkGroups": true, "CompileStore": true}

var siteClasses = map[string]bool{
	"compile": true, "source": true, "both": true, "view-injection": true,
	"router-on-purpose": true, "unreachable-on-fork": true, "not-engine": true,
}

const engineImportPath = "ragflow/internal/engine"

// scanSiteSource parses one file and returns its site keys (path::func::form::n, in source order) and the problems
// that fail the pin on their own (method values, discarded views).
func scanSiteSource(rel string, src any) (keys []string, problems []string, err error) {
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, rel, src, parser.SkipObjectResolution)
	if err != nil {
		return nil, nil, err
	}
	engineName := ""
	imported := map[string]bool{}
	for _, imp := range f.Imports {
		p, _ := strconv.Unquote(imp.Path.Value)
		local := path.Base(p)
		if imp.Name != nil {
			local = imp.Name.Name
		}
		if local == "_" || local == "." {
			continue
		}
		imported[local] = true
		if p == engineImportPath {
			engineName = local
		}
	}

	type site struct {
		pos  token.Pos
		fn   string
		form string
	}
	var sites []site
	pos := func(p token.Pos) string { return fset.Position(p).String() }

	scan := func(fn string, root ast.Node) {
		callFuns := map[*ast.SelectorExpr]bool{}
		ast.Inspect(root, func(n ast.Node) bool {
			switch x := n.(type) {
			case *ast.CallExpr:
				sel, ok := x.Fun.(*ast.SelectorExpr)
				if !ok {
					return true
				}
				callFuns[sel] = true
				form := ""
				if id, ok := sel.X.(*ast.Ident); ok && engineName != "" && id.Name == engineName && siteHelpers[sel.Sel.Name] {
					form = "engine." + sel.Sel.Name
				} else if siteVerbs[sel.Sel.Name] {
					form = sel.Sel.Name
				}
				if form != "" {
					sites = append(sites, site{pos: sel.Sel.Pos(), fn: fn, form: form})
				}
			case *ast.ExprStmt:
				if isCompileStoreCall(x.X, engineName) {
					problems = append(problems, fmt.Sprintf("DISCARDED-VIEW %s: engine.CompileStore result is unused", pos(x.Pos())))
				}
			case *ast.AssignStmt:
				allBlank := true
				for _, l := range x.Lhs {
					if id, ok := l.(*ast.Ident); !ok || id.Name != "_" {
						allBlank = false
					}
				}
				if allBlank {
					for _, r := range x.Rhs {
						if isCompileStoreCall(r, engineName) {
							problems = append(problems, fmt.Sprintf("DISCARDED-VIEW %s: engine.CompileStore result is assigned to _", pos(x.Pos())))
						}
					}
				}
			}
			return true
		})
		ast.Inspect(root, func(n ast.Node) bool {
			sel, ok := n.(*ast.SelectorExpr)
			if !ok || callFuns[sel] {
				return true
			}
			qualifierImported := false
			if id, ok := sel.X.(*ast.Ident); ok && imported[id.Name] {
				qualifierImported = true
			}
			isEngineHelper := false
			if id, ok := sel.X.(*ast.Ident); ok && engineName != "" && id.Name == engineName && siteHelpers[sel.Sel.Name] {
				isEngineHelper = true
			}
			if (siteVerbs[sel.Sel.Name] && !qualifierImported) || isEngineHelper {
				problems = append(problems, fmt.Sprintf("METHOD-VALUE %s: %s used as a value, not called", pos(sel.Pos()), sel.Sel.Name))
			}
			return true
		})
	}

	for _, d := range f.Decls {
		switch dd := d.(type) {
		case *ast.FuncDecl:
			scan(funcDeclName(dd), dd)
		case *ast.GenDecl:
			for _, sp := range dd.Specs {
				vs, ok := sp.(*ast.ValueSpec)
				if !ok {
					continue
				}
				for i, v := range vs.Values {
					name := "_"
					if len(vs.Names) > 0 {
						name = vs.Names[0].Name
					}
					if i < len(vs.Names) && len(vs.Names) == len(vs.Values) {
						name = vs.Names[i].Name
					}
					scan(name, v)
				}
			}
		}
	}

	sort.SliceStable(sites, func(i, j int) bool { return sites[i].pos < sites[j].pos })
	count := map[string]int{}
	for _, s := range sites {
		k := rel + "::" + s.fn + "::" + s.form
		count[k]++
		keys = append(keys, k+"::"+strconv.Itoa(count[k]))
	}
	return keys, problems, nil
}

func isCompileStoreCall(e ast.Expr, engineName string) bool {
	call, ok := e.(*ast.CallExpr)
	if !ok || engineName == "" {
		return false
	}
	sel, ok := call.Fun.(*ast.SelectorExpr)
	if !ok {
		return false
	}
	id, ok := sel.X.(*ast.Ident)
	return ok && id.Name == engineName && sel.Sel.Name == "CompileStore"
}

func funcDeclName(d *ast.FuncDecl) string {
	if d.Recv == nil || len(d.Recv.List) == 0 {
		return d.Name.Name
	}
	t := d.Recv.List[0].Type
	for {
		switch x := t.(type) {
		case *ast.StarExpr:
			t = x.X
			continue
		case *ast.ParenExpr:
			t = x.X
			continue
		case *ast.IndexExpr:
			t = x.X
			continue
		case *ast.IndexListExpr:
			t = x.X
			continue
		case *ast.Ident:
			return x.Name + "." + d.Name.Name
		}
		return d.Name.Name
	}
}

// scopeFiles lists the non-test Go files of the scope, relative to internal/; a missing scope path is an error.
func scopeFiles(internalDir string) ([]string, error) {
	var files []string
	for _, dir := range siteScopeDirs {
		root := filepath.Join(internalDir, filepath.FromSlash(dir))
		st, err := os.Stat(root)
		if err != nil || !st.IsDir() {
			return nil, fmt.Errorf("scope directory %s does not exist: %v", dir, err)
		}
		err = filepath.WalkDir(root, func(p string, d os.DirEntry, err error) error {
			if err != nil {
				return err
			}
			if !d.IsDir() && strings.HasSuffix(p, ".go") && !strings.HasSuffix(p, "_test.go") {
				rel, rerr := filepath.Rel(internalDir, p)
				if rerr != nil {
					return rerr
				}
				files = append(files, filepath.ToSlash(rel))
			}
			return nil
		})
		if err != nil {
			return nil, err
		}
	}
	for _, f := range siteScopeFiles {
		if st, err := os.Stat(filepath.Join(internalDir, filepath.FromSlash(f))); err != nil || st.IsDir() {
			return nil, fmt.Errorf("scope file %s does not exist: %v", f, err)
		}
		files = append(files, f)
	}
	sort.Strings(files)
	return files, nil
}

// readSiteTable reads the pin table: key TAB class, `#` lines and blank lines skipped.
func readSiteTable(file string) (rows map[string]string, problems []string, err error) {
	fh, err := os.Open(file)
	if err != nil {
		return nil, nil, err
	}
	defer fh.Close()
	rows = map[string]string{}
	sc := bufio.NewScanner(fh)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for n := 1; sc.Scan(); n++ {
		line := strings.TrimRight(sc.Text(), "\r")
		if strings.TrimSpace(line) == "" || strings.HasPrefix(line, "#") {
			continue
		}
		key, class, ok := strings.Cut(line, "\t")
		class = strings.TrimSpace(class)
		if !ok || key == "" || class == "" {
			problems = append(problems, fmt.Sprintf("BAD-ROW line %d: want KEY<TAB>CLASS", n))
			continue
		}
		if _, dup := rows[key]; dup {
			problems = append(problems, fmt.Sprintf("DUPLICATE-KEY line %d: %s", n, key))
			continue
		}
		if !siteClasses[class] {
			problems = append(problems, fmt.Sprintf("UNKNOWN-CLASS line %d: %s class %q", n, key, class))
		}
		rows[key] = class
	}
	return rows, problems, sc.Err()
}

func keyForm(key string) string {
	parts := strings.Split(key, "::")
	if len(parts) < 4 {
		return ""
	}
	return parts[len(parts)-2]
}

func TestRC650X1P2_SiteInventory(t *testing.T) {
	internalDir, err := filepath.Abs("..")
	if err != nil {
		t.Fatal(err)
	}
	files, err := scopeFiles(internalDir)
	if err != nil {
		t.Fatal(err)
	}
	rows, problems, err := readSiteTable(filepath.Join("testdata", "compile_sites.tsv"))
	if err != nil {
		t.Fatal(err)
	}

	sites := map[string]bool{}
	for _, rel := range files {
		keys, probs, err := scanSiteSource(rel, mustRead(t, filepath.Join(internalDir, filepath.FromSlash(rel))))
		if err != nil {
			t.Fatalf("parse %s: %v", rel, err)
		}
		problems = append(problems, probs...)
		for _, k := range keys {
			sites[k] = true
		}
	}
	for k := range sites {
		class, ok := rows[k]
		if !ok {
			problems = append(problems, "SITE-UNCLASSIFIED "+k)
			continue
		}
		if keyForm(k) == "engine.CompileStore" && class != "view-injection" {
			problems = append(problems, fmt.Sprintf("CLASS-MISMATCH %s: an engine.CompileStore site must be view-injection, is %s", k, class))
		}
	}
	for k, class := range rows {
		if !sites[k] {
			problems = append(problems, "ROW-WITHOUT-SITE "+k)
		}
		if class == "view-injection" && keyForm(k) != "engine.CompileStore" {
			problems = append(problems, fmt.Sprintf("CLASS-MISMATCH %s: a view-injection row must be an engine.CompileStore site", k))
		}
	}
	sort.Strings(problems)
	if len(problems) > 0 {
		t.Errorf("%d differences between the scope and testdata/compile_sites.tsv:\n%s", len(problems), strings.Join(problems, "\n"))
	}

	t.Run("detector", func(t *testing.T) {
		scan := func(t *testing.T, src string) ([]string, []string) {
			t.Helper()
			keys, probs, err := scanSiteSource("p/f.go", src)
			if err != nil {
				t.Fatal(err)
			}
			return keys, probs
		}
		t.Run("aliased engine import is seen", func(t *testing.T) {
			keys, _ := scan(t, "package p\nimport eng \"ragflow/internal/engine\"\nfunc F() { _ = eng.Get(); _ = eng.CompileStore(nil) }\n")
			want := []string{"p/f.go::F::engine.Get::1", "p/f.go::F::engine.CompileStore::1"}
			if strings.Join(keys, ",") != strings.Join(want, ",") {
				t.Errorf("keys %v; want %v", keys, want)
			}
		})
		t.Run("a local named engine without the import is not a site", func(t *testing.T) {
			keys, _ := scan(t, "package p\nfunc F(engine X) { engine.Get() }\n")
			if len(keys) != 0 {
				t.Errorf("keys %v; want none", keys)
			}
		})
		t.Run("method value fails", func(t *testing.T) {
			_, probs := scan(t, "package p\nfunc F(e E) { f := e.Search; _ = f }\n")
			if len(probs) != 1 || !strings.HasPrefix(probs[0], "METHOD-VALUE") {
				t.Errorf("problems %v; want one METHOD-VALUE", probs)
			}
		})
		t.Run("method value in a package-level var fails", func(t *testing.T) {
			_, probs := scan(t, "package p\nvar f = e.GetChunk\n")
			if len(probs) != 1 || !strings.HasPrefix(probs[0], "METHOD-VALUE") {
				t.Errorf("problems %v; want one METHOD-VALUE", probs)
			}
		})
		t.Run("entity.Search is a type, not a site", func(t *testing.T) {
			keys, probs := scan(t, "package p\nimport \"ragflow/internal/entity\"\nfunc F() { _ = entity.Search{} }\n")
			if len(keys) != 0 || len(probs) != 0 {
				t.Errorf("keys %v, problems %v; want none", keys, probs)
			}
		})
		t.Run("two init functions count n across both", func(t *testing.T) {
			keys, _ := scan(t, "package p\nfunc init() { x.Search() }\nfunc init() { y.Search() }\n")
			want := "p/f.go::init::Search::1,p/f.go::init::Search::2"
			if strings.Join(keys, ",") != want {
				t.Errorf("keys %v; want %s", keys, want)
			}
		})
		t.Run("a receiver names its type, pointer and type parameters stripped", func(t *testing.T) {
			keys, _ := scan(t, "package p\nfunc (s *S[T]) M() { s.e.InsertChunks() }\n")
			if len(keys) != 1 || keys[0] != "p/f.go::S.M::InsertChunks::1" {
				t.Errorf("keys %v", keys)
			}
		})
		t.Run("a site in a package-level var func takes the variable's name", func(t *testing.T) {
			keys, _ := scan(t, "package p\nvar f = func() { e.Search() }\n")
			if len(keys) != 1 || keys[0] != "p/f.go::f::Search::1" {
				t.Errorf("keys %v", keys)
			}
		})
		t.Run("a bare engine.CompileStore statement fails", func(t *testing.T) {
			_, probs := scan(t, "package p\nimport \"ragflow/internal/engine\"\nfunc F(de E) { engine.CompileStore(de) }\n")
			if len(probs) != 1 || !strings.HasPrefix(probs[0], "DISCARDED-VIEW") {
				t.Errorf("problems %v; want one DISCARDED-VIEW", probs)
			}
		})
		t.Run("a used engine.CompileStore result passes", func(t *testing.T) {
			_, probs := scan(t, "package p\nimport \"ragflow/internal/engine\"\nfunc F(de E) E { return engine.CompileStore(de) }\n")
			if len(probs) != 0 {
				t.Errorf("problems %v; want none", probs)
			}
		})
	})
}

func mustRead(t *testing.T, p string) []byte {
	t.Helper()
	b, err := os.ReadFile(p)
	if err != nil {
		t.Fatal(err)
	}
	return b
}
