// verify_dimensions_go.go — Five static verification dimensions for Go tests.
//
// Mirrors scripts/verify_dimensions.py for the Go (Ginkgo/Gomega) corpus.
// For each Ginkgo It(...) block we walk its body and detect five dimensions,
// each a cheap static proxy for a dynamic signal measured in the paper:
//
//   state_field    — Expect(x.Field).To(Equal(v)): the assertion inspects a
//                    *field of the result*, not just the object's truthiness.
//   boundary       — HaveLen(0)/BeEmpty/BeZero, Equal(0|1|""|nil), len(x)±1,
//                    or a [0]/[1] index.
//   negative       — the test expects an error: HaveOccurred/MatchError/Panic,
//                    or ShouldNot(Succeed()).
//   property_based — gopter/rapid/testing.quick usage (rare in Ginkgo).
//   output_assert  — Expect(f(x)).To(Equal(v)): asserts the *return value* of a
//                    call, not just a mock side-effect.
//
// Build/run:  go run scripts/verify_dimensions_go.go <dir-with-_test.go>...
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

// value matchers that check a specific value (vs presence-only)
var valueMatchers = map[string]bool{
	"Equal": true, "MatchError": true, "ContainSubstring": true, "HaveKey": true,
	"HaveValue": true, "BeNumerically": true, "BeTemporally": true,
	"ContainElement": true, "ConsistOf": true, "BeTrue": true, "BeFalse": true,
	"BeIdenticalTo": true, "BeEquivalentTo": true, "HaveKeyWithValue": true,
	"MatchRegexp": true, "MatchJSON": true, "HaveLen": true,
}

// error-path matchers (negative dimension)
var errorMatchers = map[string]bool{
	"HaveOccurred": true, "MatchError": true, "Panic": true,
}

type dims struct{ stateField, boundary, negative, propertyBased, outputAssert bool }

// extract matcher name from an Expect(x).To(Matcher(...)) chain.
func matcherName(call *ast.CallExpr) string {
	if len(call.Args) == 0 {
		return ""
	}
	switch a := call.Args[0].(type) {
	case *ast.CallExpr:
		if id, ok := a.Fun.(*ast.Ident); ok {
			return id.Name
		}
	case *ast.Ident:
		return a.Name
	}
	return ""
}

func firstArgIs(call *ast.CallExpr, kind func(ast.Expr) bool) bool {
	if len(call.Args) == 0 {
		return false
	}
	// Expect(x) is the *receiver*; the matcher is args[0]. We want the arg of Expect,
	// which is on the *base* of the selector chain. Simpler: inspect the whole chain.
	return false
}

// isFieldAccess reports whether e is a SelectorExpr (x.Field).
func isFieldAccess(e ast.Expr) bool {
	_, ok := e.(*ast.SelectorExpr)
	return ok
}

// isCallExpr reports whether e is a CallExpr (a function result).
func isCallExpr(e ast.Expr) bool {
	_, ok := e.(*ast.CallExpr)
	return ok
}

// isIntLit reports whether e is an integer literal with the given value.
func isIntLit(e ast.Expr, v int) bool {
	bl, ok := e.(*ast.BasicLit)
	return ok && bl.Kind == token.INT && bl.Value == fmt.Sprint(v)
}

// isEmptyLit reports whether e is an "empty" literal: nil, "", 0, or empty comp literal.
func isEmptyLit(e ast.Expr) bool {
	if id, ok := e.(*ast.Ident); ok && id.Name == "nil" {
		return true
	}
	if bl, ok := e.(*ast.BasicLit); ok {
		return bl.Value == "\"\"" || bl.Value == "0" || bl.Value == "false"
	}
	if cl, ok := e.(*ast.CompositeLit); ok {
		return len(cl.Elts) == 0
	}
	return false
}

// hasLenPlusMinusOne reports whether e contains len(x)±1 or x[0]/x[1].
func hasBoundaryExpr(e ast.Expr) bool {
	found := false
	ast.Inspect(e, func(n ast.Node) bool {
		switch nn := n.(type) {
		case *ast.BinaryExpr:
			if nn.Op == token.ADD || nn.Op == token.SUB {
				// len(x) ± 1
				if call, ok := nn.X.(*ast.CallExpr); ok {
					if id, ok := call.Fun.(*ast.Ident); ok && id.Name == "len" && isIntLit(nn.Y, 1) {
						found = true
					}
				}
			}
		case *ast.IndexExpr:
			if isIntLit(nn.Index, 0) || isIntLit(nn.Index, 1) {
				found = true
			}
		}
		return !found
	})
	return found
}

// subjectOf returns the argument inside Expect(x): the *actual* expression the
// assertion is about (a field access, a call result, an error var, ...).
// For Expect(x).To(...), c.Fun is a SelectorExpr whose X is Expect(x); we
// unwrap that call and return its first argument.
func subjectOf(sel *ast.SelectorExpr) ast.Expr {
	if call, ok := sel.X.(*ast.CallExpr); ok && len(call.Args) > 0 {
		return call.Args[0]
	}
	return sel.X
}

func analyzeIt(body *ast.FuncLit) dims {
	var d dims
	ast.Inspect(body, func(n ast.Node) bool {
		c, ok := n.(*ast.CallExpr)
		if !ok {
			return true
		}
		sel, ok := c.Fun.(*ast.SelectorExpr)
		if !ok {
			return true
		}
		polarity := sel.Sel.Name // "To" | "Should" | "ToNot" | "NotTo" | "ShouldNot"
		negated := polarity == "ToNot" || polarity == "NotTo" || polarity == "ShouldNot"
		switch polarity {
		case "To", "Should", "ToNot", "NotTo", "ShouldNot":
		default:
			return true
		}
		mn := matcherName(c)
		subject := subjectOf(sel)

		// negative: expecting an error only when the matcher asserts failure.
		// MatchError / Panic always expect failure; HaveOccurred is failure only
		// in positive polarity (Expect(err).To(HaveOccurred())), NOT the common
		// happy-path Expect(err).NotTo(HaveOccurred()).
		if mn == "MatchError" || mn == "Panic" {
			d.negative = true
		} else if mn == "HaveOccurred" && !negated {
			d.negative = true
		}

		// boundary: HaveLen(0), BeEmpty, BeZero, Equal(0|""|nil), len±1, [0]/[1]
		if mn == "BeEmpty" || mn == "BeZero" {
			d.boundary = true
		}
		if mn == "HaveLen" && len(c.Args) == 1 {
			if inner, ok := c.Args[0].(*ast.CallExpr); ok && len(inner.Args) == 1 && isIntLit(inner.Args[0], 0) {
				d.boundary = true
			}
		}
		if mn == "Equal" && len(c.Args) == 1 {
			if inner, ok := c.Args[0].(*ast.CallExpr); ok && len(inner.Args) == 1 {
				if isEmptyLit(inner.Args[0]) || hasBoundaryExpr(inner.Args[0]) {
					d.boundary = true
				}
			}
		}
		if hasBoundaryExpr(subject) {
			d.boundary = true
		}

		// state-field: the assertion's subject is a field access x.Field
		if isFieldAccess(subject) {
			d.stateField = true
		}

		// output-assert: the subject is the return value of a call f(x)
		if valueMatchers[mn] && isCallExpr(subject) {
			d.outputAssert = true
		}
		return true
	})
	return d
}

func analyzeFile(path string) ([]dims, error) {
	fset := token.NewFileSet()
	f, err := parser.ParseFile(fset, path, nil, 0)
	if err != nil {
		return nil, err
	}
	var out []dims
	// property-based: any import of quick/rapid/gopter
	hasProp := false
	for _, imp := range f.Imports {
		p := strings.Trim(imp.Path.Value, "\"")
		if strings.Contains(p, "gopter") || strings.Contains(p, "rapid") ||
			strings.Contains(p, "testing/quick") {
			hasProp = true
		}
	}

	ast.Inspect(f, func(n ast.Node) bool {
		call, ok := n.(*ast.CallExpr)
		if !ok {
			return true
		}
		ident, ok := call.Fun.(*ast.Ident)
		if !ok || (ident.Name != "It" && ident.Name != "ItAsync") {
			return true
		}
		var body *ast.FuncLit
		for _, a := range call.Args {
			if fl, ok := a.(*ast.FuncLit); ok {
				body = fl
			}
		}
		if body == nil {
			return true
		}
		d := analyzeIt(body)
		if hasProp {
			d.propertyBased = true
		}
		out = append(out, d)
		return true
	})
	return out, nil
}

func main() {
	var total int
	var agg dims
	for _, dir := range os.Args[1:] {
		filepath.WalkDir(dir, func(p string, d fs.DirEntry, err error) error {
			if err != nil || d.IsDir() || !strings.HasSuffix(p, "_test.go") {
				return nil
			}
			ds, err := analyzeFile(p)
			if err != nil {
				return nil
			}
			for _, dd := range ds {
				total++
				if dd.stateField {
					agg.stateField = true
				}
				if dd.boundary {
					agg.boundary = true
				}
				if dd.negative {
					agg.negative = true
				}
				if dd.propertyBased {
					agg.propertyBased = true
				}
				if dd.outputAssert {
					agg.outputAssert = true
				}
				// per-file bool won't accumulate; use counters below
			}
			_ = total
			return nil
		})
	}

	// redo with counters (the bool agg above is wrong for counting)
	total = 0
	var sf, bd, ng, pb, oa int
	for _, dir := range os.Args[1:] {
		filepath.WalkDir(dir, func(p string, d fs.DirEntry, err error) error {
			if err != nil || d.IsDir() || !strings.HasSuffix(p, "_test.go") {
				return nil
			}
			ds, err := analyzeFile(p)
			if err != nil {
				return nil
			}
			for _, dd := range ds {
				total++
				if dd.stateField {
					sf++
				}
				if dd.boundary {
					bd++
				}
				if dd.negative {
					ng++
				}
				if dd.propertyBased {
					pb++
				}
				if dd.outputAssert {
					oa++
				}
			}
			return nil
		})
	}
	pct := func(n int) float64 {
		if total == 0 {
			return 0
		}
		return 100 * float64(n) / float64(total)
	}
	fmt.Printf("Go: total_It_blocks=%d\n", total)
	fmt.Printf("  state_field   : %d (%.1f%%)\n", sf, pct(sf))
	fmt.Printf("  boundary      : %d (%.1f%%)\n", bd, pct(bd))
	fmt.Printf("  negative      : %d (%.1f%%)\n", ng, pct(ng))
	fmt.Printf("  property_based: %d (%.1f%%)\n", pb, pct(pb))
	fmt.Printf("  output_assert : %d (%.1f%%)\n", oa, pct(oa))
}
