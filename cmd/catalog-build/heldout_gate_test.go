package main

import (
	"crypto/sha256"
	"encoding/hex"
	"io"
	"os"
	"path/filepath"
	"testing"
)

func TestHeldOutGateRequiresRegisteredHash(t *testing.T) {
	dir := t.TempDir()
	dev := `{"schema_version":1,"task_id":"dev-task","split":"development","prompt":"development prompt"}`
	held := `{"schema_version":1,"task_id":"held-task","split":"held_out","prompt":"held out prompt"}`
	os.WriteFile(filepath.Join(dir, "dev.json"), []byte(dev), 0o600)
	os.WriteFile(filepath.Join(dir, "held.json"), []byte(held), 0o600)
	sum := sha256.Sum256([]byte(held))
	glob := filepath.Join(dir, "*.json")
	defer func() { heldOutAfter = "" }()
	count := func() int {
		qs, _, _, err := developmentQueries(glob, io.Discard)
		if err != nil {
			t.Fatal(err)
		}
		return len(qs)
	}
	heldOutAfter = ""
	if n := count(); n != 1 {
		t.Fatalf("held-out prompt read without gate: %d queries", n)
	}
	unlisted := filepath.Join(dir, "prereg-unlisted.md")
	os.WriteFile(unlisted, []byte("no hashes here"), 0o600)
	heldOutAfter = unlisted
	if n := count(); n != 1 {
		t.Fatalf("unregistered held-out task included: %d", n)
	}
	listed := filepath.Join(dir, "prereg.md")
	os.WriteFile(listed, []byte("| held-task | `"+hex.EncodeToString(sum[:])+"` |"), 0o600)
	heldOutAfter = listed
	if n := count(); n != 2 {
		t.Fatalf("registered held-out task not included: %d", n)
	}
}
