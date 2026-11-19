package openrouter_test

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"testing"

	"mcpbench/internal/hosted"
)

func TestIndependentCanonicalWireParity(t *testing.T) {
	raw, err := os.ReadFile("wire_vectors.json")
	if err != nil {
		t.Fatal(err)
	}
	var vectors []struct {
		Name      string
		Input     string
		Canonical string
	}
	if err := json.Unmarshal(raw, &vectors); err != nil {
		t.Fatal(err)
	}
	for _, vector := range vectors {
		t.Run(vector.Name, func(t *testing.T) {
			value, err := hosted.Parse([]byte(vector.Input), true)
			if err != nil {
				t.Fatal(err)
			}
			actual, err := hosted.Canonical(value)
			if err != nil {
				t.Fatal(err)
			}
			if string(actual) != vector.Canonical {
				t.Fatalf("wire mismatch\nactual %q\nexpect %q", actual, vector.Canonical)
			}
			digest := sha256.Sum256([]byte(vector.Canonical))
			if hosted.CanonicalHash(value) != hex.EncodeToString(digest[:]) {
				t.Fatal("canonical hash mismatch")
			}
		})
	}
}

func TestIndependentCanonicalRejectsAmbiguousNumbersAndKeys(t *testing.T) {
	for _, input := range []string{
		`{"same":1,"same":2}`, `{"n":1.0}`, `{"n":1e0}`, `{"n":9007199254740992}`,
		`{"n":NaN}`, `{"n":Infinity}`, `{"n":-Infinity}`, `{"a":1} {"b":2}`,
		`{"é":1}`, `{"text":"\ud800"}`, `{"text":"\udfff"}`,
	} {
		t.Run(input, func(t *testing.T) {
			value, err := hosted.Parse([]byte(input), true)
			if err == nil {
				_, err = hosted.Canonical(value)
			}
			if err == nil {
				t.Fatal("accepted noncanonical or ambiguous input")
			}
		})
	}
}

func TestIndependentCanonicalNormalizesIntegerNegativeZero(t *testing.T) {
	// Python json.loads preserves integer semantics: -0 becomes integer 0.
	// canonical_bytes then emits 0, while Unicode string values stay unchanged.
	const input = `{"n":-0,"nested":[-0,{"text":"é 한국어","zero":-0}]}`
	const expected = `{"n":0,"nested":[0,{"text":"é 한국어","zero":0}]}`
	value, err := hosted.Parse([]byte(input), true)
	if err != nil {
		t.Fatal(err)
	}
	actual, err := hosted.Canonical(value)
	if err != nil {
		t.Fatal(err)
	}
	if string(actual) != expected {
		t.Fatalf("negative zero parity mismatch: got %q, want %q", actual, expected)
	}
	digest := sha256.Sum256([]byte(expected))
	if hosted.CanonicalHash(value) != hex.EncodeToString(digest[:]) {
		t.Fatal("negative zero canonical hash mismatch")
	}
}

func TestIndependentExactDecimalAccounting(t *testing.T) {
	vectors := []struct {
		raw, plain string
		up         bool
		nano       int64
	}{
		{"0", "0", true, 0}, {"10", "10", false, 10000000000},
		{"0.000000000000000001", "0.000000000000000001", true, 1},
		{"0.000000000000000001", "0.000000000000000001", false, 0},
		{"0.000000001000000001", "0.000000001000000001", true, 2},
		{"0.000000001000000001", "0.000000001000000001", false, 1},
		{"0.000000220", "0.000000220", true, 220},
	}
	for _, vector := range vectors {
		t.Run(vector.raw, func(t *testing.T) {
			_, nano, err := hosted.Decimal(vector.raw, vector.up)
			if err != nil || nano != vector.nano {
				t.Fatalf("exact debit/capacity mismatch: got %d err %v", nano, err)
			}
		})
	}
	for _, raw := range []string{"-1", "+1", "NaN", "Infinity", "0.0000000000000000001", "9999999999999999999999999999999999"} {
		t.Run("reject-"+raw, func(t *testing.T) {
			if _, _, err := hosted.Decimal(raw, true); err == nil {
				t.Fatal("accepted unsupported money")
			}
		})
	}
}
