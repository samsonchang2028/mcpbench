package served

import (
	"bytes"
	"errors"
	"fmt"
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
