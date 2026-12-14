// classify_tests_go.go — AST-based classification of Go tests (Ginkgo/Gomega).
//
// Uses the Go standard library parser (go/parser, go/ast) to walk each *_test.go
// file, find Ginkgo It(...) blocks (calls to It with a string desc and a func
// literal), and inspect the Gomega matchers inside their bodies. A test is:
//
//   strong  — Expect(x).To(Equal(v)) / MatchError / ContainSubstring / HaveKey /
//             BeTrue/BeFalse / Panic / HaveLen(n>0) / etc.
//   weak    — Expect(x).To(BeNil()) / BeEmpty() / BeZero() / HaveLen(0)
//   assertless — an It block with no Expect call at all
//
// This is a real AST analysis (not regex), so it is robust to formatting.
//
// Build/run:  go run scripts/classify_tests_go.go <dir-with-_test.go-files>...
package main

import (
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
)

// strong / weak matcher names
var strongMatchers = map[string]bool{
	"Equal": true, "MatchError": true, "ContainSubstring": true, "HaveKey": true,
	"HaveValue": true, "BeTrue": true, "BeFalse": true, "BeNumerically": true,
	"BeTemporally": true, "ContainElement": true, "ConsistOf": true, "Panic": true,
	"HaveOccurred": true, "Or": true, "And": true, "Satisfy": true,
	"BeIdenticalTo": true, "BeEquivalentTo": true, "Succeed": true,
	"BeAssignableToTypeOf": true, "HaveKeyWithValue": true, "MatchRegexp": true,
	"MatchJSON": true,
}

var weakMatchers = map[string]bool{
	"BeNil": true, "BeEmpty": true, "BeZero": true,
}

type result struct {
	strong, weak, assertless int
}

// extract the matcher name and, for HaveLen, its integer argument (0 => weak).
func classifyExpect(call *ast.CallExpr) (strong, weak bool) {
	// call.Fun is a SelectorExpr: Expect(x).To(...)
	sel, ok := call.Fun.(*ast.SelectorExpr)
	if !ok {
		return false, false
	}
	_ = sel.Sel.Name
	// find the matcher arg: Expect(x).To(Equal(v))
	if len(call.Args) == 0 {
		return false, false
	}
	// the first arg may be a CallExpr (matcher) or Ident
	switch a := call.Args[0].(type) {
	case *ast.CallExpr:
		// To(Equal(v)) — a.Fun is Ident/Selector for the matcher
		if mf, ok := a.Fun.(*ast.Ident); ok {
			mn := mf.Name
			if mn == "HaveLen" {
				// HaveLen(0) => weak; HaveLen(n>0) => strong
				if len(a.Args) == 1 {
					if bl, ok := a.Args[0].(*ast.BasicLit); ok && bl.Kind == token.INT && bl.Value == "0" {
						return false, true
					}
				}
				return true, false
			}
			if strongMatchers[mn] {
				return true, false
			}
			if weakMatchers[mn] {
				return false, true
			}
		}
	case *ast.Ident:
		// To(BeNil) — a is Ident
		mn := a.Name
		if strongMatchers[mn] {
			return true, false
		}
		if weakMatchers[mn] {
			return false, true
		}
	}
	return false, false
}

func analyzeFile(path string) (result, error) {
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, path, nil, 0)
	if err != nil {
		return result{}, err
	}
	var r result
	ast.Inspect(f, func(n ast.Node) bool {
		// find It("...", func() { ... }) blocks
		call, ok := n.(*ast.CallExpr)
		if !ok {
			return true
		}
		ident, ok := call.Fun.(*ast.Ident)
		if !ok || (ident.Name != "It" && ident.Name != "ItAsync") {
			return true
		}
		// find the func literal argument (the body)
		var body *ast.FuncLit
		for _, a := range call.Args {
			if fl, ok := a.(*ast.FuncLit); ok {
				body = fl
			}
		}
		if body == nil {
			return true
		}
		hasExpect := false
		strong := false
		weak := false
		ast.Inspect(body, func(nn ast.Node) bool {
			c, ok := nn.(*ast.CallExpr)
			if !ok {
				return true
			}
			// Expect(...) then a chained .To/.Should/.NotTo etc.
			if sel, ok := c.Fun.(*ast.SelectorExpr); ok {
				switch sel.Sel.Name {
				case "To", "Should", "ToNot", "NotTo", "ShouldNot":
					// the receiver of the chain is Expect(x); the matcher is c.Args
					hasExpect = true
					s, w := classifyExpect(c)
					if s {
						strong = true
					}
					if w {
						weak = true
					}
				case "Expect", "ExpectWithOffset":
					hasExpect = true
				}
			}
			return true
		})
		if !hasExpect {
			r.assertless++
		} else if strong {
			r.strong++
		} else if weak {
			r.weak++
		} else {
			r.strong++ // has Expect with some matcher
		}
		return true
	})
	return r, nil
}

func main() {
	total := result{}
	for _, dir := range os.Args[1:] {
		filepath.WalkDir(dir, func(p string, d fs.DirEntry, err error) error {
			if err != nil || d.IsDir() || !strings.HasSuffix(p, "_test.go") {
				return nil
			}
			r, err := analyzeFile(p)
			if err != nil {
				return nil
			}
			total.strong += r.strong
			total.weak += r.weak
			total.assertless += r.assertless
			return nil
		})
	}
	n := total.strong + total.weak + total.assertless
	fmt.Printf("Go: total_It_blocks=%d\n", n)
	if n > 0 {
		fmt.Printf("  strong    : %d (%.1f%%)\n", total.strong, 100*float64(total.strong)/float64(n))
		fmt.Printf("  weak      : %d (%.1f%%)\n", total.weak, 100*float64(total.weak)/float64(n))
		fmt.Printf("  assertless: %d (%.1f%%)\n", total.assertless, 100*float64(total.assertless)/float64(n))
	}
}
