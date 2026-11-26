package index

import (
	"context"
	"path/filepath"
	"testing"

	"mcpbench/internal/retrieval"
	"mcpbench/internal/retrieval/embed"
	"mcpbench/internal/retrieval/retrievaltest"
)

// T049: an index records the protocol it was built for; v1 stays the default.
func TestBuildForRecordsProtocol(t *testing.T) {
	c := retrievaltest.Catalog()
	v1, err := Build(context.Background(), c, embed.Dev{}, Limits{})
	if err != nil || v1.ProtocolID() != retrieval.ProtocolID {
		t.Fatalf("v1 default: %v", err)
	}
	same, _ := BuildFor(context.Background(), retrieval.ProtocolID, c, embed.Dev{}, Limits{})
	if same.SHA256() != v1.SHA256() {
		t.Fatal("BuildFor(v1) differs from Build")
	}
	v2, err := BuildFor(context.Background(), retrieval.ProtocolV2ID, c, embed.Dev{}, Limits{})
	if err != nil || v2.ProtocolID() != retrieval.ProtocolV2ID || v2.SHA256() == v1.SHA256() {
		t.Fatalf("v2: %v", err)
	}
	path := filepath.Join(t.TempDir(), "i.json")
	if err := v2.Write(path); err != nil {
		t.Fatal(err)
	}
	got, err := Load(path, c.Hash, embed.Dev{}.Identity())
	if err != nil || got.ProtocolID() != retrieval.ProtocolV2ID {
		t.Fatalf("load v2: %v", err)
	}
	if _, err := BuildFor(context.Background(), "mcpbench-retrieval-v9", c, embed.Dev{}, Limits{}); err == nil {
		t.Fatal("unknown protocol built")
	}
}
