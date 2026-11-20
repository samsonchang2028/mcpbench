package embed

import (
	"context"
	"encoding/json"
	"math"
	"os"
	"reflect"
	"testing"
)

func TestTokenize(t *testing.T) {
	got := Tokenize("billing_list_customers: CUST-001, Ünïcode")
	want := []string{"billing", "list", "customers", "cust", "001", "ünïcode"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("%q", got)
	}
}

func TestDevIdentityMatchesFrozenProtocol(t *testing.T) {
	raw, err := os.ReadFile("../../../contracts/retrieval/v1/protocol.json")
	if err != nil {
		t.Fatal(err)
	}
	var p struct {
		Embedders struct {
			Development struct {
				Identity     map[string]any `json:"identity"`
				ConfigSHA256 string         `json:"config_sha256"`
			} `json:"development"`
		} `json:"embedders"`
	}
	if err := json.Unmarshal(raw, &p); err != nil {
		t.Fatal(err)
	}
	dev := p.Embedders.Development
	want, _ := json.Marshal(dev.Identity)
	got, _ := json.Marshal(DevConfig())
	id := Dev{}.Identity()
	if string(got) != string(want) || id.ConfigSHA256 != dev.ConfigSHA256 || id.Dimension != DevDimension || id.ModelID != "mcpbench-dev-hash" {
		t.Fatalf("dev config drift: %s vs %s, %s", got, want, id.ConfigSHA256)
	}
}

func TestDevEmbedderDeterministicAndNormalized(t *testing.T) {
	ctx := context.Background()
	texts := []string{"Create a draft invoice for CUST-001", "list timesheets for a project", "", "!!!"}
	a, err := Dev{}.Embed(ctx, texts)
	if err != nil {
		t.Fatal(err)
	}
	b, _ := Dev{}.Embed(ctx, texts)
	if !reflect.DeepEqual(a, b) {
		t.Fatal("not deterministic")
	}
	for i, v := range a[:2] {
		if len(v) != DevDimension || math.Abs(Cosine(v, v)-1) > 1e-12 {
			t.Fatalf("vector %d not unit length", i)
		}
	}
	for _, v := range a[2:] {
		if Cosine(v, v) != 0 {
			t.Fatal("token-free text must embed to the zero vector")
		}
	}
	// Pinned values guard against silent feature/hash/bucket changes.
	nz := 0
	for _, x := range a[0] {
		if x != 0 {
			nz++
		}
	}
	// Raw counts here are integers with L2 norm 6, so this checksum is exact.
	var chk float64
	for i, x := range a[0] {
		chk += float64(i+1) * x * 6
	}
	if nz != 33 || math.Abs(a[0][15]-1.0/6) > 1e-12 || math.Abs(chk-(-514)) > 1e-9 {
		t.Fatalf("pinned vector drift: nonzero=%d v[15]=%.17g checksum=%.17g", nz, a[0][15], chk)
	}
	q, _ := Dev{}.Embed(ctx, []string{"draft invoice", "create draft invoice", "timesheet project"})
	if !(Cosine(q[0], q[1]) > Cosine(q[0], q[2])) {
		t.Fatal("lexical overlap should rank higher")
	}
}

func TestDevEmbedderCancelled(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := (Dev{}).Embed(ctx, []string{"x"}); err == nil {
		t.Fatal("cancelled context must fail")
	}
}
