package main

import (
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"os"
	"strings"
)

var verbs = map[string]bool{"CreateChunkStore": true, "InsertChunks": true, "UpdateChunks": true, "DeleteChunks": true, "DropChunkStore": true, "ChunkStoreExists": true, "Search": true, "GetChunk": true}
var helpers = map[string]bool{"Get": true, "WalkRows": true, "VisitChunkGroups": true, "CompileStore": true}

func main() {
	root := os.Args[1]
	for _, rel := range os.Args[2:] {
		fs := token.NewFileSet()
		f, err := parser.ParseFile(fs, root+"/"+rel, nil, parser.ParseComments)
		if err != nil {
			fmt.Fprintln(os.Stderr, err)
			continue
		}
		for _, d := range f.Decls {
			name := ""
			var body ast.Node
			switch dd := d.(type) {
			case *ast.FuncDecl:
				name = dd.Name.Name
				if dd.Recv != nil && len(dd.Recv.List) > 0 {
					t := dd.Recv.List[0].Type
					if s, ok := t.(*ast.StarExpr); ok {
						t = s.X
					}
					if ix, ok := t.(*ast.IndexExpr); ok {
						t = ix.X
					}
					if id, ok := t.(*ast.Ident); ok {
						name = id.Name + "." + name
					}
				}
				body = dd
			case *ast.GenDecl:
				for _, sp := range dd.Specs {
					if vs, ok := sp.(*ast.ValueSpec); ok {
						for i, v := range vs.Values {
							_ = i
							nm := "?"
							if i < len(vs.Names) {
								nm = vs.Names[i].Name
							}
							emit(fs, rel, nm, v)
						}
					}
				}
				continue
			}
			emit(fs, rel, name, body)
		}
	}
}

func emit(fs *token.FileSet, rel, fn string, n ast.Node) {
	cnt := map[string]int{}
	ast.Inspect(n, func(x ast.Node) bool {
		switch e := x.(type) {
		case *ast.CallExpr:
			if sel, ok := e.Fun.(*ast.SelectorExpr); ok {
				v := sel.Sel.Name
				tag := ""
				if id, ok := sel.X.(*ast.Ident); ok && id.Name == "engine" && helpers[v] {
					tag = "engine." + v
				} else if verbs[v] {
					tag = v
				}
				if tag != "" {
					cnt[tag]++
					fmt.Printf("%s|%s|%s|%d\t%d\n", rel, fn, tag, cnt[tag], fs.Position(sel.Sel.Pos()).Line)
				}
			}
		case *ast.SelectorExpr:
			// method values: selector of verb not used as call Fun
		}
		return true
	})
	// method values
	ast.Inspect(n, func(x ast.Node) bool {
		if c, ok := x.(*ast.CallExpr); ok {
			for _, a := range c.Args {
				if s, ok := a.(*ast.SelectorExpr); ok && (verbs[s.Sel.Name] || (helpers[s.Sel.Name] && strings.HasPrefix(fmt.Sprint(s.X), "engine"))) {
					fmt.Printf("METHODVALUE %s %s %d\n", rel, s.Sel.Name, fs.Position(s.Pos()).Line)
				}
			}
		}
		if as, ok := x.(*ast.AssignStmt); ok {
			for _, r := range as.Rhs {
				if s, ok := r.(*ast.SelectorExpr); ok && verbs[s.Sel.Name] {
					fmt.Printf("METHODVALUE %s %s %d\n", rel, s.Sel.Name, fs.Position(s.Pos()).Line)
				}
			}
		}
		return true
	})
}
