package agent

import (
	"context"
	"encoding/json"
	"testing"

	"mcpbench/internal/catalog/served"
	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/hierarchical"
)

const v2DevIndex100 = "../../catalog/scaled-v2/100.dev-index.json"

// v2Listing is what a family-2 MCP server lists for principal: every tool the
// v2 grants permit, with its snapshot schema.
func v2Listing(t *testing.T, c *served.Catalog, principal string) []Tool {
	t.Helper()
	ok := map[string]bool{}
	for _, g := range V2Grants()[principal] {
		ok[g] = true
	}
	var out []Tool
	for _, tl := range c.Catalog.Tools {
		if !ok[tl.Permission] {
			continue
		}
		var schema map[string]any
		if err := json.Unmarshal(tl.InputSchema, &schema); err != nil {
			t.Fatal(err)
		}
		out = append(out, Tool{tl.ID, tl.Description, schema})
	}
	return out
}

func v2Request(c *served.Catalog, name, principal string, k *int, idx, cfg *string) AgentRequest {
	return AgentRequest{SchemaVersion: 2, RunID: "run-v2", AttemptID: "attempt-v2", TaskID: "t",
		Prompt: "Create a draft invoice for the customer for two hours of consulting. Do not send it.", Strategy: name,
		CatalogID: c.ID, CatalogHash: c.SHA256, PrincipalID: principal,
		Budgets:   Budgets{ContextTokens: 65536, OutputTokens: 1024, ModelTurns: 8, ToolCalls: 8, ModelTimeoutMS: 1000, TaskTimeoutMS: 1000},
		Retrieval: &RetrievalPin{Exposure: name, CatalogSize: c.Size, K: k, IndexSHA256: idx, EmbedderConfigSHA256: cfg}}
}

// T049: a protocol-v2 exposure serves catalog family 2 with workspace:read
// grants, routes up to three of twenty domains and records protocol v2; the
// v1 default exposure cannot bind a family-2 index.
func TestProtocolV2HierarchicalOverBreadthCatalog(t *testing.T) {
	c, err := served.LoadFamily(served.FamilyV2, 100)
	if err != nil {
		t.Fatal(err)
	}
	idx, emb, err := LoadIndex(v2DevIndex100)
	if err != nil || idx.CatalogHash() != c.SHA256 {
		t.Fatalf("load v2 index: %v", err)
	}
	if _, err := PinnedExposure(ExposureHierarchical, idx, emb, nil); err == nil {
		t.Fatal("v1 exposure bound a family-2 index")
	}
	x, err := PinnedExposureProtocol(retrieval.ProtocolV2ID, ExposureHierarchical, idx, emb, nil)
	if err != nil || x.Protocol() != retrieval.ProtocolV2ID || x.catalogSize != 100 {
		t.Fatalf("v2 exposure: %v %+v", err, x)
	}
	q := v2Request(c, ExposureHierarchical, "billing-drafter", intp(5), strp(idx.SHA256()), strp(emb.Identity().ConfigSHA256))
	if err := checkPin(x, q, true); err != nil {
		t.Fatal(err)
	}
	var routed hierarchical.RouteRequest
	router := hierarchical.RouterFunc(func(_ context.Context, r hierarchical.RouteRequest) (hierarchical.RouteResponse, error) {
		routed = r
		args, _ := json.Marshal(map[string]any{"domain_ids": []string{"customers", "invoices", "items"}})
		return hierarchical.RouteResponse{Calls: []hierarchical.ToolCall{{Name: hierarchical.RoutingTool, Arguments: args}},
			Usage: hierarchical.Usage{ModelCalls: 1, PromptTokens: 200, CompletionTokens: 10}}, nil
	})
	sel := selectTools(context.Background(), x, q, v2Listing(t, c, "billing-drafter"), router)
	if sel.code != "" || len(sel.tools) != 5 || len(sel.authorized) != 100 || sel.trace.ProtocolID != retrieval.ProtocolV2ID {
		t.Fatalf("v2 selection: %+v", sel)
	}
	if len(routed.Domains) != 20 || routed.System[:len(hierarchical.RoutingSystemPromptV2)] != hierarchical.RoutingSystemPromptV2 {
		t.Fatalf("routing request: %d domains %q", len(routed.Domains), routed.System)
	}
	if got := sel.pinned.detail["routing"].(map[string]any)["chosen_domains"].([]any); len(got) != 3 {
		t.Fatalf("chosen %v", got)
	}
	data := map[string]any{}
	pinnedEventData(data, x, q, sel)
	if data["protocol_id"] != retrieval.ProtocolV2ID {
		t.Fatalf("event protocol %v", data["protocol_id"])
	}
	// A family-1 listing against the v2 exposure is a catalog mismatch.
	v1, _ := served.Load(100)
	q1 := v2Request(v1, ExposureHierarchical, "billing-drafter", intp(5), strp(idx.SHA256()), strp(emb.Identity().ConfigSHA256))
	if s := selectTools(context.Background(), x, q1, v2Listing(t, v1, "billing-drafter"), router); s.code != "index_stale" {
		t.Fatalf("family-1 request on v2 exposure: %+v", s.code)
	}
}

func TestProtocolV2FullContextAndDefaults(t *testing.T) {
	c, err := served.LoadFamily(served.FamilyV2, 100)
	if err != nil {
		t.Fatal(err)
	}
	x, err := PinnedExposureProtocol(retrieval.ProtocolV2ID, ExposureFullContext, nil, nil, nil)
	if err != nil {
		t.Fatal(err)
	}
	for _, p := range []string{"billing-reader", "billing-drafter"} {
		q := v2Request(c, ExposureFullContext, p, nil, nil, nil)
		listed := v2Listing(t, c, p)
		sel := selectTools(context.Background(), x, q, listed, nil)
		if sel.code != "" || len(sel.tools) != len(listed) || sel.trace.ProtocolID != retrieval.ProtocolV2ID {
			t.Fatalf("%s: %+v", p, sel.code)
		}
	}
	// v1 defaults are unchanged: no workspace grant, v1 protocol, family 1.
	v1, _ := PinnedExposure(ExposureFullContext, nil, nil, nil)
	if v1.Protocol() != retrieval.ProtocolID || v1.catalogFamily() != served.FamilyV1 || len(v1.Grants["billing-drafter"]) != 2 {
		t.Fatalf("v1 defaults changed: %+v", v1)
	}
	if _, err := PinnedExposureProtocol("mcpbench-retrieval-v9", ExposureFullContext, nil, nil, nil); err == nil {
		t.Fatal("unknown protocol accepted")
	}
}
