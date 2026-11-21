package embed

import (
	"bytes"
	"errors"
	"io/fs"
	"os"
	"testing"
)

// TestProductionPinMatchesRegisteredContract guards the embedded pin against
// drift from its registered contract copy.
func TestProductionPinMatchesRegisteredContract(t *testing.T) {
	want, err := os.ReadFile("../../../contracts/retrieval/embedder/production-v1.json")
	if errors.Is(err, fs.ErrNotExist) {
		t.Skip("contract source is absent")
	}
	if err != nil || !bytes.Equal(want, productionJSON) {
		t.Fatal("internal/retrieval/embed/production.json differs from contracts/retrieval/embedder/production-v1.json", err)
	}
}
