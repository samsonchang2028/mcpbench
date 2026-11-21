package hosted

import (
	"bytes"
	"errors"
	"io/fs"
	"os"
	"path/filepath"
	"testing"
)

// TestEmbeddedContractCopiesMatchSource guards the embedded byte copies against
// drift from their frozen contract sources. It skips only when the source tree
// is absent (for example in an isolated module copy).
func TestEmbeddedContractCopiesMatchSource(t *testing.T) {
	for _, tc := range []struct {
		name     string
		source   string
		embedded []byte
	}{
		{"schema.json", filepath.Join("..", "..", "contracts", "hosted", "v1", "schema.json"), schema},
		{"legacy-schema.json", filepath.Join("..", "..", "contracts", "v1", "schema.json"), legacy},
		{"schema-v2.json", filepath.Join("..", "..", "contracts", "hosted", "v2", "schema.json"), schemaV2},
	} {
		t.Run(tc.name, func(t *testing.T) {
			want, e := os.ReadFile(tc.source)
			if errors.Is(e, fs.ErrNotExist) {
				t.Skipf("contract source %s is absent", tc.source)
			}
			if e != nil {
				t.Fatal(e)
			}
			if !bytes.Equal(tc.embedded, want) {
				t.Fatalf("embedded %s differs from %s", tc.name, tc.source)
			}
		})
	}
}
