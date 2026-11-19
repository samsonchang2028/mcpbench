package hosted

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestCanonicalEscapesAndNumbers(t *testing.T) {
	v := Object{"text": "<>&\u2028\u2029é😀\\u2028", "n": json.Number("9007199254740991")}
	b, e := Canonical(v)
	if e != nil || string(b) != "{\"n\":9007199254740991,\"text\":\"<>&\u2028\u2029é😀\\\\u2028\"}" {
		t.Fatalf("%q %v", b, e)
	}
	for _, v := range []any{Object{"n": float64(1)}, Object{"n": json.Number("1e0")}} {
		if _, e := Canonical(v); e == nil {
			t.Fatal("unsupported canonical value")
		}
	}
}

func TestCanonicalUnicodeKeysAndNegativeZero(t *testing.T) {
	// Python: json.dumps(json.loads(...), ensure_ascii=False, sort_keys=True,
	// separators=(',', ':')). Unicode tool-argument names are valid JSON keys.
	v := Object{"é": json.Number("-0"), "😀": Object{"零": json.Number("-0")}, "a": 1}
	b, e := Canonical(v)
	if e != nil || string(b) != `{"a":1,"é":0,"😀":{"零":0}}` {
		t.Fatalf("%q %v", b, e)
	}
}
func TestExactDecimals(t *testing.T) {
	for _, tc := range []struct {
		s    string
		up   bool
		want int64
	}{{"2.2e-7", true, 220}, {"0.0000000001", true, 1}, {"0.0000000001", false, 0}, {"10", false, 10000000000}} {
		_, n, e := Decimal(tc.s, tc.up)
		if e != nil || n != tc.want {
			t.Fatalf("%+v %d %v", tc, n, e)
		}
	}
	for _, s := range []string{"1/2", "-1", "+1", "NaN", "1e999999999", "0.0000000000000000001", "11"} {
		if _, _, e := Decimal(s, true); e == nil {
			t.Fatal("accepted unsupported decimal")
		}
	}
}
func TestDuplicateDepthAndUnicode(t *testing.T) {
	for _, s := range []string{`{"a":1,"a":2}`, `{"n":1.0}`, `{"x":"\ud800"}`, strings.Repeat("[", 34) + "1" + strings.Repeat("]", 34)} {
		if _, e := Parse([]byte(s), true); e == nil {
			t.Fatal("invalid accepted")
		}
	}
}
