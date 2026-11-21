package scaled_test

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"mcpbench/internal/catalog/scaled"
	"mcpbench/internal/mcp/mocktools"
	"mcpbench/internal/ollama"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

const (
	root     = "../../.."
	realPath = "catalog/v1/ten-tool.snapshot.json"
	dir      = "catalog/scaled"
)

func readRepo(t *testing.T, p string) []byte {
	t.Helper()
	b, err := os.ReadFile(filepath.Join(root, p))
	if err != nil {
		t.Fatal(err)
	}
	return b
}

var cache = map[int]scaled.Output{}

func gen(t *testing.T, n int) scaled.Output {
	t.Helper()
	if o, ok := cache[n]; ok {
		return o
	}
	o, err := scaled.Generate(context.Background(), readRepo(t, realPath), realPath, dir, scaled.DefaultSeed, n)
	if err != nil {
		t.Fatalf("generate %d: %v", n, err)
	}
	cache[n] = o
	return o
}

func realTools(t *testing.T) (map[string]index.SnapshotTool, map[string]bool) {
	s, _, err := index.ParseSnapshot(readRepo(t, realPath), index.DefaultLimits())
	if err != nil {
		t.Fatal(err)
	}
	m, ids := map[string]index.SnapshotTool{}, map[string]bool{}
	for _, tl := range s.Tools {
		m[tl.ID], ids[tl.ID] = tl, true
	}
	return m, ids
}

func TestDeterministicSameSeedSameBytes(t *testing.T) {
	for _, n := range scaled.Sizes {
		a := gen(t, n)
		b, err := scaled.Generate(context.Background(), readRepo(t, realPath), realPath, dir, scaled.DefaultSeed, n)
		if err != nil {
			t.Fatal(err)
		}
		if !bytes.Equal(a.Snapshot, b.Snapshot) || !bytes.Equal(a.Mocks, b.Mocks) || !bytes.Equal(a.Index, b.Index) ||
			!bytes.Equal(a.Manifest, b.Manifest) {
			t.Fatalf("size %d: regeneration differs", n)
		}
	}
	other, err := scaled.Generate(context.Background(), readRepo(t, realPath), realPath, dir, scaled.DefaultSeed+1, 100)
	if err != nil {
		t.Fatal(err)
	}
	if bytes.Equal(other.Snapshot, gen(t, 100).Snapshot) {
		t.Fatal("a different seed produced the same 100-tool snapshot")
	}
}

func TestCommittedFilesMatchRegeneration(t *testing.T) {
	for _, n := range scaled.Sizes {
		o := gen(t, n)
		sp, mp, ip, fp := scaled.Paths(dir, n)
		for p, want := range map[string][]byte{sp: o.Snapshot, mp: o.Mocks, ip: o.Index, fp: o.Manifest} {
			if !bytes.Equal(readRepo(t, p), want) {
				t.Errorf("%s differs from regeneration; run the manifest build_command", p)
			}
		}
		t.Logf("size=%d snapshot_bytes=%d mocks_bytes=%d index_bytes=%d manifest_bytes=%d",
			n, len(o.Snapshot), len(o.Mocks), len(o.Index), len(o.Manifest))
	}
}

func TestSizeTenIsRealCatalog(t *testing.T) {
	o := gen(t, 10)
	if !bytes.Equal(o.Snapshot, readRepo(t, realPath)) {
		t.Fatal("10.snapshot.json is not the real ten-tool snapshot")
	}
	if !bytes.Equal(o.Index, readRepo(t, "catalog/v1/ten-tool.dev-index.json")) {
		t.Fatal("10.dev-index.json differs from catalog/v1/ten-tool.dev-index.json")
	}
}

func TestRealTenByteIdenticalInEverySize(t *testing.T) {
	want, _ := realTools(t)
	_, realSHA, err := scaled.RealSubset(readRepo(t, realPath))
	if err != nil {
		t.Fatal(err)
	}
	for _, n := range scaled.Sizes {
		s, _, err := index.ParseSnapshot(gen(t, n).Snapshot, index.DefaultLimits())
		if err != nil {
			t.Fatal(err)
		}
		found := 0
		for _, tl := range s.Tools {
			w, ok := want[tl.ID]
			if !ok {
				continue
			}
			found++
			if tl.Description != w.Description || tl.Domain != w.Domain || tl.Permission != w.Permission ||
				tl.InputSchemaSHA256 != w.InputSchemaSHA256 || !bytes.Equal(tl.InputSchema, w.InputSchema) {
				t.Errorf("size %d: real tool %s changed", n, tl.ID)
			}
		}
		if found != scaled.RealCount {
			t.Errorf("size %d: %d real tools present", n, found)
		}
		var m map[string]any
		if json.Unmarshal(gen(t, n).Manifest, &m) != nil || m["real_subset_sha256"] != realSHA {
			t.Errorf("size %d: manifest real_subset_sha256 mismatch", n)
		}
	}
}

func TestSchemasValidUniqueIDsAndNesting(t *testing.T) {
	_, realIDs := realTools(t)
	lim := index.DefaultLimits()
	prev := map[string]index.SnapshotTool{}
	realDesc := map[string]bool{}
	want, _ := realTools(t)
	for _, w := range want {
		realDesc[w.Description] = true
	}
	for _, n := range scaled.Sizes {
		s, c, err := index.ParseSnapshot(gen(t, n).Snapshot, lim)
		if err != nil {
			t.Fatalf("size %d: %v", n, err)
		}
		if len(s.Tools) != n {
			t.Fatalf("size %d: %d tools", n, len(s.Tools))
		}
		ids, domains, perDomain := map[string]bool{}, map[string]bool{}, map[string]int{}
		for _, tl := range c.Tools {
			if ids[tl.ID] {
				t.Fatalf("size %d: duplicate id %s", n, tl.ID)
			}
			ids[tl.ID] = true
			if err := index.ValidateSchema(tl.InputSchema, lim.MaxSchemaBytes); err != nil {
				t.Fatalf("size %d: %s schema: %v", n, tl.ID, err)
			}
			domains[tl.Domain] = true
			if !realIDs[tl.ID] {
				perDomain[tl.Domain]++
				if realDesc[tl.Description] {
					t.Errorf("distractor %s copies a real description exactly", tl.ID)
				}
				if tl.Permission != scaled.PermRead && tl.Permission != scaled.PermDraft {
					t.Errorf("%s permission %q outside the ACL model", tl.ID, tl.Permission)
				}
			}
		}
		if len(domains) != 5 {
			t.Errorf("size %d: domains %v, want the five core domains", n, domains)
		}
		for d, k := range perDomain {
			if gen := n - scaled.RealCount; gen > 0 && (k < gen/5-1 || k > gen/5+1) {
				t.Errorf("size %d: domain %s has %d distractors", n, d, k)
			}
		}
		for id, tl := range prev { // strict superset of the previous size, tools unchanged
			found := false
			for _, x := range s.Tools {
				if x.ID == id {
					found = bytes.Equal(x.InputSchema, tl.InputSchema) && x.Description == tl.Description
				}
			}
			if !found {
				t.Errorf("size %d does not contain %s unchanged", n, id)
			}
		}
		prev = map[string]index.SnapshotTool{}
		for _, x := range s.Tools {
			prev[x.ID] = x
		}
	}
	// Deliberate near-duplicates of real tools are present already at size 100.
	s, _, _ := index.ParseSnapshot(gen(t, 100).Snapshot, lim)
	near := 0
	for _, x := range s.Tools {
		if !realIDs[x.ID] && strings.HasPrefix(x.ID, "billing_") {
			near++
		}
	}
	for _, id := range []string{"billing_list_customer_accounts", "billing_prepare_draft_invoice", "billing_list_item_prices",
		"billing_list_project", "billing_list_time_entries"} {
		if _, ok := prev[id]; !ok {
			t.Errorf("near-duplicate %s missing from size 1000", id)
		}
	}
	if near < 20 {
		t.Errorf("only %d billing_* near-duplicates at size 100", near)
	}
}

func TestEveryGeneratedToolHasReadOnlyMock(t *testing.T) {
	_, realIDs := realTools(t)
	for _, n := range scaled.Sizes {
		o := gen(t, n)
		f, err := mocktools.Parse(o.Mocks)
		if err != nil {
			t.Fatalf("size %d: %v", n, err)
		}
		if f.CatalogSHA256 != o.Catalog.Hash {
			t.Fatalf("size %d: mocks bound to another catalog", n)
		}
		reg, err := mocktools.New(f, scaled.MockTools(o.Catalog), realIDs)
		if err != nil {
			t.Fatalf("size %d: %v", n, err)
		}
		if len(reg.IDs()) != n-scaled.RealCount {
			t.Fatalf("size %d: %d mocks", n, len(reg.IDs()))
		}
		for _, tl := range o.Catalog.Tools {
			if reg.Has(tl.ID) == realIDs[tl.ID] {
				t.Fatalf("size %d: %s mocked=%t real=%t", n, tl.ID, reg.Has(tl.ID), realIDs[tl.ID])
			}
		}
		for _, s := range f.Tools {
			if !s.ReadOnly || s.SideEffects != mocktools.SideEffectsNone {
				t.Fatalf("%s is not read-only", s.ID)
			}
			if s.Permission == scaled.PermDraft && s.Mode != mocktools.ModeMockError {
				t.Fatalf("draft-permission mock %s must be a typed mock_tool error", s.ID)
			}
		}
	}
}

func TestIndex1000WithinDefaultLimits(t *testing.T) {
	o := gen(t, 1000)
	lim := index.DefaultLimits()
	idx, err := index.Build(context.Background(), o.Catalog, embed.Dev{}, lim)
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(idx.Bytes(), o.Index) || int64(len(o.Index)) > lim.MaxIndexBytes {
		t.Fatalf("index bytes=%d limit=%d", len(o.Index), lim.MaxIndexBytes)
	}
	_, ip, _, _ := scaled.Paths(dir, 1000)
	_ = ip
	_, _, idxPath, _ := scaled.Paths(dir, 1000)
	loaded, err := index.Load(filepath.Join(root, idxPath), o.Catalog.Hash, embed.Dev{}.Identity())
	if err != nil {
		t.Fatal(err)
	}
	if err := loaded.Check(o.Catalog, embed.Dev{}.Identity()); err != nil {
		t.Fatal(err)
	}
	if len(loaded.ToolIDs()) != 1000 {
		t.Fatalf("%d tools", len(loaded.ToolIDs()))
	}
	t.Logf("index_1000_bytes=%d max_index_bytes=%d (memory after fresh admission UNRUN)", len(o.Index), lim.MaxIndexBytes)
}

func TestManifestRecordsGenerationFacts(t *testing.T) {
	for _, n := range scaled.Sizes {
		var m map[string]any
		if err := json.Unmarshal(gen(t, n).Manifest, &m); err != nil {
			t.Fatal(err)
		}
		if m["seed"] != float64(scaled.DefaultSeed) || m["generator_version"] != scaled.GeneratorVersion ||
			m["semantic_findings"] != false || m["embedder_label"] != scaled.EmbedderLabel ||
			!strings.HasPrefix(m["memory_measurement"].(string), "UNRUN") {
			t.Errorf("size %d manifest: %v", n, m)
		}
	}
}

func TestFullContextBytes(t *testing.T) {
	// Cross-check the size helper against the agent's real tool type.
	c := gen(t, 10).Catalog
	var arr []ollama.Tool
	for _, id := range sortedIDs(c) {
		tl := find(c, id)
		arr = append(arr, ollama.Tool{Type: "function", Function: ollama.Function{Name: tl.ID, Description: tl.Description,
			Parameters: json.RawMessage(tl.InputSchema)}})
	}
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	enc.Encode(arr)
	if b, _ := scaled.FullContextBytes(c, []string{scaled.PermRead, scaled.PermDraft}); b != buf.Len()-1 {
		t.Fatalf("helper %d != ollama.Tool encoding %d", b, buf.Len()-1)
	}
	const hosted = 7168 - 512
	for _, n := range scaled.Sizes {
		for _, g := range [][]string{{scaled.PermRead}, {scaled.PermRead, scaled.PermDraft}} {
			b, k := scaled.FullContextBytes(gen(t, n).Catalog, g)
			t.Logf("size=%d grants=%v tools=%d full_context_tools_bytes=%d hosted_budget_bytes=%d over=%t",
				n, g, k, b, hosted, b > hosted)
		}
	}
}

func sortedIDs(c retrieval.Catalog) []string {
	var ids []string
	for _, t := range c.Tools {
		ids = append(ids, t.ID)
	}
	for i := range ids {
		for j := i + 1; j < len(ids); j++ {
			if ids[j] < ids[i] {
				ids[i], ids[j] = ids[j], ids[i]
			}
		}
	}
	return ids
}

func find(c retrieval.Catalog, id string) retrieval.Tool {
	for _, t := range c.Tools {
		if t.ID == id {
			return t
		}
	}
	return retrieval.Tool{}
}
