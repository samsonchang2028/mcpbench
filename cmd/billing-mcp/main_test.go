package main

import (
	"strings"
	"testing"
)

func TestCatalogSelection(t *testing.T) {
	if c, err := catalogSelection(nil); c != nil || err != nil {
		t.Fatalf("default: %v %v", c, err)
	}
	for _, n := range []string{"100", "1000"} {
		c, err := catalogSelection([]string{"--catalog-size", n})
		if err != nil || c == nil || c.ID != "billing-scaled-"+n {
			t.Fatalf("%s: %v", n, err)
		}
	}
	for _, args := range [][]string{
		{"--catalog-size", "10"}, {"--catalog-size", "500"}, {"--catalog-size=100"}, {"--catalog-size"},
		{"--catalog-size", "100", "--catalog-size", "1000"}, {"-catalog-size", "100"}, {"--catalog-size", " 100"}, {"serve"},
	} {
		if c, err := catalogSelection(args); err == nil || c != nil {
			t.Fatalf("%s accepted", strings.Join(args, " "))
		}
	}
}
