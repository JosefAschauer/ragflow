//go:build ignore

// gen writes unicode151.go from the CPython dump in testdata.
//
// The dump is production's interpreter observed through the str and int
// operations the package reproduces (CPython 3.13, unicodedata 15.1.0). It is
// taken read-only from the production container:
//
//	go run gen.go -probe | docker exec -i ragflow_test /ragflow-src/.venv/bin/python -I - > testdata/cpython_unicode151.txt
//	go run gen.go
//
// Run both from this directory. The second step reads only the dump.
package main

import (
	"bufio"
	"bytes"
	"flag"
	"fmt"
	"go/format"
	"log"
	"os"
	"sort"
	"strconv"
	"strings"
)

const dumpPath = "testdata/cpython_unicode151.txt"

// probe prints, for every code point c: c.lower() where it changes c;
// c.isspace(); whether int() skips c around a literal; int(c) where it is a
// digit; and the two Final_Sigma probes. CPython's handle_capital_sigma skips
// Case_Ignorable characters before it tests Cased, so the sets str.lower()
// depends on are Case_Ignorable and Cased-and-not-Case_Ignorable:
// ('A'+c+SIGMA) ends in a final sigma iff c is ignorable or cased, (c+SIGMA)
// iff c is cased and not ignorable. Last, c.isprintable(), checked against the
// categories CPython treats as not printable.
const probe = `import sys, unicodedata
N = 0x110000
SIGMA, FINAL = chr(0x3a3), chr(0x3c2)

def ranges(flags):
    out, lo = [], None
    for c in range(N):
        if flags[c] and lo is None:
            lo = c
        elif not flags[c] and lo is not None:
            out.append((lo, c - 1))
            lo = None
    if lo is not None:
        out.append((lo, N - 1))
    return out

def int_of(text):
    try:
        return int(text)
    except ValueError:
        return None

lower = {c: chr(c).lower() for c in range(N) if chr(c).lower() != chr(c)}
space = [chr(c).isspace() for c in range(N)]
int_space = [int_of(chr(c) + "5" + chr(c)) == 5 for c in range(N)]
printable = [chr(c).isprintable() for c in range(N)]
NONPRINTABLE = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp", "Zs"}
for c in range(N):
    assert printable[c] == (c == 0x20 or unicodedata.category(chr(c)) not in NONPRINTABLE), hex(c)
digit = [int_of(chr(c)) for c in range(N)]
for c in range(N):
    assert digit[c] == unicodedata.decimal(chr(c), None), hex(c)
def float_of(text):
    try:
        return float(text)
    except ValueError:
        return None
# float() skips the same whitespace and reads the same digits as int(), so
# IsNumberSpace and Decimal also serve float() (route pyFloat).
for c in range(N):
    assert (float_of(chr(c) + "5" + chr(c)) == 5.0) == int_space[c], hex(c)
    f = float_of(chr(c))
    assert (f is None) == (digit[c] is None) and (f is None or f == digit[c]), hex(c)
before_cased = [("A" + chr(c) + SIGMA).lower()[-1] == FINAL for c in range(N)]
cased = [(chr(c) + SIGMA).lower()[-1] == FINAL for c in range(N)]
ignorable = [before_cased[c] and not cased[c] for c in range(N)]
for c in range(N):
    after = ("A" + SIGMA + chr(c)).lower()[1] == FINAL
    assert after == (ignorable[c] or not cased[c]), hex(c)

print("# cpython %s unicode %s" % (sys.version.split()[0], unicodedata.unidata_version))
print("count lower %d" % len(lower))
for name, flags in (("space", space), ("intspace", int_space), ("ignorable", ignorable), ("cased", cased), ("printable", printable)):
    print("count %s %d" % (name, sum(flags)))
print("count decimal %d" % sum(d is not None for d in digit))
for c, low in sorted(lower.items()):
    print("lower %04x %s" % (c, ",".join("%04x" % ord(ch) for ch in low)))
for name, flags in (("space", space), ("intspace", int_space), ("ignorable", ignorable), ("cased", cased), ("printable", printable)):
    for lo, hi in ranges(flags):
        print("%s %04x %04x" % (name, lo, hi))
c = 0
while c < N:
    if digit[c] is None:
        c += 1
        continue
    lo = c
    while c + 1 < N and digit[c + 1] is not None and digit[c + 1] == digit[c] + 1:
        c += 1
    print("decimal %04x %04x %d" % (lo, c, digit[lo]))
    c += 1
`

type caseRange struct {
	lo, hi, stride uint32
	delta          int32
}

func main() {
	printProbe := flag.Bool("probe", false, "print the CPython probe program and exit")
	flag.Parse()
	if *printProbe {
		if _, err := os.Stdout.WriteString(probe); err != nil {
			log.Fatal(err)
		}
		return
	}
	f, err := os.Open(dumpPath)
	if err != nil {
		log.Fatal(err)
	}
	defer f.Close()
	version := ""
	type entry struct {
		c     uint32
		delta int32
	}
	var lowers []entry
	sets := map[string][][2]uint32{}
	var decimals [][3]uint32
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		fields := strings.Fields(sc.Text())
		switch {
		case len(fields) == 0:
		case fields[0] == "#":
			version = strings.Join(fields[1:], " ")
		case fields[0] == "count":
		case fields[0] == "lower":
			c := hex(fields[1])
			parts := strings.Split(fields[2], ",")
			if len(parts) != 1 {
				// U+0130 is the one multi-character lowercase; Lower spells it.
				if c != 0x130 || fields[2] != "0069,0307" {
					log.Fatalf("unexpected multi-character lowercase %s", sc.Text())
				}
				continue
			}
			lowers = append(lowers, entry{c, int32(hex(parts[0])) - int32(c)})
		case fields[0] == "decimal":
			v, err := strconv.ParseUint(fields[3], 10, 32)
			if err != nil {
				log.Fatal(err)
			}
			decimals = append(decimals, [3]uint32{hex(fields[1]), hex(fields[2]), uint32(v)})
		default:
			sets[fields[0]] = append(sets[fields[0]], [2]uint32{hex(fields[1]), hex(fields[2])})
		}
	}
	if err := sc.Err(); err != nil {
		log.Fatal(err)
	}
	if !strings.Contains(version, "unicode 15.1.0") {
		log.Fatalf("dump is %q, want unicode 15.1.0", version)
	}
	sort.Slice(lowers, func(i, j int) bool { return lowers[i].c < lowers[j].c })
	var cases []caseRange
	for _, e := range lowers {
		if n := len(cases); n > 0 {
			last := &cases[n-1]
			gap := e.c - last.hi
			if e.delta == last.delta && (gap == last.stride || (last.lo == last.hi && gap <= 2)) {
				last.hi, last.stride = e.c, gap
				continue
			}
		}
		cases = append(cases, caseRange{e.c, e.c, 1, e.delta})
	}

	var b bytes.Buffer
	fmt.Fprintf(&b, "// Code generated by gen.go from %s; DO NOT EDIT.\n\n", dumpPath)
	fmt.Fprintf(&b, "package pyvalue\n\n")
	fmt.Fprintf(&b, "// Observed on %s.\n\n", version)
	fmt.Fprintf(&b, "// lowerRanges is str.lower() of one character other than U+0130: r+delta\n// for every stride-th code point from lo to hi.\n")
	fmt.Fprintf(&b, "var lowerRanges = []caseRange{\n")
	for _, r := range cases {
		fmt.Fprintf(&b, "\t{0x%04x, 0x%04x, %d, %d},\n", r.lo, r.hi, r.stride, r.delta)
	}
	fmt.Fprintf(&b, "}\n\n")
	for _, s := range []struct{ name, key, doc string }{
		{"spaceRanges", "space", "str.isspace()"},
		{"numberSpaceRanges", "intspace", "the whitespace int() skips around a literal"},
		{"caseIgnorableRanges", "ignorable", "Case_Ignorable as str.lower()'s Final_Sigma test skips it"},
		{"casedRanges", "cased", "Cased and not Case_Ignorable: the characters str.lower()'s Final_Sigma\n// test finds cased"},
		{"printableRanges", "printable", "str.isprintable()"},
	} {
		if len(sets[s.key]) == 0 {
			log.Fatalf("dump has no %s ranges", s.key)
		}
		fmt.Fprintf(&b, "// %s is %s.\nvar %s = []runeRange{\n", s.name, s.doc, s.name)
		for _, r := range sets[s.key] {
			fmt.Fprintf(&b, "\t{0x%04x, 0x%04x},\n", r[0], r[1])
		}
		fmt.Fprintf(&b, "}\n\n")
	}
	fmt.Fprintf(&b, "// decimalRanges is int() of one character: value+(r-lo) from lo to hi.\nvar decimalRanges = []digitRange{\n")
	for _, r := range decimals {
		fmt.Fprintf(&b, "\t{0x%04x, 0x%04x, %d},\n", r[0], r[1], r[2])
	}
	fmt.Fprintf(&b, "}\n")
	src, err := format.Source(b.Bytes())
	if err != nil {
		log.Fatal(err)
	}
	if err := os.WriteFile("unicode151.go", src, 0o644); err != nil {
		log.Fatal(err)
	}
}

func hex(s string) uint32 {
	v, err := strconv.ParseUint(s, 16, 32)
	if err != nil {
		log.Fatal(err)
	}
	return uint32(v)
}
