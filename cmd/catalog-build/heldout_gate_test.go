package main

import (
	"crypto/sha256"
	"encoding/hex"
	"io"
	"os"
	"path/filepath"
	"strings"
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

// T049: protocol v2 indexes record protocol_id v2, and their held-out gate is
// only the campaign-v2 preregistration.
func TestProtocolV2GateAndNotice(t *testing.T) {
	defer func() { heldOutAfter, protocolID = "", "mcpbench-retrieval-v1" }()
	protocolID = "mcpbench-retrieval-v2"
	heldOutAfter = ""
	if checkHeldOutGate() != nil || !strings.Contains(heldOutNoticeText(), "PREREGISTRATION-v2.md") || !strings.HasPrefix(heldOutNoticeText(), "not included") {
		t.Fatalf("v2 dev-only notice %q", heldOutNoticeText())
	}
	heldOutAfter = "docs/benchmark/PREREGISTRATION.md"
	if checkHeldOutGate() == nil {
		t.Fatal("v2 accepted the v1 preregistration as held-out gate")
	}
	heldOutAfter = "docs/benchmark/PREREGISTRATION-v2.md"
	if checkHeldOutGate() != nil || !strings.HasPrefix(heldOutNoticeText(), "included: held-out v2") {
		t.Fatalf("v2 gate: %q", heldOutNoticeText())
	}
	protocolID = "mcpbench-retrieval-v1"
	if checkHeldOutGate() != nil || strings.Contains(heldOutNoticeText(), "v2") {
		t.Fatal("v1 gate or notice changed")
	}
}
