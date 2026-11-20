package main

import (
	"bytes"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const root = "../.."

func runCLI(t *testing.T, args ...string) (int, string) {
	t.Helper()
	var out, errb bytes.Buffer
	code := run(args, &out, &errb)
	return code, out.String() + errb.String()
}

func committed(name string) string { return filepath.Join(root, "catalog", "v1", name) }

// The committed snapshot, index and manifest are exactly what the CLI
// regenerates from the frozen contracts.
func TestCommittedArtifactsReproduce(t *testing.T) {
	if code, out := runCLI(t, "verify", "--index", committed("ten-tool.dev-index.json"), "--catalog",
		committed("ten-tool.snapshot.json"), "--embedder", "dev", "--manifest", committed("ten-tool.dev-index.manifest.json")); code != 0 {
		t.Fatalf("verify committed: %d %s", code, out)
	}
	dir := t.TempDir()
	snap, idx, man := filepath.Join(dir, "s.json"), filepath.Join(dir, "i.json"), filepath.Join(dir, "m.json")
	abs := func(n string) string { p, _ := filepath.Abs(committed(n)); return p }
	snapC, idxC, manC := abs("ten-tool.snapshot.json"), abs("ten-tool.dev-index.json"), abs("ten-tool.dev-index.manifest.json")
	t.Chdir(root) // snapshots record repo-relative contract paths
	if code, out := runCLI(t, "snapshot", "--contract-catalog", "contracts/v1/catalog.json",
		"--contract-schema", "contracts/v1/schema.json", "--out", snap); code != 0 {
		t.Fatal(out)
	}
	if code, out := runCLI(t, "build", "--catalog", snap, "--embedder", "dev", "--out", idx, "--manifest", man); code != 0 {
		t.Fatal(out)
	}
	for _, pair := range [][2]string{{snap, snapC}, {idx, idxC}} {
		a, _ := os.ReadFile(pair[0])
		b, _ := os.ReadFile(pair[1])
		if !bytes.Equal(a, b) {
			t.Fatalf("%s does not reproduce", pair[1])
		}
	}
	m, _ := os.ReadFile(manC)
	for _, s := range []string{`"embedder_use": "tests_and_development_only"`, `"semantic_findings": false`, "lexical DEV embedder",
		`"permissions_in_index": false`, `"memory_measurement": "UNRUN`, `"catalog_sha256": "64e6b0ec54b2242747373ef1a567d9ec8c59f033f47c02afbe715d184a31ae36"`,
		`"schema_sha256": "12a0353cb97eb1bdfab779de90a98a97b2616ef95d8b16a698c559bf8face223"`,
		`"config_sha256": "992bfcf30c654438f3130fae1feb35ff2e82d1829f513570786c49c8fe6ed2f6"`} {
		if !bytes.Contains(m, []byte(s)) {
			t.Errorf("manifest lacks %s", s)
		}
	}
}

func TestVerifyFailures(t *testing.T) {
	dir := t.TempDir()
	snap := committed("ten-tool.snapshot.json")
	raw, _ := os.ReadFile(committed("ten-tool.dev-index.json"))
	bad := append([]byte(nil), raw...)
	bad[len(bad)/2] ^= 0x01
	tampered := filepath.Join(dir, "t.json")
	os.WriteFile(tampered, bad, 0o644)
	for name, args := range map[string][]string{
		"missing":  {"verify", "--index", filepath.Join(dir, "none.json"), "--catalog", snap},
		"tampered": {"verify", "--index", tampered, "--catalog", snap},
	} {
		code, out := runCLI(t, args...)
		want := map[string]string{"missing": "failure_code=retrieval_unavailable", "tampered": "failure_code=index_stale"}[name]
		if code != 1 || !strings.Contains(out, want) {
			t.Errorf("%s: %d %s", name, code, out)
		}
	}
	// Manifest that no longer matches the index.
	m, _ := os.ReadFile(committed("ten-tool.dev-index.manifest.json"))
	mp := filepath.Join(dir, "m.json")
	os.WriteFile(mp, bytes.Replace(m, []byte(`"semantic_findings": false`), []byte(`"semantic_findings": true`), 1), 0o644)
	if code, out := runCLI(t, "verify", "--index", committed("ten-tool.dev-index.json"), "--catalog", snap, "--manifest", mp); code != 1 ||
		!strings.Contains(out, "index_stale") {
		t.Errorf("edited manifest: %d %s", code, out)
	}
}

func TestBuildLimitsAndInputs(t *testing.T) {
	dir := t.TempDir()
	snap, out := committed("ten-tool.snapshot.json"), filepath.Join(dir, "i.json")
	for _, c := range []struct {
		args []string
		code int
	}{
		{[]string{"build", "--catalog", snap, "--embedder", "dev", "--out", out, "--max-tools", "9"}, 1},
		{[]string{"build", "--catalog", snap, "--embedder", "dev", "--out", out, "--max-dims", "128"}, 1},
		{[]string{"build", "--catalog", snap, "--embedder", "dev", "--out", out, "--max-schema-bytes", "100"}, 1},
		{[]string{"build", "--catalog", snap, "--embedder", "dev", "--out", out, "--max-tools", "5000"}, 2},
		{[]string{"build", "--catalog", snap, "--embedder", "ollama:nomic-embed-text", "--out", out}, 2},
		{[]string{"build", "--catalog", snap, "--out", out}, 2},
		{[]string{"nope"}, 2},
		{[]string{"build", "--catalog", snap, "--embedder", "dev", "--out", out, "--max-tools", "10"}, 0},
	} {
		if code, msg := runCLI(t, c.args...); code != c.code {
			t.Errorf("%v: code %d want %d: %s", c.args, code, c.code, msg)
		}
	}
	// An invalid schema in the source contract fails snapshot creation.
	sch, _ := os.ReadFile(filepath.Join(root, "contracts/v1/schema.json"))
	badSch := bytes.Replace(sch, []byte(`"EmptyArgs": {
      "type": "object"`), []byte(`"EmptyArgs": {
      "type": "objekt"`), 1)
	if bytes.Equal(badSch, sch) {
		t.Fatal("fixture replacement did not apply")
	}
	sp := filepath.Join(dir, "schema.json")
	os.WriteFile(sp, badSch, 0o644)
	if code, msg := runCLI(t, "snapshot", "--contract-catalog", filepath.Join(root, "contracts/v1/catalog.json"),
		"--contract-schema", sp, "--out", filepath.Join(dir, "s.json")); code != 1 {
		t.Errorf("invalid schema accepted: %d %s", code, msg)
	}
	// A hand-edited snapshot schema (hash no longer matches) fails build.
	s, _ := os.ReadFile(snap)
	ep := filepath.Join(dir, "edited.json")
	os.WriteFile(ep, bytes.Replace(s, []byte(`"maxLength": 64`), []byte(`"maxLength": 65`), 1), 0o644)
	if code, msg := runCLI(t, "build", "--catalog", ep, "--embedder", "dev", "--out", out); code != 1 {
		t.Errorf("edited snapshot accepted: %d %s", code, msg)
	}
}
