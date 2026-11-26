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
	for _, n := range []string{"10", "100", "1000"} {
		c, err := catalogSelection([]string{"--catalog-family", "2", "--catalog-size", n})
		if err != nil || c == nil || c.ID != "billing-breadth-"+n || c.Family != "2" {
			t.Fatalf("family 2 size %s: %v", n, err)
		}
	}
	for _, args := range [][]string{
		{"--catalog-family", "2"}, {"--catalog-family", "1", "--catalog-size", "100"}, {"--catalog-family", "2", "--catalog-size", "50"},
		{"--catalog-size", "100", "--catalog-family", "2"}, {"--catalog-family", "3", "--catalog-size", "10"},
		{"--catalog-size", "10"}, {"--catalog-size", "500"}, {"--catalog-size=100"}, {"--catalog-size"},
		{"--catalog-size", "100", "--catalog-size", "1000"}, {"-catalog-size", "100"}, {"--catalog-size", " 100"}, {"serve"},
	} {
		if c, err := catalogSelection(args); err == nil || c != nil {
			t.Fatalf("%s accepted", strings.Join(args, " "))
		}
	}
}
