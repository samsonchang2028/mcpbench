package agent

import (
	"bytes"
	"encoding/json"
	"os"
	"testing"
)

func TestEventVersionsAndEmbeddedIdentity(t *testing.T) {
	schema, err := os.ReadFile("../../contracts/v2/event.schema.json")
	if err != nil || !bytes.Equal(schema, eventV2SchemaBytes) {
		t.Fatal("v2 embedded schema drift", err)
	}
	for _, version := range []string{"v1", "v2"} {
		raw, err := os.ReadFile("../../contracts/" + version + "/event.example.json")
		if err != nil || Validate("Event", raw) != nil {
			t.Fatal("registered Event rejected", version, err)
		}
		if version == "v2" {
			var event map[string]any
			if err := json.Unmarshal(raw, &event); err != nil {
				t.Fatal(err)
			}
			event["schema_version"] = 1
			old, _ := json.Marshal(event)
			if Validate("Event", old) == nil {
				t.Fatal("v1 silently widened")
			}
			event["schema_version"] = 2
			delete(event, "stream_id")
			missing, _ := json.Marshal(event)
			if Validate("Event", missing) == nil {
				t.Fatal("missing UUID accepted")
			}
		}
	}
}

func TestV3EmbeddedIdentityAndExamples(t *testing.T) {
	schema, err := os.ReadFile("../../contracts/v3/schema.json")
	if err != nil || !bytes.Equal(schema, v3SchemaBytes) {
		t.Fatal("v3 embedded schema drift", err)
	}
	for _, name := range []string{"full-context", "semantic", "hybrid", "hierarchical"} {
		raw, err := os.ReadFile("../../contracts/v3/event-retrieval-" + name + ".example.json")
		if err != nil || Validate("Event", raw) != nil {
			t.Fatal("v3 example rejected", name, err)
		}
	}
	raw, err := os.ReadFile("../../contracts/v3/agent-request.example.json")
	if err != nil || Validate("AgentRequest", raw) != nil {
		t.Fatal("v3 request rejected", err)
	}
	// Fractional scores stay confined to their v3 keys.
	if Validate("AgentRequest", bytes.Replace(raw, []byte(`"temperature": 0`), []byte(`"temperature": 0.5`), 1)) == nil {
		t.Fatal("decimal accepted outside the allowed keys")
	}
}
