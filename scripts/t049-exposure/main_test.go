package main

import (
	"bytes"
	"encoding/json"
	"reflect"
	"strings"
	"testing"
)

const root = "../.."

func TestTableShapeAndV1Reproduction(t *testing.T) {
	cells, err := Compute(root)
	if err != nil {
		t.Fatal(err)
	}
	if len(cells) != 2*len(Sizes)*len(Strategies)*len(KGrid)*len(Tasks) {
		t.Fatalf("%d cells", len(cells))
	}
	complete := map[string]int{}
	for _, c := range cells {
		if c.Error != "" {
			t.Fatalf("selector error in %+v", c)
		}
		if c.Complete != (len(c.Missing) == 0) || len(c.Exposed) > c.K {
			t.Fatalf("inconsistent cell %+v", c)
		}
		if c.Strategy == "hierarchical" {
			if (c.Family == "v1" && len(c.Routed) > 2) || (c.Family == "v2" && len(c.Routed) > 3) {
				t.Fatalf("oracle routing over max_domains: %+v", c)
			}
			if c.Family == "v2" && c.Truncated {
				t.Fatalf("v2 routing truncated: %+v", c)
			}
		}
		if c.Complete {
			complete[c.Family+"/"+itoa(c.Size)]++
		}
	}
	// T049 criterion E: the T034 diagnosis (0/27 at 100 and at 1000) is reproduced on v1.
	if complete["v1/100"] != 0 || complete["v1/1000"] != 0 {
		t.Fatalf("v1 reproduction failed: %v", complete)
	}
	// The v1 draft task needs three domains; v1 routing (max 2) must truncate it.
	for _, c := range cells {
		if c.Family == "v1" && c.Strategy == "hierarchical" && c.Task == "draft-workshop-invoice" && (!c.Truncated || c.Complete) {
			t.Fatalf("v1 three-domain cell %+v", c)
		}
	}
	again, err := Compute(root)
	if err != nil || !reflect.DeepEqual(cells, again) {
		t.Fatal("exposure table not deterministic")
	}
}

func TestOutputs(t *testing.T) {
	var out, errb bytes.Buffer
	if code := run([]string{"--root", root}, &out, &errb); code != 0 {
		t.Fatalf("exit %d: %s", code, errb.String())
	}
	if !strings.Contains(out.String(), "family size semantic_top_k hybrid hierarchical total") ||
		!strings.Contains(out.String(), "v1     100  0/9            0/9    0/9          0/27") {
		t.Fatalf("table:\n%s", out.String())
	}
	out.Reset()
	if code := run([]string{"--root", root, "--json"}, &out, &errb); code != 0 {
		t.Fatal(errb.String())
	}
	var cells []Cell
	if err := json.Unmarshal(out.Bytes(), &cells); err != nil || len(cells) != 162 {
		t.Fatalf("json: %v %d", err, len(cells))
	}
	if run([]string{"extra"}, &out, &errb) != 2 {
		t.Fatal("extra argument accepted")
	}
}

func itoa(n int) string {
	b, _ := json.Marshal(n)
	return string(b)
}
