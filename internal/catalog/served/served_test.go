package served

import (
	"bytes"

	"errors"
	"fmt"
	"mcpbench/internal/catalog/scaled"
	"os"
	"testing"
)

func TestEmbeddedCopiesMatchCommittedCatalog(t *testing.T) {
	for _, n := range Sizes() {
		m, s, k, err := Files(n)
		if err != nil {
			t.Fatal(err)
		}
		for name, got := range map[string][]byte{"manifest": m, "snapshot": s, "mocks": k} {
			want, err := os.ReadFile(fmt.Sprintf("../../../catalog/scaled/%d.%s.json", n, name))
			if err != nil || !bytes.Equal(got, want) {
				t.Fatalf("%d.%s.json embedded copy differs from catalog/scaled (%v)", n, name, err)
			}
		}
	}
}

func TestLoadVerifiesEverySize(t *testing.T) {
	for _, n := range Sizes() {
		c, err := Load(n)
		if err != nil {
			t.Fatal(err)
		}
		if c.Size != n || len(c.Catalog.Tools) != n || len(c.Real) != 10 || len(c.Mocks.IDs()) != n-10 ||
			c.ID != fmt.Sprintf("billing-scaled-%d", n) || c.Mocks.CatalogSHA256() != c.SHA256 || c.Catalog.Hash != c.SHA256 {
			t.Fatalf("size %d: %+v", n, c)
		}
		for id := range c.Real {
			if c.Mocks.Has(id) {
				t.Fatalf("real tool %s mocked", id)
			}
		}
	}
	for _, n := range []int{0, 10, 99, 101, 999} {
		if _, err := Load(n); !errors.Is(err, ErrUnsupported) {
			t.Fatalf("size %d: %v", n, err)
		}
	}
}

func TestTamperFailsClosed(t *testing.T) {
	m, s, k, _ := Files(100)
	m1000, s1000, k1000, _ := Files(1000)
	flip := func(b []byte, needle string) []byte {
		i := bytes.Index(b, []byte(needle))
		if i < 0 {
			t.Fatalf("needle %q absent", needle)
		}
		out := append([]byte(nil), b...)
		out[i] ^= 0x01
		return out
	}
	for name, in := range map[string][3][]byte{
		"manifest byte":      {flip(m, `"size"`), s, k},
		"snapshot byte":      {m, flip(s, "fictional"), k},
		"mocks byte":         {m, s, flip(k, `"records"`)},
		"snapshot of 1000":   {m, s1000, k},
		"mocks of 1000":      {m, s, k1000},
		"manifest of 1000":   {m1000, s, k},
		"empty":              {nil, nil, nil},
		"trailing newline":   {append(append([]byte(nil), m...), '\n'), s, k},
		"snapshot truncated": {m, s[:len(s)-2], k},
	} {
		if _, err := Verify(100, in[0], in[1], in[2]); !errors.Is(err, ErrIntegrity) {
			t.Fatalf("%s accepted: %v", name, err)
		}
	}
	if _, err := Verify(1000, m1000, s1000, k1000); err != nil {
		t.Fatal(err)
	}
}

func TestFamilyV2EmbeddedCopiesAndLoad(t *testing.T) {
	for _, n := range SizesFamily(FamilyV2) {
		m, s, k, err := FilesFamily(FamilyV2, n)
		if err != nil {
			t.Fatal(err)
		}
		for name, got := range map[string][]byte{"manifest": m, "snapshot": s, "mocks": k} {
			want, err := os.ReadFile(fmt.Sprintf("../../../catalog/scaled-v2/%d.%s.json", n, name))
			if err != nil || !bytes.Equal(got, want) {
				t.Fatalf("v2 %d.%s.json embedded copy differs from catalog/scaled-v2 (%v)", n, name, err)
			}
		}
		c, err := LoadFamily(FamilyV2, n)
		if err != nil {
			t.Fatal(err)
		}
		if c.Family != FamilyV2 || len(c.Catalog.Tools) != n ||
			c.ID != fmt.Sprintf("billing-breadth-%d", n) || len(c.Real) != 10 || len(c.Mocks.IDs()) != n-10 {
			t.Fatalf("v2 size %d: %+v", n, c)
		}
		for id := range c.Real {
			if tl, _ := c.Tool(id); tl.Description != scaled.RealDescriptionsV2[id] {
				t.Fatalf("real %s not overlaid", id)
			}
		}
		if n == 10 {
			if _, err := Load(10); !errors.Is(err, ErrUnsupported) {
				t.Fatal("family 1 serves size 10")
			}
			continue
		}
		v1, err := Load(n)
		if err != nil || c.SHA256 == v1.SHA256 {
			t.Fatalf("v1 size %d: %v", n, err)
		}
		// A v1 manifest is not a v2 catalog, and vice versa.
		mv1, sv1, kv1, _ := Files(n)
		if _, err := VerifyFamily(FamilyV2, n, mv1, sv1, kv1); !errors.Is(err, ErrIntegrity) {
			t.Fatalf("v1 bytes accepted as v2: %v", err)
		}
		if _, err := Verify(n, m, s, k); !errors.Is(err, ErrIntegrity) {
			t.Fatalf("v2 bytes accepted as v1: %v", err)
		}
	}
	for _, f := range []string{"", "3"} {
		if _, err := LoadFamily(f, 100); !errors.Is(err, ErrUnsupported) {
			t.Fatalf("family %q: %v", f, err)
		}
	}
	if _, err := LoadFamily(FamilyV2, 50); !errors.Is(err, ErrUnsupported) {
		t.Fatal("v2 size 50 served")
	}
	// Tampering with a real description is an integrity failure.
	m, snap, k, _ := FilesFamily(FamilyV2, 10)
	bad := bytes.Replace(snap, []byte("List customers in the billing account"), []byte("List customers in the billing accounts"), 1)
	if _, err := VerifyFamily(FamilyV2, 10, m, bad, k); !errors.Is(err, ErrIntegrity) {
		t.Fatalf("tampered description: %v", err)
	}
}
