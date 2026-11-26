package scaled

// Generator version 2 (T049): the breadth catalog family catalog/scaled-v2.
//
// Frozen design (state/task-context/T049.md, decided before any measurement):
// every size carries the ten real tools with the v2 description overlay
// (RealDescriptionsV2; schemas, domains and permissions unchanged), so size 10
// is its own catalog (billing-breadth-10), not the v1 snapshot; larger sizes add
// (size - 10) generated tools in one seeded sequence, so 10 ⊂ 100 ⊂ 1000. In
// that sequence every tenth position (index p with p%10 == 9) is a billing
// near-duplicate drawn from the generator-v1 vocabulary and algorithm (curated
// near-copies first, round-robin over the five billing domains); every other
// position is a breadth tool, round-robin over the fifteen workspace domains
// of names_v2.go. Every prefix therefore holds floor(m/10) near-duplicates
// among m generated tools (within ±1 tool of 10 %): 9 + 81 at size 100 and
// 99 + 891 at size 1000. Breadth tools carry PermWorkspaceRead; all mocks are
// read-only. Generator v1 output is unchanged by this file.

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"sort"
	"strings"

	"mcpbench/internal/mcp/mocktools"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/index"
)

const (
	GeneratorVersionV2 = "2"
	// DefaultSeedV2 is the frozen generator-v2 seed recorded in every v2 manifest.
	DefaultSeedV2 uint64 = 20261125
	// PermWorkspaceRead is the read permission of v2 breadth tools; both
	// principals are granted it in v2 runs only.
	PermWorkspaceRead = "workspace:read"
	// NearDupEvery: position p of the generated sequence is a near-duplicate iff p%NearDupEvery == NearDupEvery-1.
	NearDupEvery = 10
	// breadthPerDomainCap bounds each breadth pool (ceil(891/15) = 60), fixed so rng use never depends on n.
	breadthPerDomainCap = 60
	// breadthSeedSalt separates the breadth rng stream from the near-duplicate one ("breadth2").
	breadthSeedSalt uint64 = 0x6272656164746832
)

// RealDescriptionsV2 is the catalog-v2 real-tool description overlay (frozen
// parameter 7 as amended by the orchestrator for catalog v2 only, before any
// measurement). Input schemas, domains and permissions are unchanged; v1
// catalogs keep contracts/v1/catalog.json descriptions byte for byte.
var RealDescriptionsV2 = map[string]string{
	"billing_list_customers":       "List customers in the billing account with their customer IDs, names and active status. Use it to find a customer's ID from the customer name.",
	"billing_get_customer":         "Get one billing customer by customer ID, including name and active status.",
	"billing_list_items":           "List billable items and services, such as consulting hours, with item IDs, names, units and unit prices in cents. Use it to find an item ID from the item or service name.",
	"billing_create_draft_invoice": "Create a draft invoice (not sent) for a customer ID with an invoice date, a due date and lines of item ID and quantity. The server prices the lines and returns the saved invoice ID.",
	"billing_list_projects":        "List customer projects with project IDs, names, owning customer ID and active status, optionally filtered by customer ID. Use it to find a project ID from the project name.",
	"billing_get_project":          "Get one project by project ID, including its name, customer ID and active status.",
	"billing_list_timesheets":      "List timesheet entries with timesheet IDs, project ID, item ID, work date, minutes and billable flag, optionally filtered by customer ID, project ID or date range.",
	"billing_get_timesheet":        "Get one timesheet entry by timesheet ID, including its project, item, work date, minutes and billable flag.",
	"billing_list_invoices":        "List invoices with invoice IDs, customer ID, dates, status and totals in cents, optionally filtered by customer ID.",
	"billing_get_invoice":          "Get one invoice by invoice ID with its lines, status and totals in cents.",
}

// RealDescriptionOverlayV2SHA256 is the SHA-256 of the canonical JSON object
// {tool_id: description} of RealDescriptionsV2 (sorted keys, compact).
func RealDescriptionOverlayV2SHA256() string {
	b, _ := json.Marshal(RealDescriptionsV2)
	c, _ := index.Canonical(b)
	return sum(c)
}

// OverlayRealV2 returns the real tools with the v2 description overlay applied.
// Every real tool must have exactly one overlay entry.
func OverlayRealV2(tools []index.SnapshotTool) ([]index.SnapshotTool, error) {
	out := append([]index.SnapshotTool(nil), tools...)
	if len(out) != len(RealDescriptionsV2) {
		return nil, fmt.Errorf("%w: overlay covers %d of %d real tools", ErrInvalid, len(RealDescriptionsV2), len(out))
	}
	for i := range out {
		d, ok := RealDescriptionsV2[out[i].ID]
		if !ok {
			return nil, fmt.Errorf("%w: no v2 description for %s", ErrInvalid, out[i].ID)
		}
		out[i].Description = d
	}
	return out, nil
}

// Kinds of generated v2 tools.
const (
	KindNearDuplicate = "billing_near_duplicate"
	KindBreadth       = "breadth"
)

// GeneratedV2 is one generated v2 tool with its class.
type GeneratedV2 struct {
	Distractor
	Kind string
}

// IsNearDupPosition reports whether generated position p is a near-duplicate.
func IsNearDupPosition(p int) bool { return p%NearDupEvery == NearDupEvery-1 }

// NearDupCount is the number of near-duplicates among the first m generated tools.
func NearDupCount(m int) int { return m / NearDupEvery }

// DistractorsV2 returns the deterministic ordered sequence of n generated v2
// tools for seed. Any prefix of a longer sequence equals the shorter sequence.
func DistractorsV2(seed uint64, n int, real map[string]bool) ([]GeneratedV2, error) {
	if n < 0 || n > MaxDistractors {
		return nil, fmt.Errorf("%w: %d generated tools", ErrInvalid, n)
	}
	nearN := NearDupCount(MaxDistractors)
	near, err := Distractors(seed, nearN, real) // fixed length: rng use never depends on n
	if err != nil {
		return nil, err
	}
	pools, err := breadthPools(seed, real)
	if err != nil {
		return nil, err
	}
	seen := map[string]bool{}
	for _, d := range near {
		seen[d.Tool.ID] = true
	}
	out := make([]GeneratedV2, 0, n)
	ni, bi := 0, 0
	for p := 0; p < n; p++ {
		var g GeneratedV2
		if IsNearDupPosition(p) {
			g = GeneratedV2{near[ni], KindNearDuplicate}
			ni++
		} else {
			pool := pools[bi%len(pools)]
			k := bi / len(pools)
			if k >= len(pool) {
				return nil, fmt.Errorf("%w: breadth vocabulary exhausted", ErrInvalid)
			}
			if seen[pool[k].Tool.ID] {
				return nil, fmt.Errorf("%w: breadth tool collides with near-duplicate %q", ErrInvalid, pool[k].Tool.ID)
			}
			g = GeneratedV2{pool[k], KindBreadth}
			bi++
		}
		if real[g.Tool.ID] {
			return nil, fmt.Errorf("%w: generated tool collides with real tool %q", ErrInvalid, g.Tool.ID)
		}
		out = append(out, g)
	}
	return out, nil
}

func breadthPools(seed uint64, real map[string]bool) ([][]Distractor, error) {
	r := newRNG(seed ^ breadthSeedSalt)
	global := map[string]bool{}
	pools := make([][]Distractor, len(breadthDomains))
	for di, d := range breadthDomains {
		type c struct{ id, desc, verb string }
		var cands []c
		for _, p := range d.prefixes {
			for _, v := range breadthVerbs {
				for _, nn := range d.nouns {
					for _, q := range breadthQualifiers {
						id := p.slug + "_" + v.slug + "_" + nn.slug
						if q.slug != "" {
							id += "_" + q.slug
						}
						cands = append(cands, c{id, fmt.Sprintf(v.tmpl, nn.text, q.text+p.text), v.slug})
					}
				}
			}
		}
		r.shuffle(len(cands), func(i, j int) { cands[i], cands[j] = cands[j], cands[i] })
		var pool []Distractor
		for _, cc := range cands {
			if global[cc.id] || real[cc.id] || len(cc.id) > 64 {
				continue
			}
			global[cc.id] = true
			pool = append(pool, makeBreadthTool(r, d, cc.id, cc.desc, cc.verb))
			if len(pool) >= breadthPerDomainCap {
				break
			}
		}
		if len(pool) < breadthPerDomainCap {
			return nil, fmt.Errorf("%w: breadth domain %s vocabulary too small", ErrInvalid, d.id)
		}
		pools[di] = pool
	}
	return pools, nil
}

// makeBreadthTool builds a read-only breadth tool: get-like verbs require the
// domain record ID and return a mock_tool error; others return a fixed empty result.
func makeBreadthTool(r *rng, d breadthDomain, id, desc, v string) Distractor {
	props := map[string]any{}
	required := []string{}
	add := func(name string, s any, req bool) {
		props[name] = s
		if req {
			required = append(required, name)
		}
	}
	mode := mocktools.ModeFixedResult
	var result any
	switch v {
	case "get", "lookup", "fetch", "describe":
		mode = mocktools.ModeMockError
		add(d.idProp, businessID(), true)
		if r.intn(3) == 0 {
			add("include_archived", map[string]any{"type": "boolean"}, false)
		}
	case "search", "find":
		add("query", map[string]any{"type": "string", "minLength": 1, "maxLength": 128}, true)
		add("limit", limitProp(), false)
		if r.intn(2) == 0 {
			add(d.filterProp, businessID(), false)
		}
		result = map[string]any{"next_cursor": nil, "records": []any{}}
	case "count":
		if r.intn(2) == 0 {
			add(d.filterProp, businessID(), false)
		}
		add("date_from", dateProp(), false)
		add("date_to", dateProp(), false)
		result = map[string]any{"count": 0}
	case "export":
		add("format", map[string]any{"enum": []any{"csv", "json"}}, true)
		add("date_from", dateProp(), false)
		add("date_to", dateProp(), false)
		result = map[string]any{"records": []any{}, "summary": "No fictional records match."}
	default: // list, browse, preview, summarize
		add("cursor", cursorProp(), false)
		add("limit", limitProp(), false)
		if r.intn(2) == 0 {
			add(d.filterProp, businessID(), false)
		}
		if r.intn(2) == 0 {
			add("date_from", dateProp(), false)
			add("date_to", dateProp(), false)
		}
		if r.intn(3) == 0 {
			add("status", map[string]any{"enum": []any{"active", "inactive"}}, false)
		}
		if v == "summarize" || v == "preview" {
			result = map[string]any{"records": []any{}, "summary": "No fictional records match."}
		} else {
			result = map[string]any{"next_cursor": nil, "records": []any{}}
		}
	}
	sort.Strings(required)
	schema, _ := json.Marshal(map[string]any{"additionalProperties": false, "properties": props,
		"required": required, "type": "object"})
	schema, _ = index.Canonical(schema)
	m := mocktools.Spec{ID: id, Mode: mode, Permission: PermWorkspaceRead, ReadOnly: true, SideEffects: mocktools.SideEffectsNone}
	if result != nil {
		m.Result, _ = json.Marshal(result)
	}
	return Distractor{
		Tool: index.SnapshotTool{Description: desc, Domain: d.id, ID: id, InputSchema: schema,
			InputSchemaSHA256: sum(schema), Permission: PermWorkspaceRead},
		Mock: m,
	}
}

// PrincipalV2 is one principal of the v2 trusted run mapping.
type PrincipalV2 struct {
	Name   string
	Grants []string
}

// PrincipalsV2 is the v2 trusted run mapping: both principals also get workspace:read.
func PrincipalsV2() []PrincipalV2 {
	return []PrincipalV2{
		{"billing-reader", []string{PermRead, PermWorkspaceRead}},
		{"billing-drafter", []string{PermRead, PermDraft, PermWorkspaceRead}},
	}
}

// TokenEstimateRule documents FullContextV2.EstimatedTokens (no tokenizer runs offline).
const TokenEstimateRule = "ceil(tools_array_bytes / 4): byte heuristic, not a model tokenizer count"

// FullContextV2 is the full_context tools-array size for one principal.
type FullContextV2 struct {
	EstimatedTokens int    `json:"estimated_tokens"`
	Principal       string `json:"principal"`
	Tools           int    `json:"tools"`
	ToolsArrayBytes int    `json:"tools_array_bytes"`
}

// DistractorMixV2 records the generated-tool classes of one v2 size.
type DistractorMixV2 struct {
	BreadthDomainCounts   map[string]int `json:"breadth_domain_counts"`
	BreadthTools          int            `json:"breadth_tools"`
	NearDuplicateDomains  map[string]int `json:"near_duplicate_domain_counts"`
	NearDuplicatePosition string         `json:"near_duplicate_positions"`
	NearDuplicateSource   string         `json:"near_duplicate_source"`
	NearDuplicates        int            `json:"near_duplicates"`
}

// RealOverlayV2 records the real-tool description overlay of a v2 manifest.
type RealOverlayV2 struct {
	Rule                   string `json:"rule"`
	SHA256                 string `json:"sha256"`
	SourceRealSubsetSHA256 string `json:"source_real_subset_sha256"`
	Unchanged              string `json:"unchanged"`
}

type manifestV2 struct {
	manifest
	RealOverlay      RealOverlayV2       `json:"real_description_overlay"`
	BillingNounRule  string              `json:"billing_noun_rule"`
	BreadthDomains   []string            `json:"breadth_domains"`
	DistractorMix    DistractorMixV2     `json:"distractor_mix"`
	FullContext      []FullContextV2     `json:"full_context"`
	Permissions      map[string]string   `json:"permission_classes"`
	RetrievalProto   string              `json:"retrieval_protocol"`
	TokenEstimate    string              `json:"token_estimate_rule"`
	PrincipalGrantV2 map[string][]string `json:"v2_principal_grants"`
}

// GenerateV2 builds every artifact of v2 catalog size n (same file set and
// shapes as Generate; the manifest adds the v2 mix and full-context sizes).
func GenerateV2(ctx context.Context, realRaw []byte, realPath, dir string, seed uint64, n int) (Output, error) {
	if n < RealCount || n > index.DefaultLimits().MaxTools {
		return Output{}, fmt.Errorf("%w: size %d", ErrInvalid, n)
	}
	real, sourceSHA, err := RealSubset(realRaw)
	if err != nil {
		return Output{}, err
	}
	again, err := index.EncodeSnapshot(real)
	if err != nil || !bytes.Equal(again, realRaw) {
		return Output{}, fmt.Errorf("%w: real snapshot is not canonical", ErrInvalid)
	}
	realIDs := map[string]bool{}
	for _, t := range real.Tools {
		realIDs[t.ID] = true
	}
	overlaid, err := OverlayRealV2(real.Tools)
	if err != nil {
		return Output{}, err
	}
	realSHA := ToolsSHA256(overlaid)
	gs, err := DistractorsV2(seed, n-RealCount, realIDs)
	if err != nil {
		return Output{}, err
	}
	snapPath, mocksPath, idxPath, _ := Paths(dir, n)
	// Every v2 size, size 10 included, is its own catalog identity: the real
	// tools carry the v2 description overlay.
	snap := real
	snap.Tools = append([]index.SnapshotTool(nil), overlaid...)
	for _, g := range gs {
		snap.Tools = append(snap.Tools, g.Tool)
	}
	snap.CatalogID = fmt.Sprintf("billing-breadth-%d", n)
	snap.CatalogVersion = GeneratorVersionV2
	snap.CatalogSHA256 = catalogSHA(GeneratorVersionV2, seed, n, realSHA, snap.Tools)
	snap.Source = index.SnapshotSource{
		CatalogFile: fmt.Sprintf("generated:%s/%s?seed=%d&size=%d&real=%s&descriptions=%s", Generator, GeneratorVersionV2, seed, n, realPath,
			RealDescriptionOverlayV2SHA256()),
		SchemaFile: real.Source.SchemaFile,
	}
	snapRaw, err := index.EncodeSnapshot(snap)
	if err != nil {
		return Output{}, err
	}
	parsed, cat, err := index.ParseSnapshot(snapRaw, index.DefaultLimits())
	if err != nil {
		return Output{}, err
	}
	mf := mocktools.File{CatalogID: parsed.CatalogID, CatalogSHA256: parsed.CatalogSHA256, Kind: mocktools.Kind,
		SchemaVersion: mocktools.SchemaVersion}
	mix := DistractorMixV2{BreadthDomainCounts: map[string]int{}, NearDuplicateDomains: map[string]int{},
		NearDuplicatePosition: fmt.Sprintf("generated position p (0-based) with p %% %d == %d", NearDupEvery, NearDupEvery-1),
		NearDuplicateSource:   "generator-v1 vocabulary and algorithm (curated near-copies first, round-robin over the five billing domains) with the v2 seed"}
	for _, g := range gs {
		mf.Tools = append(mf.Tools, g.Mock)
		if g.Kind == KindNearDuplicate {
			mix.NearDuplicates++
			mix.NearDuplicateDomains[g.Tool.Domain]++
		} else {
			mix.BreadthTools++
			mix.BreadthDomainCounts[g.Tool.Domain]++
		}
	}
	mocksRaw, err := mocktools.Encode(mf)
	if err != nil {
		return Output{}, err
	}
	if _, err := mocktools.New(mf, MockTools(cat), realIDs); err != nil {
		return Output{}, err
	}
	idx, err := index.BuildFor(ctx, retrieval.ProtocolV2ID, cat, embed.Dev{}, index.DefaultLimits())
	if err != nil {
		return Output{}, err
	}
	grants := map[string][]string{}
	var fc []FullContextV2
	for _, p := range PrincipalsV2() {
		grants[p.Name] = p.Grants
		b, t := FullContextBytes(cat, p.Grants)
		fc = append(fc, FullContextV2{EstimatedTokens: (b + 3) / 4, Principal: p.Name, Tools: t, ToolsArrayBytes: b})
	}
	m := manifestV2{
		manifest: manifest{
			BuildCommand: fmt.Sprintf("go run ./cmd/catalog-gen generate --version 2 --real %s --out-dir %s --seed %d --sizes %d",
				realPath, dir, seed, n),
			CatalogID: parsed.CatalogID, CatalogSHA256: parsed.CatalogSHA256, CatalogVersion: parsed.CatalogVersion,
			Domains: idx.Domains(), DomainPolicy: "core_five_plus_fifteen_breadth: tool domains are the five billing domains plus the breadth domains; routing descriptions are declared in contracts/retrieval/v2/protocol.json",
			Embedder: idx.Embedder(), EmbedderLabel: EmbedderLabel, EmbedderUse: "tests_and_development_only",
			GeneratedToolCount: len(gs), Generator: Generator, GeneratorVersion: GeneratorVersionV2,
			IndexFile: idxPath, IndexFormat: index.Format, IndexSHA256: idx.SHA256(), IndexToolsSHA256: idx.ToolsSHA256(),
			Kind: ManifestKind, MemoryMeasurement: "UNRUN: index memory after fresh T007 admission not measured",
			MocksFile: mocksPath, MocksSHA256: sum(mocksRaw), Nested: "generated tools are the first (size - 10) entries of one seeded sequence: 10 ⊂ 100 ⊂ 1000",
			RealSource: realPath, RealSourceSHA256: sum(realRaw), RealSubsetSHA256: realSHA, RealToolCount: RealCount,
			SchemaVersion: 1, Seed: seed, SemanticFindings: false, Size: n, SnapshotFile: snapPath, SnapshotSHA256: sum(snapRaw),
			Tokenizer: index.Tokenizer,
		},
		BillingNounRule: "breadth tool IDs, descriptions and input property names never contain " + strings.Join(BillingNouns, ", ") + "; no cross-references declared",
		BreadthDomains:  BreadthDomainIDs(), DistractorMix: mix, FullContext: fc,
		Permissions: map[string]string{KindBreadth: PermWorkspaceRead, KindNearDuplicate: PermRead + " or " + PermDraft + " (generator-v1 rule)",
			"real": "contracts/v1/catalog.json permissions (unchanged)"},
		RetrievalProto: retrieval.ProtocolV2ID, TokenEstimate: TokenEstimateRule, PrincipalGrantV2: grants,
		RealOverlay: RealOverlayV2{
			Rule:                   "sha256 of the canonical JSON object {tool_id: description} of the ten v2 real-tool descriptions (internal/catalog/scaled RealDescriptionsV2)",
			SHA256:                 RealDescriptionOverlayV2SHA256(),
			SourceRealSubsetSHA256: sourceSHA,
			Unchanged:              "input schemas, domains and permissions of the real tools; real_subset_sha256 covers the overlaid descriptions",
		},
	}
	m.CatalogSHA256Rule = "sha256(canonical{generator,generator_version,real_subset_sha256,seed,size,tools:[{description,domain,id,input_schema_sha256,permission}] by id})"
	manRaw, err := encodeIndented(m)
	if err != nil {
		return Output{}, err
	}
	return Output{Size: n, Snapshot: snapRaw, Mocks: mocksRaw, Index: idx.Bytes(), Manifest: manRaw, Catalog: cat}, nil
}
