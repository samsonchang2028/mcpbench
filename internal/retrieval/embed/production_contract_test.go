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

func TestPrecomputedRejectsZeroVector(t *testing.T) {
	id := Production()
	k := TextKey("query")
	if _, err := NewPrecomputed(id, map[string][]float64{k: make([]float64, id.Dimension)}); !errors.Is(err, ErrVectors) {
		t.Fatalf("zero vector accepted: %v", err)
	}
	if _, err := DecodeVector(EncodeVector(make([]float64, id.Dimension)), id.Dimension); err == nil {
		t.Fatal("zero vector decoded")
	}
}
