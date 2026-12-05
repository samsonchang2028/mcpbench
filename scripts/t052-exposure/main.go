// Command t052-exposure computes the T052 Addendum B2 predictions offline: for each
// held-out v3 task at catalog v2 size 1000, it runs the production selectors over
// the committed T052 index and reports whether every needed real tool is exposed.
//
//	go run ./scripts/t052-exposure [--root .] [--json]
//
// No model, network or container. semantic_top_k (k = 10) is exactly the production
// selection: the query vector is looked up by sha256(prompt) in the committed T052
// vectors file. hierarchical (k = 10) routing is a live model call, so it is
// reported conditional on the router naming the needed tools' domains (ascending,
// truncated to the protocol's max_domains; a truncated cell is marked) of the
// first (direct) sufficient set. The
// sufficient sets are frozen in PREREGISTRATION-v2.md Addendum B. Nothing here may
// tune a frozen parameter.
package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"mcpbench/internal/catalog/scaled"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/hierarchical"
	"mcpbench/internal/retrieval/index"
	"mcpbench/internal/retrieval/semantic"
)

// Sufficient real-tool sets per held-out v3 task (frozen, Addendum B): a task is
// answerable when every tool of at least one set is exposed. The first set is the
// direct route; the others use get_customer / get_project to resolve a name.
var Sufficient = map[string][][]string{
	"launch-project-by-name-alt-b": {{"billing_list_projects"},
		{"billing_get_project", "billing_list_timesheets"}},
	"consult-timesheet-by-minutes-alt-d": {{"billing_list_timesheets"}},
	"longest-timesheet-project-id-alt":   {{"billing_list_timesheets"}},
	"workshop-project-id-alt-j": {{"billing_list_customers", "billing_list_projects"},
		{"billing_get_customer", "billing_list_projects"},
		{"billing_get_customer", "billing_get_project", "billing_list_timesheets"}},
	"refresh-project-timesheet-ids-alt-b": {{"billing_list_projects", "billing_list_timesheets"},
		{"billing_get_project", "billing_list_timesheets"}},
	"draft-workshop-consulting-invoice-alt-d": {{"billing_create_draft_invoice", "billing_list_customers", "billing_list_items"},
		{"billing_create_draft_invoice", "billing_get_customer", "billing_list_items", "billing_list_projects"},
		{"billing_create_draft_invoice", "billing_get_customer", "billing_get_project", "billing_list_items", "billing_list_timesheets"}},
}

// Tasks is the frozen task order of the table.
var Tasks = []string{"launch-project-by-name-alt-b", "consult-timesheet-by-minutes-alt-d", "longest-timesheet-project-id-alt",
	"workshop-project-id-alt-j", "refresh-project-timesheet-ids-alt-b", "draft-workshop-consulting-invoice-alt-d"}

const (
	Dir     = "catalog/scaled-v2"
	Size    = 1000
	K       = 10
	Index   = "1000.t052.prod-index.json"
	Vectors = "1000.t052.prod-vectors.json"
)

// Cell is one (strategy, task) result.
type Cell struct {
	Strategy  string   `json:"strategy"`
	Task      string   `json:"task"`
	Complete  bool     `json:"complete"`
	Missing   []string `json:"missing"` // of the first (direct) sufficient set
	Exposed   []string `json:"exposed"`
	Routed    []string `json:"routed_domains,omitempty"`
	Truncated bool     `json:"routing_truncated,omitempty"`
	Error     string   `json:"error,omitempty"`
}

type task struct{ id, prompt, principal string }

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(args []string, stdout, stderr io.Writer) int {
	fs := flag.NewFlagSet("t052-exposure", flag.ContinueOnError)
	fs.SetOutput(stderr)
	root := fs.String("root", ".", "repository root")
	asJSON := fs.Bool("json", false, "print cells as JSON instead of the table")
	if fs.Parse(args) != nil || fs.NArg() != 0 {
		return 2
	}
	cells, err := Compute(*root)
	if err != nil {
		fmt.Fprintln(stderr, "t052-exposure:", err)
		return 1
	}
	if *asJSON {
		b, _ := json.MarshalIndent(cells, "", "  ")
		fmt.Fprintln(stdout, string(b))
		return 0
	}
	for _, c := range cells {
		note := strings.Join(c.Missing, ",")
		if c.Truncated {
			note += " [routing truncated to " + strings.Join(c.Routed, "+") + "]"
		}
		if c.Error != "" {
			note += " error=" + c.Error
		}
		fmt.Fprintf(stdout, "%-15s %-40s complete=%-5t missing=%s\n", c.Strategy, c.Task, c.Complete, note)
	}
	return 0
}

func loadTasks(root string) ([]task, error) {
	var out []task
	for _, id := range Tasks {
		raw, err := os.ReadFile(filepath.Join(root, "eval/fixtures/heldout-v3/tasks", id+".json"))
		if err != nil {
			return nil, err
		}
		var t struct {
			TaskID      string `json:"task_id"`
			Prompt      string `json:"prompt"`
			PrincipalID string `json:"principal_id"`
		}
		if err := json.Unmarshal(raw, &t); err != nil || t.TaskID != id || t.Prompt == "" || t.PrincipalID == "" {
			return nil, fmt.Errorf("task %s: %v", id, err)
		}
		out = append(out, task{id, t.Prompt, t.PrincipalID})
	}
	return out, nil
}

// Compute runs every cell. An error is returned only for unreadable inputs;
// a selector failure is recorded in its cell.
func Compute(root string) ([]Cell, error) {
	tasks, err := loadTasks(root)
	if err != nil {
		return nil, err
	}
	raw, err := os.ReadFile(filepath.Join(root, Dir, Vectors))
	if err != nil {
		return nil, err
	}
	vf, err := embed.ParseVectorFile(raw, embed.Production())
	if err != nil {
		return nil, err
	}
	q, err := embed.NewPrecomputed(embed.Production(), vf.Queries)
	if err != nil {
		return nil, err
	}
	snapRaw, err := os.ReadFile(filepath.Join(root, Dir, fmt.Sprintf("%d.snapshot.json", Size)))
	if err != nil {
		return nil, err
	}
	_, cat, err := index.ParseSnapshot(snapRaw, index.DefaultLimits())
	if err != nil {
		return nil, err
	}
	idx, err := index.Load(filepath.Join(root, Dir, Index), cat.Hash, embed.Production())
	if err != nil {
		return nil, err
	}
	grants := map[string][]string{}
	for _, p := range scaled.PrincipalsV2() {
		grants[p.Name] = p.Grants
	}
	domainOf := map[string]string{}
	for _, t := range cat.Tools {
		domainOf[t.ID] = t.Domain
	}
	proto, _ := hierarchical.ProtocolByID(retrieval.ProtocolV2ID)
	ctx := context.Background()
	var cells []Cell
	for _, strategy := range []string{retrieval.SemanticTopK, retrieval.Hierarchical} {
		for _, t := range tasks {
			cells = append(cells, cell(ctx, proto, strategy, t, idx, q, cat, grants, domainOf))
		}
	}
	return cells, nil
}

func cell(ctx context.Context, proto hierarchical.Protocol, strategy string, t task, idx *index.Index, q embed.Embedder,
	cat retrieval.Catalog, grants map[string][]string, domainOf map[string]string) Cell {
	c := Cell{Strategy: strategy, Task: t.id, Missing: []string{}, Exposed: []string{}}
	req := retrieval.Request{Query: t.prompt, Catalog: cat, Principal: retrieval.Principal{ID: t.principal, Grants: grants[t.principal]},
		Budget: retrieval.Budget{ModelTurns: 8, ContextTokens: 262144, OutputTokens: 4096}, Protocol: retrieval.ProtocolV2ID}
	var sel retrieval.Selector
	var err error
	if strategy == retrieval.SemanticTopK {
		sel, err = semantic.New(idx, q, semantic.Config{K: K})
	} else {
		doms := map[string]bool{}
		for _, id := range Sufficient[t.id][0] {
			doms[domainOf[id]] = true
		}
		for d := range doms {
			c.Routed = append(c.Routed, d)
		}
		sort.Strings(c.Routed)
		if len(c.Routed) > proto.MaxDomains {
			c.Routed, c.Truncated = c.Routed[:proto.MaxDomains], true
		}
		routed := c.Routed
		router := hierarchical.RouterFunc(func(context.Context, hierarchical.RouteRequest) (hierarchical.RouteResponse, error) {
			args, _ := json.Marshal(map[string]any{hierarchical.RoutingArgument: routed})
			return hierarchical.RouteResponse{Calls: []hierarchical.ToolCall{{Name: hierarchical.RoutingTool, Arguments: args}},
				Usage: hierarchical.Usage{ModelCalls: 1}}, nil
		})
		sel, err = hierarchical.New(hierarchical.Config{Index: idx, Embedder: q, Router: router, K: K, Protocol: retrieval.ProtocolV2ID})
	}
	if err == nil {
		var s retrieval.Selection
		if s, err = sel.Select(ctx, req); err == nil {
			for _, tl := range s.Tools {
				c.Exposed = append(c.Exposed, tl.ID)
			}
		}
	}
	if err != nil {
		c.Error = err.Error()
	}
	shown := map[string]bool{}
	for _, id := range c.Exposed {
		shown[id] = true
	}
	for _, id := range Sufficient[t.id][0] {
		if !shown[id] {
			c.Missing = append(c.Missing, id)
		}
	}
	any := false
	for _, set := range Sufficient[t.id] {
		all := true
		for _, id := range set {
			all = all && shown[id]
		}
		any = any || all
	}
	c.Complete = c.Error == "" && any
	return c
}
