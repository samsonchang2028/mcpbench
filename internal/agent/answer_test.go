package agent

import (
	"encoding/json"
	"reflect"
	"testing"
)

func TestAnswerRecordIDsUseOnlyObservedIDs(t *testing.T) {
	seen := map[string]bool{}
	observeIDs(json.RawMessage(`{"projects":[{"project_id":"PRJ-7F3A","customer_id":"CUST-001","name":"Lantern Launch"},{"project_id":"PRJ-9C2E"}],"next_cursor":null}`), seen)
	observeIDs(json.RawMessage(`{"timesheets":[{"timesheet_id":"TS-8B4D","project_id":"PRJ-7F3A"}]}`), seen)
	for _, c := range []struct {
		text string
		want []string
	}{
		{"PRJ-7F3A", []string{"PRJ-7F3A"}},
		{"The project ID is **PRJ-7F3A**.", []string{"PRJ-7F3A"}},
		{"TS-8B4D, TS-8B4D and PRJ-7F3A", []string{"TS-8B4D", "PRJ-7F3A"}},
		{"PRJ-0000 was never returned", []string{}},
		{"XPRJ-7F3A or PRJ-7F3AB are not tokens of it", []string{}},
		{"lowercase prj-7f3a is not an ID", []string{}},
		{"no ids here", []string{}},
	} {
		if got := answerRecordIDs(c.text, seen); !reflect.DeepEqual(got, c.want) {
			t.Fatalf("%q: got %v want %v", c.text, got, c.want)
		}
	}
	// Keys that are not *_id never contribute.
	other := map[string]bool{}
	observeIDs(json.RawMessage(`{"name":"PRJ-7F3A","note":"CUST-001"}`), other)
	if len(other) != 0 {
		t.Fatalf("%v", other)
	}
}
