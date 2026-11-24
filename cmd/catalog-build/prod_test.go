package main

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const campaignTasks = "eval/fixtures/v1/tasks/*.json,contracts/v1/*task*.example.json,eval/fixtures/heldout-v1/tasks/*.json"

var prodSpecs = []string{"catalog/v1/ten-tool", "catalog/scaled/10", "catalog/scaled/100", "catalog/scaled/1000"}

// Every committed production index rebuilds byte-for-byte from its committed
// vectors file and inputs regenerated from the snapshot and development tasks.
func TestCommittedProdArtifactsReproduce(t *testing.T) {
	t.Chdir(root) // task globs and manifest paths are repo-relative
	dir := t.TempDir()
	for _, p := range prodSpecs {
		// Campaign indexes (T039 Addendum A) were built with the registered held-out
		// prompts; they reproduce only through the same preregistration gate.
		var mf manifest
		mraw, _ := os.ReadFile(p + ".prod-index.manifest.json")
		if err := json.Unmarshal(mraw, &mf); err != nil {
			t.Fatal(err)
		}
		gate := []string{}
		queries := 4
		if strings.HasPrefix(mf.HeldOutQueries, "included:") {
			gate = []string{"--tasks", campaignTasks, "--held-out-after", "docs/benchmark/PREREGISTRATION.md"}
			queries = 7
		}
		with := func(args ...string) []string { return append(args, gate...) }
		if code, out := runCLI(t, with("verify", "--index", p+".prod-index.json", "--catalog", p+".snapshot.json", "--embedder", "prod",
			"--vectors", p+".prod-vectors.json", "--manifest", p+".prod-index.manifest.json")...); code != 0 {
			t.Fatalf("verify %s: %d %s", p, code, out)
		}
		out := filepath.Join(dir, filepath.Base(p)+".json")
		if code, msg := runCLI(t, with("build", "--catalog", p+".snapshot.json", "--embedder", "prod", "--vectors", p+".prod-vectors.json",
			"--out", out)...); code != 0 {
			t.Fatal(msg)
		}
		a, _ := os.ReadFile(out)
		b, _ := os.ReadFile(p + ".prod-index.json")
		if !bytes.Equal(a, b) {
			t.Fatalf("%s.prod-index.json does not reproduce", p)
		}
		var m manifest
		raw, _ := os.ReadFile(p + ".prod-index.manifest.json")
		if err := json.Unmarshal(raw, &m); err != nil {
			t.Fatal(err)
		}
		in := filepath.Join(dir, filepath.Base(p)+".inputs.json")
		if code, msg := runCLI(t, with("embed-inputs", "--catalog", p+".snapshot.json", "--out", in)...); code != 0 {
			t.Fatal(msg)
		}
		ib, _ := os.ReadFile(in)
		if sum(ib) != m.InputsSHA256 || m.EmbedderUse != "production_precomputed_lookup" || !m.SemanticFindings ||
			m.IndexFormat != "mcpbench-index-v1-query-vectors" || len(m.Queries) != queries ||
			(queries == 4 && !strings.Contains(m.HeldOutQueries, "T039")) || (queries == 7 && !strings.Contains(m.HeldOutQueries, "PREREGISTRATION.md")) ||
			m.IndexBytes > 5<<20 {
			t.Fatalf("%s manifest: %+v", p, m)
		}
	}
}

func writeTask(t *testing.T, dir, name, id, split, prompt string) {
	t.Helper()
	b, _ := json.Marshal(map[string]any{"schema_version": 1, "task_id": id, "split": split, "prompt": prompt})
	if err := os.WriteFile(filepath.Join(dir, name), b, 0o644); err != nil {
		t.Fatal(err)
	}
}

func TestEmbedInputsDevelopmentOnly(t *testing.T) {
	dir := t.TempDir()
	writeTask(t, dir, "a.json", "dev-a", "development", "List customers.")
	writeTask(t, dir, "b.json", "dev-b", "development", "List customers.")
	writeTask(t, dir, "c.json", "secret-family", "held_out", "SECRET HELD-OUT PROMPT")
	out := filepath.Join(dir, "in.json")
	code, msg := runCLI(t, "embed-inputs", "--catalog", committed("ten-tool.snapshot.json"), "--tasks", filepath.Join(dir, "*.json"), "--out", out)
	if code != 0 || !strings.Contains(msg, `excluded task secret-family`) || !strings.Contains(msg, "excluded_tasks=1") {
		t.Fatalf("%d %s", code, msg)
	}
	raw, _ := os.ReadFile(out)
	if bytes.Contains(raw, []byte("SECRET")) {
		t.Fatal("held-out prompt leaked into inputs")
	}
	var in inputs
	if err := json.Unmarshal(raw, &in); err != nil {
		t.Fatal(err)
	}
	if len(in.Queries) != 1 || strings.Join(in.Queries[0].TaskIDs, ",") != "dev-a,dev-b" || len(in.Documents) != 10 ||
		len(in.ExcludedTasks) != 1 || in.ExcludedTasks[0].Split != "held_out" || in.HeldOutIncluded ||
		strings.Join(in.SplitsIncluded, ",") != "development" {
		t.Fatalf("%+v", in)
	}
	// Only held-out tasks: nothing to embed.
	only := t.TempDir()
	writeTask(t, only, "c.json", "secret-family", "held_out", "SECRET")
	if code, msg := runCLI(t, "embed-inputs", "--catalog", committed("ten-tool.snapshot.json"), "--tasks", filepath.Join(only, "*.json"),
		"--out", out); code != 1 {
		t.Fatalf("%d %s", code, msg)
	}
}

func TestProdBuildRefusals(t *testing.T) {
	t.Chdir(root)
	dir := t.TempDir()
	out := filepath.Join(dir, "i.json")
	snap, vec := "catalog/v1/ten-tool.snapshot.json", "catalog/v1/ten-tool.prod-vectors.json"
	raw, _ := os.ReadFile(vec)
	tampered := filepath.Join(dir, "v.json")
	i := bytes.Index(raw, []byte(`"queries":{"`)) + 90
	bad := append([]byte(nil), raw...)
	bad[i] ^= 0x01
	os.WriteFile(tampered, bad, 0o644)
	other := t.TempDir()
	writeTask(t, other, "a.json", "dev-a", "development", "List customers.")
	for _, c := range []struct {
		args []string
		code int
		want string
	}{
		{[]string{"build", "--catalog", snap, "--embedder", "prod", "--out", out}, 2, "requires --vectors"},
		{[]string{"build", "--catalog", snap, "--embedder", "dev", "--vectors", vec, "--out", out}, 2, "only valid"},
		{[]string{"build", "--catalog", snap, "--embedder", "prod", "--vectors", tampered, "--out", out}, 1, "index_stale"},
		{[]string{"build", "--catalog", "catalog/scaled/100.snapshot.json", "--embedder", "prod", "--vectors", vec, "--out", out}, 1, "index_stale"},
		{[]string{"build", "--catalog", snap, "--embedder", "prod", "--vectors", vec, "--tasks", filepath.Join(other, "*.json"), "--out", out}, 1, "index_stale"},
		{[]string{"verify", "--index", "catalog/v1/ten-tool.dev-index.json", "--catalog", snap, "--embedder", "prod", "--vectors", vec}, 1, "index_stale"},
		{[]string{"verify", "--index", "catalog/v1/ten-tool.prod-index.json", "--catalog", snap}, 1, "index_stale"},
	} {
		if code, msg := runCLI(t, c.args...); code != c.code || !strings.Contains(msg, c.want) {
			t.Errorf("%v: %d %s", c.args, code, msg)
		}
	}
	// A tampered production index fails verification as stale.
	idx, _ := os.ReadFile("catalog/v1/ten-tool.prod-index.json")
	j := bytes.Index(idx, []byte(`"query_vectors"`)) + 120
	idx[j] ^= 0x01
	ti := filepath.Join(dir, "ti.json")
	os.WriteFile(ti, idx, 0o644)
	if code, msg := runCLI(t, "verify", "--index", ti, "--catalog", snap, "--embedder", "prod", "--vectors", vec); code != 1 ||
		!strings.Contains(msg, "index_stale") {
		t.Errorf("tampered prod index: %d %s", code, msg)
	}
}
