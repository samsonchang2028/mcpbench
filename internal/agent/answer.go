package agent

import (
	"encoding/json"
	"regexp"
	"strings"
)

// Read-task answers (final_answer_rule read_result_ids, fixed 2026-11-23 before any
// held-out attempt): record_ids are the business IDs written in the final answer
// text, in order of first appearance, restricted to IDs the agent actually received
// in successful tool results during this run. A hallucinated or never-observed ID
// is not a record ID. A run that saved a draft invoice reports none.
var answerToken = regexp.MustCompile(`[A-Z][A-Z0-9_-]{0,63}`)

// observeIDs adds every string value of a "*_id" key in a tool result payload.
func observeIDs(raw json.RawMessage, seen map[string]bool) {
	var v any
	if json.Unmarshal(raw, &v) != nil {
		return
	}
	var walk func(any)
	walk = func(v any) {
		switch x := v.(type) {
		case map[string]any:
			for k, e := range x {
				if s, ok := e.(string); ok && strings.HasSuffix(k, "_id") && businessID.MatchString(s) {
					seen[s] = true
				}
				walk(e)
			}
		case []any:
			for _, e := range x {
				walk(e)
			}
		}
	}
	walk(v)
}

// answerRecordIDs extracts observed business IDs from the answer text.
func answerRecordIDs(text string, seen map[string]bool) []string {
	out, dup := []string{}, map[string]bool{}
	for _, loc := range answerToken.FindAllStringIndex(text, -1) {
		// Whole tokens only: not part of a longer alphanumeric run.
		if loc[0] > 0 && isIDByte(text[loc[0]-1]) || loc[1] < len(text) && isIDByte(text[loc[1]]) {
			continue
		}
		id := strings.TrimRight(text[loc[0]:loc[1]], "-_")
		if seen[id] && !dup[id] && len(out) < 100 {
			dup[id] = true
			out = append(out, id)
		}
	}
	return out
}

func isIDByte(b byte) bool {
	return b >= 'A' && b <= 'Z' || b >= 'a' && b <= 'z' || b >= '0' && b <= '9' || b == '_'
}
