// Package fairness is the T032 cross-strategy gate (offline). Every strategy
// must pass the shared retrieval contract on the frozen ten-tool catalog with
// the same principal, query and budgets. Hosted launch fairness (config,
// budgets, grant, fixture seed) is asserted in launcher.test_hosted_pinned.
package fairness

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/hierarchical"
	"mcpbench/internal/retrieval/hybrid"
	"mcpbench/internal/retrieval/index"
	"mcpbench/internal/retrieval/retrievaltest"
	"mcpbench/internal/retrieval/semantic"
)

const protocolPath = "../../contracts/retrieval/v1/protocol.json"

func TestProtocolManifestImmutable(t *testing.T) {
	raw, err := os.ReadFile(protocolPath)
	if err != nil {
		t.Fatal(err)
	}
	const want = "b103edbf88fbf587ff23365969ea9be2d48089f36de3bb309c807b78c69e2445"
	if got := sha256.Sum256(raw); hex.EncodeToString(got[:]) != want {
		t.Fatalf("protocol.json sha256 changed")
	}
}

func devIndex(t *testing.T) *index.Index {
	t.Helper()
	idx, err := index.Build(context.Background(), retrievaltest.Catalog(), embed.Dev{}, index.DefaultLimits())
	if err != nil {
		t.Fatal(err)
	}
	return idx
}

func invoiceRouter() hierarchical.Router {
	return hierarchical.RouterFunc(func(_ context.Context, _ hierarchical.RouteRequest) (hierarchical.RouteResponse, error) {
		b, _ := json.Marshal(map[string][]string{hierarchical.RoutingArgument: {"invoices", "customers"}})
		return hierarchical.RouteResponse{Calls: []hierarchical.ToolCall{{Name: hierarchical.RoutingTool, Arguments: b}},
			Usage: hierarchical.Usage{ModelCalls: 1, PromptTokens: 1, CompletionTokens: 1, DurationUS: 1, CostNanoUSD: 0, CostKnown: false}}, nil
	})
}

func TestAllStrategiesPassCommonContract(t *testing.T) {
	idx := devIndex(t)
	k := 3
	sem, err := semantic.New(idx, embed.Dev{}, semantic.Config{K: k})
	if err != nil {
		t.Fatal(err)
	}
	hyb, err := hybrid.New(idx, embed.Dev{}, hybrid.Config{K: k})
	if err != nil {
		t.Fatal(err)
	}
	hier, err := hierarchical.New(hierarchical.Config{Index: idx, Embedder: embed.Dev{}, Router: invoiceRouter(), K: k})
	if err != nil {
		t.Fatal(err)
	}
	missingPath := filepath.Join(t.TempDir(), "absent.json")
	nilIdx, err := index.Load(missingPath, retrievaltest.CatalogHash, embed.Dev{}.Identity())
	if !errors.Is(err, retrieval.ErrMissingIndex) || nilIdx != nil {
		t.Fatalf("load absent index: %v", err)
	}
	cases := []struct {
		name string
		sub  retrievaltest.Subject
	}{
		{"full_context", retrievaltest.Subject{
			New: func() retrieval.Selector { return retrieval.FullContextSelector{} },
		}},
		{"semantic_top_k", retrievaltest.Subject{
			New: func() retrieval.Selector { return sem },
			WithoutIndex: func() retrieval.Selector {
				s, e := semantic.New(nilIdx, embed.Dev{}, semantic.Config{K: k})
				if e != nil {
					t.Fatal(e)
				}
				return s
			},
			Limit: k,
		}},
		{"hybrid", retrievaltest.Subject{
			New: func() retrieval.Selector { return hyb },
			WithoutIndex: func() retrieval.Selector {
				s, e := hybrid.New(nilIdx, embed.Dev{}, hybrid.Config{K: k})
				if e != nil {
					t.Fatal(e)
				}
				return s
			},
			Limit: k,
		}},
		{"hierarchical", retrievaltest.Subject{
			New: func() retrieval.Selector { return hier },
			WithoutIndex: func() retrieval.Selector {
				s, e := hierarchical.New(hierarchical.Config{Embedder: embed.Dev{}, Router: invoiceRouter(), K: k})
				if e != nil {
					t.Fatal(e)
				}
				return s
			},
			Limit: k,
		}},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			retrievaltest.Run(t, tc.sub)
		})
	}
	req := retrievaltest.Request(retrievaltest.Drafter())
	ctx := context.Background()
	for _, tc := range cases {
		t.Run(tc.name+"_draft_invoice_tool_exposed", func(t *testing.T) {
			got, err := tc.sub.New().Select(ctx, req)
			if err != nil {
				t.Fatal(err)
			}
			for _, tool := range got.Tools {
				if tool.ID == "billing_create_draft_invoice" {
					return
				}
			}
			t.Fatal("billing_create_draft_invoice not in exposed set for drafter")
		})
	}
}