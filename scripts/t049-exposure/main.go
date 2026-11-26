// Command t049-exposure is the offline T049 exposure check (promoted from the
// private T034 diagnosis tool). For catalog families v1 (catalog/scaled,
// protocol mcpbench-retrieval-v1) and v2 (catalog/scaled-v2, protocol
// mcpbench-retrieval-v2), sizes 10/100/1000, strategies semantic_top_k, hybrid
// and hierarchical (oracle routing to the needed domains) and k ∈ {3,5,10}, it
// runs the production selectors over the committed production index and
// reports whether every needed real tool of each held-out task is exposed.
//
//	go run ./scripts/t049-exposure [--root .] [--json]
//
// No model, network or container: tool vectors come from each committed index;
// query vectors are looked up (never computed) in the committed production
// vectors files of either family, keyed by sha256(prompt), because a query
// vector depends only on the prompt text and the pinned embedder. The v2
// indexes hold development queries only (held-out vectors are a later
// addendum), so held-out query vectors come from the v1 files.
//
// The oracle router names the needed tools' domains, ascending, truncated to
// the protocol's max_domains (v1: 2, v2: 3); a truncated cell is marked. The
// needed sets are frozen in state/task-context/T049.md. Results are reported,
// not gated; nothing here may be used to tune a frozen parameter.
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
	"mcpbench/internal/retrieval/hybrid"
	"mcpbench/internal/retrieval/index"
	"mcpbench/internal/retrieval/semantic"
)

// Needed real tools per held-out task (frozen, T049 criterion E).
var Needed = map[string][]string{
	"draft-workshop-invoice":  {"billing_create_draft_invoice", "billing_list_customers", "billing_list_items"},
	"customer-project-id":     {"billing_list_customers", "billing_list_projects"},
	"find-advisory-timesheet": {"billing_list_projects", "billing_list_timesheets"},
}

// Tasks is the frozen task order of the table.
var Tasks = []string{"draft-workshop-invoice", "customer-project-id", "find-advisory-timesheet"}

var (
	Sizes      = []int{10, 100, 1000}
	KGrid      = []int{3, 5, 10}
	Strategies = []string{retrieval.SemanticTopK, retrieval.Hybrid, retrieval.Hierarchical}
)

// Family is one catalog family under one protocol.
type Family struct {
	Name, Dir, Protocol string
	Grants              map[string][]string
}

func Families() []Family {
	v1 := map[string][]string{"billing-reader": {scaled.PermRead}, "billing-drafter": {scaled.PermRead, scaled.PermDraft}}
	v2 := map[string][]string{}
	for _, p := range scaled.PrincipalsV2() {
		v2[p.Name] = p.Grants
	}
	return []Family{
		{"v1", "catalog/scaled", retrieval.ProtocolID, v1},
		{"v2", "catalog/scaled-v2", retrieval.ProtocolV2ID, v2},
	}
}

// Cell is one (family, size, strategy, k, task) result.
type Cell struct {
	Family    string   `json:"family"`
	Size      int      `json:"size"`
	Strategy  string   `json:"strategy"`
	K         int      `json:"k"`
	Task      string   `json:"task"`
	Complete  bool     `json:"complete"`
	Missing   []string `json:"missing"`
	Exposed   []string `json:"exposed"`
	Routed    []string `json:"routed_domains,omitempty"`
	Truncated bool     `json:"routing_truncated,omitempty"`
	Error     string   `json:"error,omitempty"`
}

type task struct {
	id, prompt, principal string
}

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(args []string, stdout, stderr io.Writer) int {
	fs := flag.NewFlagSet("t049-exposure", flag.ContinueOnError)
	fs.SetOutput(stderr)
	root := fs.String("root", ".", "repository root")
	asJSON := fs.Bool("json", false, "print cells as JSON instead of the table")
	if fs.Parse(args) != nil || fs.NArg() != 0 {
		return 2
	}
	cells, err := Compute(*root)
	if err != nil {
		fmt.Fprintln(stderr, "t049-exposure:", err)
		return 1
	}
	if *asJSON {
		b, _ := json.MarshalIndent(cells, "", "  ")
		fmt.Fprintln(stdout, string(b))
		return 0
	}
	Print(stdout, cells)
	return 0
}

func loadTasks(root string) ([]task, error) {
	var out []task
	for _, id := range Tasks {
		raw, err := os.ReadFile(filepath.Join(root, "eval/fixtures/heldout-v1/tasks", id+".json"))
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

// queryVectors is the union of the stored query vectors of every committed
// production vectors file (both families), keyed by TextKey.
func queryVectors(root string) (map[string][]float64, error) {
	var files []string
	for _, g := range []string{"catalog/v1/*.prod-vectors.json", "catalog/scaled/*.prod-vectors.json", "catalog/scaled-v2/*.prod-vectors.json"} {
		m, _ := filepath.Glob(filepath.Join(root, g))
		files = append(files, m...)
	}
	sort.Strings(files)
	out := map[string][]float64{}
	for _, f := range files {
		raw, err := os.ReadFile(f)
		if err != nil {
			return nil, err
		}
		vf, err := embed.ParseVectorFile(raw, embed.Production())
		if err != nil {
			return nil, fmt.Errorf("%s: %w", f, err)
		}
		for k, v := range vf.Queries {
			out[k] = v
		}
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
	qv, err := queryVectors(root)
	if err != nil {
		return nil, err
	}
	q, err := embed.NewPrecomputed(embed.Production(), qv)
	if err != nil {
		return nil, err
	}
	ctx := context.Background()
	var cells []Cell
	for _, fam := range Families() {
		proto, _ := hierarchical.ProtocolByID(fam.Protocol)
		for _, n := range Sizes {
			snapRaw, err := os.ReadFile(filepath.Join(root, fam.Dir, fmt.Sprintf("%d.snapshot.json", n)))
			if err != nil {
				return nil, err
			}
			_, cat, err := index.ParseSnapshot(snapRaw, index.DefaultLimits())
			if err != nil {
				return nil, err
			}
			idx, err := index.Load(filepath.Join(root, fam.Dir, fmt.Sprintf("%d.prod-index.json", n)), cat.Hash, embed.Production())
			if err != nil {
				return nil, fmt.Errorf("%s/%d: %w", fam.Dir, n, err)
			}
			domainOf := map[string]string{}
			for _, t := range cat.Tools {
				domainOf[t.ID] = t.Domain
			}
			for _, strategy := range Strategies {
				for _, k := range KGrid {
					for _, t := range tasks {
						cells = append(cells, cell(ctx, fam, proto, n, strategy, k, t, idx, q, cat, domainOf))
					}
				}
			}
		}
	}
	return cells, nil
}

func cell(ctx context.Context, fam Family, proto hierarchical.Protocol, n int, strategy string, k int, t task,
	idx *index.Index, q embed.Embedder, cat retrieval.Catalog, domainOf map[string]string) Cell {
	c := Cell{Family: fam.Name, Size: n, Strategy: strategy, K: k, Task: t.id, Missing: []string{}, Exposed: []string{}}
	req := retrieval.Request{Query: t.prompt, Catalog: cat, Principal: retrieval.Principal{ID: t.principal, Grants: fam.Grants[t.principal]},
		Budget: retrieval.Budget{ModelTurns: 8, ContextTokens: 262144, OutputTokens: 4096}, Protocol: fam.Protocol}
	var sel retrieval.Selector
	var err error
	switch strategy {
	case retrieval.SemanticTopK:
		sel, err = semantic.New(idx, q, semantic.Config{K: k})
	case retrieval.Hybrid:
		sel, err = hybrid.New(idx, q, hybrid.Config{K: k})
	default:
		doms := map[string]bool{}
		for _, id := range Needed[t.id] {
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
		sel, err = hierarchical.New(hierarchical.Config{Index: idx, Embedder: q, Router: router, K: k, Protocol: fam.Protocol})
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
	for _, id := range Needed[t.id] {
		if !shown[id] {
			c.Missing = append(c.Missing, id)
		}
	}
	c.Complete = c.Error == "" && len(c.Missing) == 0
	return c
}

// Print writes the per-cell table and the family × size summary.
func Print(w io.Writer, cells []Cell) {
	fmt.Fprintln(w, "family size strategy        k  task                     complete missing")
	for _, c := range cells {
		note := strings.Join(c.Missing, ",")
		if c.Truncated {
			note += " [routing truncated to " + strings.Join(c.Routed, "+") + "]"
		}
		if c.Error != "" {
			note += " error=" + c.Error
		}
		fmt.Fprintf(w, "%-6s %-4d %-15s %-2d %-24s %-8t %s\n", c.Family, c.Size, c.Strategy, c.K, c.Task, c.Complete, note)
	}
	fmt.Fprintln(w)
	fmt.Fprintln(w, "summary: complete cells (all needed real tools exposed) / cells")
	fmt.Fprintln(w, "family size semantic_top_k hybrid hierarchical total")
	type key struct {
		f string
		n int
	}
	var order []key
	sums := map[key]map[string][2]int{}
	for _, c := range cells {
		kk := key{c.Family, c.Size}
		if sums[kk] == nil {
			sums[kk] = map[string][2]int{}
			order = append(order, kk)
		}
		v := sums[kk][c.Strategy]
		v[1]++
		if c.Complete {
			v[0]++
		}
		sums[kk][c.Strategy] = v
	}
	for _, kk := range order {
		s := sums[kk]
		tot := [2]int{}
		cols := []string{}
		for _, st := range Strategies {
			cols = append(cols, fmt.Sprintf("%d/%d", s[st][0], s[st][1]))
			tot[0] += s[st][0]
			tot[1] += s[st][1]
		}
		fmt.Fprintf(w, "%-6s %-4d %-14s %-6s %-12s %d/%d\n", kk.f, kk.n, cols[0], cols[1], cols[2], tot[0], tot[1])
	}
}
