package semantic

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

const unseenPrompt = "Create a draft invoice for customer CUST-002 for three hours of SVC-CONSULT. Do not send it."

var prodCatalogs = []struct{ name, snapshot, index string }{
	{"ten-tool", "../../../catalog/v1/ten-tool.snapshot.json", "../../../catalog/v1/ten-tool.prod-index.json"},
	{"scaled-10", "../../../catalog/scaled/10.snapshot.json", "../../../catalog/scaled/10.prod-index.json"},
	{"scaled-100", "../../../catalog/scaled/100.snapshot.json", "../../../catalog/scaled/100.prod-index.json"},
	{"scaled-1000", "../../../catalog/scaled/1000.snapshot.json", "../../../catalog/scaled/1000.prod-index.json"},
}

func loadProd(t *testing.T, snapshot, path string) (retrieval.Catalog, *index.Index, *embed.Precomputed) {
	t.Helper()
	raw, err := os.ReadFile(snapshot)
	if err != nil {
		t.Fatal(err)
	}
	_, c, err := index.ParseSnapshot(raw, index.Limits{})
	if err != nil {
		t.Fatal(err)
	}
	idx, err := index.Load(path, c.Hash, embed.Production())
	if err != nil {
		t.Fatal(err)
	}
	qe, err := idx.QueryEmbedder()
	if err != nil {
		t.Fatal(err)
	}
	return c, idx, qe
}

func drafter(c retrieval.Catalog, q string) retrieval.Request {
	return retrieval.Request{Query: q, Catalog: c,
		Principal: retrieval.Principal{ID: "billing-drafter", Grants: []string{"billing:read", "billing:draft"}},
		Budget:    retrieval.Budget{ModelTurns: 8, ContextTokens: 8192, OutputTokens: 1024}}
}

type devTask struct{ ID, Prompt string }

// developmentTasks reads the development-split task prompts the production
// index was built for (held-out tasks are skipped without reading a prompt).
func developmentTasks(t *testing.T) []devTask {
	t.Helper()
	var files []string
	for _, g := range []string{"../../../eval/fixtures/v1/tasks/*.json", "../../../contracts/v1/*task*.example.json"} {
		m, _ := filepath.Glob(g)
		files = append(files, m...)
	}
	var out []devTask
	for _, f := range files {
		raw, err := os.ReadFile(f)
		if err != nil {
			t.Fatal(err)
		}
		var head struct {
			TaskID string `json:"task_id"`
			Split  string `json:"split"`
		}
		if json.Unmarshal(raw, &head) != nil || head.TaskID == "" || head.Split != "development" {
			continue
		}
		var p struct{ Prompt string }
		json.Unmarshal(raw, &p)
		out = append(out, devTask{head.TaskID, p.Prompt})
	}
	if len(out) == 0 {
		t.Fatal("no development tasks")
	}
	return out
}

func TestProductionIndexUnseenQueryIsStaleNoFallback(t *testing.T) {
	c, idx, qe := loadProd(t, prodCatalogs[0].snapshot, prodCatalogs[0].index)
	s := mustNew(t, idx, qe, PrimaryK)
	sel, err := s.Select(ctx, drafter(c, unseenPrompt))
	if retrieval.FailureCode(err) != "index_stale" || len(sel.Tools) != 0 || len(sel.Trace.ExposedIDs) != 0 {
		t.Fatalf("unseen query: %v %+v", err, sel)
	}
	// The dev embedder cannot use the production index either.
	if _, err := mustNew(t, idx, embed.Dev{}, PrimaryK).Select(ctx, drafter(c, unseenPrompt)); retrieval.FailureCode(err) != "index_stale" {
		t.Fatalf("dev embedder on prod index: %v", err)
	}
}

// Plumbing sanity only (not tuning): the draft-invoice prompt retrieves the
// draft-invoice tool at k = 5 from the ten-tool production index. The top 5 of
// every development prompt in every catalog is logged for the record.
func TestProductionIndexPlumbing(t *testing.T) {
	tasks := developmentTasks(t)
	invoice := 0
	for _, pc := range prodCatalogs {
		c, idx, qe := loadProd(t, pc.snapshot, pc.index)
		s := mustNew(t, idx, qe, PrimaryK)
		for _, task := range tasks {
			sel, err := s.Select(ctx, drafter(c, task.Prompt))
			if err != nil {
				t.Fatalf("%s %s: %v", pc.name, task.ID, err)
			}
			if sel.Trace.IndexSHA256 != idx.SHA256() || sel.Trace.EmbedderConfigSHA256 != embed.Production().ConfigSHA256 {
				t.Fatal("trace hashes")
			}
			var parts []string
			for i, tl := range sel.Tools {
				parts = append(parts, fmt.Sprintf("%s(%.4f)", tl.ID, sel.Scores[i]))
			}
			t.Logf("%s %s top5: %s", pc.name, task.ID, strings.Join(parts, " "))
			ids := sel.Trace.ExposedIDs
			if pc.name == "ten-tool" && strings.Contains(task.ID, "invoice") {
				invoice++
				if !slices.Contains(ids, "billing_create_draft_invoice") {
					t.Errorf("%s: draft-invoice tool not in top 5: %v", task.ID, ids)
				}
			}
		}
	}
	if invoice != 3 {
		t.Fatalf("draft-invoice plumbing check ran for %d tasks, want 3", invoice)
	}
}
