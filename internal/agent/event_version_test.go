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
