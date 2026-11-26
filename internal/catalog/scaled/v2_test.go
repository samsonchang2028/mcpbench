package scaled_test

import (
	"bytes"
	"context"
	"encoding/json"
	"strings"
	"testing"
	"unicode"

	"mcpbench/internal/catalog/scaled"
	"mcpbench/internal/mcp/mocktools"
	"mcpbench/internal/retrieval/hierarchical"
	"mcpbench/internal/retrieval/index"
)

const dirV2 = "catalog/scaled-v2"

var cacheV2 = map[int]scaled.Output{}

func genV2(t *testing.T, n int) scaled.Output {
	t.Helper()
	if o, ok := cacheV2[n]; ok {
		return o
	}
	o, err := scaled.GenerateV2(context.Background(), readRepo(t, realPath), realPath, dirV2, scaled.DefaultSeedV2, n)
	if err != nil {
		t.Fatalf("generate v2 %d: %v", n, err)
	}
	cacheV2[n] = o
	return o
}

func sequenceV2(t *testing.T, n int) []scaled.GeneratedV2 {
	t.Helper()
	_, real := realTools(t)
	gs, err := scaled.DistractorsV2(scaled.DefaultSeedV2, n, real)
	if err != nil {
		t.Fatal(err)
	}
	return gs
}

func TestV2CommittedFilesMatchRegeneration(t *testing.T) {
	for _, n := range scaled.Sizes {
		o := genV2(t, n)
		sp, mp, ip, fp := scaled.Paths(dirV2, n)
		for _, f := range []struct {
			p string
			b []byte
		}{{sp, o.Snapshot}, {mp, o.Mocks}, {ip, o.Index}, {fp, o.Manifest}} {
			if !bytes.Equal(readRepo(t, f.p), f.b) {
				t.Errorf("%s differs from regeneration", f.p)
			}
		}
	}
}

func TestV2DeterministicAndSizeTenIsReal(t *testing.T) {
	a := genV2(t, 100)
	b, err := scaled.GenerateV2(context.Background(), readRepo(t, realPath), realPath, dirV2, scaled.DefaultSeedV2, 100)
	if err != nil || !bytes.Equal(a.Snapshot, b.Snapshot) || !bytes.Equal(a.Mocks, b.Mocks) || !bytes.Equal(a.Manifest, b.Manifest) {
		t.Fatalf("v2 generation not deterministic: %v", err)
	}
	// Size 10 is the real ten tools with the v2 description overlay: its own
	// catalog identity, never the v1 snapshot bytes.
	s10, c10, err := index.ParseSnapshot(genV2(t, 10).Snapshot, index.DefaultLimits())
	if err != nil || len(c10.Tools) != 10 || s10.CatalogID != "billing-breadth-10" || bytes.Equal(genV2(t, 10).Snapshot, readRepo(t, realPath)) {
		t.Fatalf("v2 size 10: %v %s", err, s10.CatalogID)
	}
	if bytes.Equal(genV2(t, 100).Snapshot, gen(t, 100).Snapshot) {
		t.Fatal("v2 size 100 equals v1")
	}
	other, err := scaled.GenerateV2(context.Background(), readRepo(t, realPath), realPath, dirV2, scaled.DefaultSeedV2+1, 100)
	if err != nil || bytes.Equal(other.Snapshot, a.Snapshot) {
		t.Fatal("seed does not change v2 output")
	}
}

func TestV2NestingAndRealSubset(t *testing.T) {
	realByID, _ := realTools(t)
	long := sequenceV2(t, 990)
	for _, n := range []int{0, 1, 9, 10, 90, 500, 990} {
		short := sequenceV2(t, n)
		for i := range short {
			if short[i].Tool.ID != long[i].Tool.ID || !bytes.Equal(short[i].Tool.InputSchema, long[i].Tool.InputSchema) ||
				short[i].Tool.Description != long[i].Tool.Description || short[i].Kind != long[i].Kind {
				t.Fatalf("prefix %d differs at %d", n, i)
			}
		}
	}
	ids := map[int]map[string]bool{}
	for _, n := range scaled.Sizes {
		o := genV2(t, n)
		ids[n] = map[string]bool{}
		s, _, err := index.ParseSnapshot(o.Snapshot, index.DefaultLimits())
		if err != nil || len(s.Tools) != n {
			t.Fatalf("size %d: %v", n, err)
		}
		for _, tl := range s.Tools {
			ids[n][tl.ID] = true
			if r, ok := realByID[tl.ID]; ok {
				// Everything but the description is the frozen real tool; the
				// description is exactly the v2 overlay.
				want := r
				want.Description = scaled.RealDescriptionsV2[tl.ID]
				a, _ := json.Marshal(want)
				b, _ := json.Marshal(tl)
				if !bytes.Equal(a, b) || want.Description == "" || want.Description == r.Description {
					t.Errorf("size %d: real tool %s differs from overlay of the frozen tool", n, tl.ID)
				}
			}
		}
		for id := range realByID {
			if !ids[n][id] {
				t.Errorf("size %d lacks real tool %s", n, id)
			}
		}
	}
	for id := range ids[10] {
		if !ids[100][id] {
			t.Errorf("10 ⊄ 100: %s", id)
		}
	}
	for id := range ids[100] {
		if !ids[1000][id] {
			t.Errorf("100 ⊄ 1000: %s", id)
		}
	}
}

func TestV2RatioEveryPrefix(t *testing.T) {
	gs := sequenceV2(t, scaled.MaxDistractors)
	near := 0
	breadth := map[string]int{}
	breadthDomains := map[string]bool{}
	for _, d := range scaled.BreadthDomainIDs() {
		breadthDomains[d] = true
	}
	for m := 1; m <= len(gs); m++ {
		g := gs[m-1]
		switch g.Kind {
		case scaled.KindNearDuplicate:
			near++
			if breadthDomains[g.Tool.Domain] {
				t.Fatalf("near-duplicate %s in breadth domain", g.Tool.ID)
			}
		case scaled.KindBreadth:
			breadth[g.Tool.Domain]++
			if !breadthDomains[g.Tool.Domain] {
				t.Fatalf("breadth tool %s in domain %s", g.Tool.ID, g.Tool.Domain)
			}
		default:
			t.Fatalf("kind %q", g.Kind)
		}
		// Within ±1 tool of 10 % in every prefix.
		if d := float64(near) - float64(m)/10; d > 1 || d < -1 {
			t.Fatalf("prefix %d: %d near-duplicates", m, near)
		}
		// Breadth round-robin: domain counts differ by at most one.
		lo, hi := m, 0
		for d := range breadthDomains {
			lo, hi = min(lo, breadth[d]), max(hi, breadth[d])
		}
		if hi-lo > 1 {
			t.Fatalf("prefix %d: breadth domain spread %d..%d", m, lo, hi)
		}
	}
	for _, c := range []struct{ size, near, breadth int }{{100, 9, 81}, {1000, 99, 891}} {
		n, b := 0, 0
		for _, g := range gs[:c.size-scaled.RealCount] {
			if g.Kind == scaled.KindNearDuplicate {
				n++
			} else {
				b++
			}
		}
		if n != c.near || b != c.breadth {
			t.Errorf("size %d: %d near-duplicates + %d breadth, want %d + %d", c.size, n, b, c.near, c.breadth)
		}
	}
	// Curated near-copies come first, spread over the five billing domains.
	first := map[string]bool{}
	for _, g := range gs[:50] {
		if g.Kind == scaled.KindNearDuplicate {
			first[g.Tool.Domain] = true
		}
	}
	if len(first) != 5 {
		t.Errorf("first five near-duplicates cover %d billing domains", len(first))
	}
	if gs[scaled.NearDupEvery-1].Tool.ID != "billing_list_customer" {
		t.Errorf("first near-duplicate %s is not the first curated v1 near-copy", gs[scaled.NearDupEvery-1].Tool.ID)
	}
}

func TestV2IDsUniqueBoundedAndPermissions(t *testing.T) {
	o := genV2(t, 1000)
	_, real := realTools(t)
	s, _, err := index.ParseSnapshot(o.Snapshot, index.DefaultLimits())
	if err != nil {
		t.Fatal(err)
	}
	seen := map[string]bool{}
	kinds := map[string]string{}
	for _, g := range sequenceV2(t, 990) {
		kinds[g.Tool.ID] = g.Kind
	}
	for _, tl := range s.Tools {
		if seen[tl.ID] || len(tl.ID) > 64 {
			t.Fatalf("id %q duplicate or over 64 chars", tl.ID)
		}
		seen[tl.ID] = true
		switch {
		case real[tl.ID]:
			if tl.Permission != scaled.PermRead && tl.Permission != scaled.PermDraft {
				t.Errorf("real %s permission %s", tl.ID, tl.Permission)
			}
		case kinds[tl.ID] == scaled.KindBreadth:
			if tl.Permission != scaled.PermWorkspaceRead {
				t.Errorf("breadth %s permission %s", tl.ID, tl.Permission)
			}
		case kinds[tl.ID] == scaled.KindNearDuplicate:
			if tl.Permission != scaled.PermRead && tl.Permission != scaled.PermDraft {
				t.Errorf("near-duplicate %s permission %s", tl.ID, tl.Permission)
			}
		default:
			t.Errorf("unclassified tool %s", tl.ID)
		}
	}
}

// words splits text into lower-case letter runs (underscores separate words).
func words(s string) []string {
	return strings.FieldsFunc(strings.ToLower(s), func(r rune) bool { return !unicode.IsLetter(r) })
}

func TestV2BreadthNeverUsesBillingNouns(t *testing.T) {
	for _, g := range sequenceV2(t, 990) {
		if g.Kind != scaled.KindBreadth {
			continue
		}
		var schema struct {
			Properties map[string]json.RawMessage `json:"properties"`
		}
		if err := json.Unmarshal(g.Tool.InputSchema, &schema); err != nil {
			t.Fatal(err)
		}
		texts := []string{g.Tool.ID, g.Tool.Description, g.Tool.Domain}
		for p := range schema.Properties {
			texts = append(texts, p)
		}
		for _, txt := range texts {
			lower := strings.ToLower(txt)
			for _, noun := range scaled.BillingNouns {
				if strings.Contains(lower, noun) {
					t.Fatalf("breadth tool %s uses billing noun %q in %q", g.Tool.ID, noun, txt)
				}
			}
			for _, w := range words(txt) {
				if w == "billing" || w == "bill" {
					t.Fatalf("breadth tool %s uses %q", g.Tool.ID, w)
				}
			}
		}
	}
}

func TestV2EveryGeneratedToolHasReadOnlyMock(t *testing.T) {
	_, real := realTools(t)
	for _, n := range scaled.Sizes {
		o := genV2(t, n)
		f, err := mocktools.Parse(o.Mocks)
		if err != nil {
			t.Fatal(err)
		}
		reg, err := mocktools.New(f, scaled.MockTools(o.Catalog), real)
		if err != nil {
			t.Fatalf("size %d: %v", n, err)
		}
		if len(reg.IDs()) != n-scaled.RealCount {
			t.Fatalf("size %d: %d mocks", n, len(reg.IDs()))
		}
		for _, s := range f.Tools {
			if !s.ReadOnly || s.SideEffects != mocktools.SideEffectsNone {
				t.Fatalf("%s not read-only", s.ID)
			}
			if s.Permission == scaled.PermWorkspaceRead {
				// A breadth mock is denied without workspace:read, even to the drafter's billing grants.
				if _, err := reg.Call([]string{scaled.PermRead, scaled.PermDraft}, s.ID, json.RawMessage(`{}`)); err == nil ||
					!strings.Contains(err.Error(), "authorization_denied") {
					t.Fatalf("%s callable without workspace:read: %v", s.ID, err)
				}
			}
		}
	}
}

func TestV2ManifestRecordsMixAndFullContext(t *testing.T) {
	for _, c := range []struct{ size, near, breadth int }{{10, 0, 0}, {100, 9, 81}, {1000, 99, 891}} {
		o := genV2(t, c.size)
		var m struct {
			GeneratorVersion string   `json:"generator_version"`
			Seed             uint64   `json:"seed"`
			BreadthDomains   []string `json:"breadth_domains"`
			Domains          []string `json:"domains"`
			DistractorMix    struct {
				NearDuplicates int `json:"near_duplicates"`
				BreadthTools   int `json:"breadth_tools"`
			} `json:"distractor_mix"`
			FullContext []scaled.FullContextV2 `json:"full_context"`
		}
		if err := json.Unmarshal(o.Manifest, &m); err != nil {
			t.Fatal(err)
		}
		if m.GeneratorVersion != "2" || m.Seed != scaled.DefaultSeedV2 || len(m.BreadthDomains) != 15 ||
			m.DistractorMix.NearDuplicates != c.near || m.DistractorMix.BreadthTools != c.breadth || len(m.FullContext) != 2 {
			t.Fatalf("size %d manifest: %+v", c.size, m)
		}
		if c.size == 1000 && len(m.Domains) != 20 {
			t.Errorf("size 1000 has %d domains", len(m.Domains))
		}
		for i, p := range scaled.PrincipalsV2() {
			b, n := scaled.FullContextBytes(o.Catalog, p.Grants)
			if fc := m.FullContext[i]; fc.Principal != p.Name || fc.ToolsArrayBytes != b || fc.Tools != n || fc.EstimatedTokens != (b+3)/4 {
				t.Errorf("size %d %s: %+v (bytes %d tools %d)", c.size, p.Name, fc, b, n)
			}
		}
	}
}

func TestV2BreadthDescriptionsAndLength(t *testing.T) {
	ds := scaled.BreadthDomainDescriptions()
	if len(ds) != 15 {
		t.Fatalf("%d breadth domains", len(ds))
	}
	total, n := 0, 0
	for _, g := range sequenceV2(t, 990) {
		if g.Kind == scaled.KindBreadth {
			total += len(g.Tool.Description)
			n++
			if len(g.Tool.Description) > 120 || !strings.HasSuffix(g.Tool.Description, ".") {
				t.Fatalf("breadth description %q", g.Tool.Description)
			}
		}
	}
	if mean := total / n; mean < 40 || mean > 80 {
		t.Errorf("mean breadth description length %d", mean)
	}
}

func TestV2RealOverlayRecorded(t *testing.T) {
	if len(scaled.RealDescriptionsV2) != 10 {
		t.Fatal("overlay must cover the ten real tools")
	}
	for _, n := range scaled.Sizes {
		var m struct {
			Overlay struct {
				SHA256 string `json:"sha256"`
			} `json:"real_description_overlay"`
		}
		if err := json.Unmarshal(genV2(t, n).Manifest, &m); err != nil || m.Overlay.SHA256 != scaled.RealDescriptionOverlayV2SHA256() {
			t.Fatalf("size %d overlay hash: %v %+v", n, err, m)
		}
	}
	// v1 generation is untouched by the overlay.
	if bytes.Contains(gen(t, 100).Snapshot, []byte(scaled.RealDescriptionsV2["billing_list_items"])) {
		t.Fatal("v1 catalog carries a v2 description")
	}
}

func TestV2BreadthDescriptionsEqualProtocolDomains(t *testing.T) {
	got := scaled.BreadthDomainDescriptions()
	for _, d := range hierarchical.BreadthDomains() {
		if got[d.ID] != d.Description {
			t.Errorf("breadth domain %s: generator %q, protocol %q", d.ID, got[d.ID], d.Description)
		}
	}
	if len(got) != len(hierarchical.BreadthDomains()) {
		t.Fatal("breadth domain sets differ")
	}
}
