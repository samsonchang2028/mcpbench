// Package hosted implements the frozen offline hosted wire and exact accounting.
package hosted

import (
	"bytes"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/big"
	"reflect"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
	"unicode/utf8"

	"github.com/google/jsonschema-go/jsonschema"
)

//go:embed schema.json
var schema []byte

//go:embed legacy-schema.json
var legacy []byte

//go:embed schema-v2.json
var schemaV2 []byte
var ErrInvalid = errors.New("invalid hosted contract")
var schemas sync.Map

type Object = map[string]any

func Obj(m Object, k string) Object { v, _ := m[k].(map[string]any); return v }
func Str(m Object, k string) string { v, _ := m[k].(string); return v }
func Int(m Object, k string) int64 {
	switch n := m[k].(type) {
	case json.Number:
		v, _ := n.Int64()
		return v
	case int:
		return int64(n)
	case int64:
		return n
	case float64:
		return int64(n)
	}
	return 0
}
func Hash(b []byte) string { h := sha256.Sum256(b); return hex.EncodeToString(h[:]) }

// Parse rejects duplicate object names, invalid Unicode, nesting, trailing data,
// and oversized documents. Numeric lexemes are retained without float conversion.
func Parse(b []byte, integers bool) (any, error) {
	if len(b) > 1048576 || !utf8.Valid(b) {
		return nil, ErrInvalid
	}
	// Validate surrogate escapes before encoding/json can replace them.
	for i := 0; i < len(b); i++ {
		if b[i] != '\\' {
			continue
		}
		i++
		if i >= len(b) || b[i] != 'u' {
			continue
		}
		if i+4 >= len(b) {
			return nil, ErrInvalid
		}
		n, e := strconv.ParseUint(string(b[i+1:i+5]), 16, 16)
		if e != nil {
			return nil, ErrInvalid
		}
		i += 4
		if n >= 0xd800 && n <= 0xdbff {
			if i+6 >= len(b) || string(b[i+1:i+3]) != "\\u" {
				return nil, ErrInvalid
			}
			m, e := strconv.ParseUint(string(b[i+3:i+7]), 16, 16)
			if e != nil || m < 0xdc00 || m > 0xdfff {
				return nil, ErrInvalid
			}
			i += 6
		} else if n >= 0xdc00 && n <= 0xdfff {
			return nil, ErrInvalid
		}
	}
	d := json.NewDecoder(bytes.NewReader(b))
	d.UseNumber()
	var walk func(int) (any, error)
	walk = func(depth int) (any, error) {
		if depth > 32 {
			return nil, ErrInvalid
		}
		t, e := d.Token()
		if e != nil {
			return nil, ErrInvalid
		}
		switch x := t.(type) {
		case json.Delim:
			switch x {
			case '{':
				m := Object{}
				for d.More() {
					k, e := d.Token()
					if e != nil {
						return nil, ErrInvalid
					}
					s, ok := k.(string)
					if !ok {
						return nil, ErrInvalid
					}
					if _, ok = m[s]; ok {
						return nil, ErrInvalid
					}
					v, e := walk(depth + 1)
					if e != nil {
						return nil, e
					}
					m[s] = v
				}
				_, e = d.Token()
				return m, e
			case '[':
				a := []any{}
				for d.More() {
					v, e := walk(depth + 1)
					if e != nil {
						return nil, e
					}
					a = append(a, v)
				}
				_, e = d.Token()
				return a, e
			}
			return nil, ErrInvalid
		case json.Number:
			if integers {
				if strings.ContainsAny(string(x), ".eE") {
					return nil, ErrInvalid
				}
				n, e := x.Int64()
				if e != nil || n > 9007199254740991 || n < -9007199254740991 {
					return nil, ErrInvalid
				}
				if n == 0 {
					return json.Number("0"), nil
				}
			}
			return x, nil
		default:
			return t, nil
		}
	}
	v, e := walk(0)
	if e != nil {
		return nil, ErrInvalid
	}
	if _, e = d.Token(); e != io.EOF {
		return nil, ErrInvalid
	}
	return v, nil
}

// Canonical matches Python ensure_ascii=False, sorted keys, compact integer JSON.
func Canonical(v any) ([]byte, error) {
	var check func(reflect.Value) bool
	check = func(v reflect.Value) bool {
		if !v.IsValid() {
			return true
		}
		if v.Kind() == reflect.Interface || v.Kind() == reflect.Pointer {
			if v.IsNil() {
				return true
			}
			return check(v.Elem())
		}
		if v.Type() == reflect.TypeOf(json.Number("")) {
			n, e := json.Number(v.String()).Int64()
			return e == nil && !strings.ContainsAny(v.String(), ".eE") && n >= -9007199254740991 && n <= 9007199254740991
		}
		switch v.Kind() {
		case reflect.Float32, reflect.Float64:
			return false
		case reflect.String:
			return utf8.ValidString(v.String())
		case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64:
			return v.Int() >= -9007199254740991 && v.Int() <= 9007199254740991
		case reflect.Uint, reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
			return v.Uint() <= 9007199254740991
		case reflect.Map:
			if v.Type().Key().Kind() != reflect.String {
				return false
			}
			for _, k := range v.MapKeys() {
				if !utf8.ValidString(k.String()) {
					return false
				}
				for _, r := range k.String() {
					if r > 127 {
						return false
					}
				}
				if !check(v.MapIndex(k)) {
					return false
				}
			}
		case reflect.Slice, reflect.Array:
			for i := 0; i < v.Len(); i++ {
				if !check(v.Index(i)) {
					return false
				}
			}
		case reflect.Struct:
			for i := 0; i < v.NumField(); i++ {
				if !check(v.Field(i)) {
					return false
				}
			}
		}
		return true
	}
	if !check(reflect.ValueOf(v)) {
		return nil, ErrInvalid
	}
	var b bytes.Buffer
	e := json.NewEncoder(&b)
	e.SetEscapeHTML(false)
	if e.Encode(v) != nil {
		return nil, ErrInvalid
	}
	// Normalize integer -0 exactly as Python's JSON decoder/canonical encoder.
	// Parsing also checks Unicode and integer limits after custom JSON marshaling.
	normalized, err := Parse(bytes.TrimSuffix(b.Bytes(), []byte("\n")), true)
	if err != nil {
		return nil, ErrInvalid
	}
	b.Reset()
	if e.Encode(normalized) != nil {
		return nil, ErrInvalid
	}
	raw := bytes.TrimSuffix(b.Bytes(), []byte("\n"))
	var out bytes.Buffer
	for i := 0; i < len(raw); i++ {
		if raw[i] == byte(92) && i+1 < len(raw) {
			if i+5 < len(raw) && (string(raw[i:i+6]) == `\u2028` || string(raw[i:i+6]) == `\u2029`) {
				if raw[i+5] == byte(56) {
					out.WriteString("\u2028")
				} else {
					out.WriteString("\u2029")
				}
				i += 5
				continue
			}
			out.WriteByte(raw[i])
			i++
			out.WriteByte(raw[i])
			continue
		}
		out.WriteByte(raw[i])
	}
	raw = out.Bytes()
	return raw, nil
}
func CanonicalHash(v any) string {
	b, e := Canonical(v)
	if e != nil {
		return ""
	}
	return Hash(b)
}
func Shape(kind string, v any) error {
	cached, ok := schemas.Load(kind)
	if !ok {
		var root, old, v2 Object
		if json.Unmarshal(schema, &root) != nil || json.Unmarshal(legacy, &old) != nil || json.Unmarshal(schemaV2, &v2) != nil {
			return ErrInvalid
		}
		defs := Obj(root, "$defs")
		for _, src := range []Object{old, v2} {
			for k, v := range Obj(src, "$defs") {
				if _, dup := defs[k]; dup {
					return ErrInvalid
				}
				defs[k] = v
			}
		}
		var rewrite func(any)
		rewrite = func(v any) {
			switch x := v.(type) {
			case map[string]any:
				for k, v := range x {
					if k == "$ref" {
						if s, ok := v.(string); ok {
							s = strings.ReplaceAll(s, "https://mcpbench.local/contracts/v1/schema.json", "")
							x[k] = strings.ReplaceAll(s, "https://mcpbench.local/contracts/hosted/v1/schema.json", "")
						}
					} else {
						rewrite(v)
					}
				}
			case []any:
				for _, v := range x {
					rewrite(v)
				}
			}
		}
		rewrite(root)
		root["$ref"] = "#/$defs/" + kind
		b, _ := json.Marshal(root)
		var s jsonschema.Schema
		if json.Unmarshal(b, &s) != nil {
			return ErrInvalid
		}
		r, e := s.Resolve(nil)
		if e != nil {
			return ErrInvalid
		}
		cached = r
		schemas.Store(kind, r)
	}
	// jsonschema-go accepts native JSON float/integer values, not json.Number.
	b, e := Canonical(v)
	if e != nil {
		return ErrInvalid
	}
	var native any
	if json.Unmarshal(b, &native) != nil || cached.(*jsonschema.Resolved).Validate(native) != nil {
		return ErrInvalid
	}
	return nil
}

// Decimal normalizes exact JSON decimal/exponent lexemes and rounds debit upward
// (or capacity downward). Precision and monetary bounds fail closed.
var decimalLexeme = regexp.MustCompile(`^(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]{1,3})?$`)

func Decimal(s string, up bool) (string, int64, error) {
	if len(s) == 0 || len(s) > 128 || !decimalLexeme.MatchString(s) || strings.HasPrefix(s, "-") || strings.HasPrefix(s, "+") {
		return "", 0, ErrInvalid
	}
	r, ok := new(big.Rat).SetString(s)
	if !ok || r.Sign() < 0 {
		return "", 0, ErrInvalid
	}
	// A finite decimal with <=18 fraction digits must be exact at 10^18 scale.
	scale := new(big.Int).Exp(big.NewInt(10), big.NewInt(18), nil)
	n := new(big.Int).Mul(r.Num(), scale)
	q, rem := new(big.Int), new(big.Int)
	q.QuoRem(n, r.Denom(), rem)
	if rem.Sign() != 0 {
		return "", 0, ErrInvalid
	}
	digits := q.String()
	if len(digits) > 29 {
		return "", 0, ErrInvalid
	}
	for len(digits) <= 18 {
		digits = "0" + digits
	}
	plain := digits[:len(digits)-18] + "." + digits[len(digits)-18:]
	plain = strings.TrimRight(strings.TrimRight(plain, "0"), ".")
	nano, rest := new(big.Int), new(big.Int)
	nano.QuoRem(q, big.NewInt(1000000000), rest)
	if up && rest.Sign() > 0 {
		nano.Add(nano, big.NewInt(1))
	}
	if !nano.IsInt64() || nano.Int64() > 10000000000 {
		return "", 0, ErrInvalid
	}
	return plain, nano.Int64(), nil
}
func CallBound(c Object) (int64, error) {
	rates := Obj(c, "token_rates_nano_usd_per_million")
	sum := func(keys ...string) *big.Int {
		n := new(big.Int)
		for _, k := range keys {
			n.Add(n, big.NewInt(Int(rates, k)))
		}
		return n
	}
	n := new(big.Int).Mul(big.NewInt(Int(c, "provider_context_tokens")), sum("prompt", "cache_read", "cache_write"))
	n.Add(n, new(big.Int).Mul(big.NewInt(Int(c, "provider_completion_tokens")), sum("completion", "reasoning")))
	n.Add(n, big.NewInt(999999))
	n.Div(n, big.NewInt(1000000))
	n.Add(n, big.NewInt(Int(c, "request_fee_nano_usd")))
	if !n.IsInt64() || n.Sign() < 0 || n.Int64() > 10000000000 {
		return 0, ErrInvalid
	}
	return n.Int64(), nil
}

// Profile is one allowed hosted inference profile (contracts/HOSTED_PROTOCOL.md
// "Inference profiles"; Python table contracts/hosted_validate.py PROFILES).
// The schema's anyOf branches already reject a config that mixes profile fields;
// ProfileOf selects the request parameters and preflight for a validated config.
type Profile struct {
	ModelID          string
	ProviderSlug     string // pinned by the schema for P2 only; P1 is pinned by the host plan
	ContextTokens    int64
	CompletionTokens int64
	InputBound       int64  // input_tokens_upper_bound limit (P1: maximum, P2: exact value)
	InputBoundMethod string // conservative_byte_bound (P1) or provider_context_limit (P2)
	FramingBytes     int    // P1 byte bound: len(request)+FramingBytes <= InputBound
	MaxRequestBytes  int    // P2 wire preflight: len(request) <= MaxRequestBytes
	EmptyTransforms  bool   // P2 sends "transforms": [] so OpenRouter never trims the prompt
	ModelTimeoutMS   int64  // per-call deadline (P1 120000, P2 300000)
	TaskTimeoutMS    int64  // attempt deadline (300000 for both; see HOSTED_PROTOCOL.md)
}

var Profiles = []Profile{
	{ModelID: "openai/gpt-oss-20b", ContextTokens: 8192, CompletionTokens: 1024, InputBound: 7168, InputBoundMethod: "conservative_byte_bound", FramingBytes: 512, ModelTimeoutMS: 120000, TaskTimeoutMS: 300000},
	{ModelID: "google/gemma-4-31b-it", ProviderSlug: "deepinfra/fp8", ContextTokens: 262144, CompletionTokens: 4096, InputBound: 262144 - 4096, InputBoundMethod: "provider_context_limit", MaxRequestBytes: 1000000, EmptyTransforms: true, ModelTimeoutMS: 300000, TaskTimeoutMS: 300000},
}

// ProfileOf returns the one profile whose model, context and completion budget
// (and pinned provider, when it has one) the config names; ok is false on a mix.
func ProfileOf(c Object) (Profile, bool) {
	for _, p := range Profiles {
		if Str(c, "model_id") == p.ModelID && Int(c, "context_tokens") == p.ContextTokens && Int(c, "completion_tokens") == p.CompletionTokens && Int(c, "model_timeout_ms") == p.ModelTimeoutMS && Int(c, "task_timeout_ms") == p.TaskTimeoutMS {
			if p.ProviderSlug != "" && Str(c, "provider_slug") != p.ProviderSlug {
				return Profile{}, false
			}
			for _, q := range Profiles {
				if q.ModelID != p.ModelID && q.ProviderSlug != "" && Str(c, "provider_slug") == q.ProviderSlug {
					return Profile{}, false
				}
			}
			return p, true
		}
	}
	return Profile{}, false
}

func same(a, b Object, keys ...string) bool {
	for _, k := range keys {
		if fmt.Sprint(a[k]) != fmt.Sprint(b[k]) {
			return false
		}
	}
	return true
}

// checkRetrievalPin applies the HostedRequestV2 cross-field rules: the pin
// labels the request strategy; full context carries no ranking pins and every
// ranked strategy pins k, index and embedder. The agent separately binds the
// pins to its trusted exposure and loaded index.
func checkRetrievalPin(q Object) error {
	r := Obj(q, "retrieval")
	if r == nil || Str(r, "exposure") != Str(q, "strategy") {
		return ErrInvalid
	}
	if Str(r, "exposure") == "full_context" {
		if r["k"] != nil || r["index_sha256"] != nil || r["embedder_config_sha256"] != nil {
			return ErrInvalid
		}
		return nil
	}
	if k := Int(r, "k"); (k != 3 && k != 5 && k != 10) || r["index_sha256"] == nil || r["embedder_config_sha256"] == nil {
		return ErrInvalid
	}
	return nil
}

func ValidateInvocation(b []byte, now time.Time) (Object, error) {
	v, e := Parse(b, true)
	if e != nil {
		return nil, ErrInvalid
	}
	m, ok := v.(map[string]any)
	kind := "HostedInvocation"
	if ok && Int(m, "schema_version") == 2 {
		kind = "HostedInvocationV2"
	}
	if !ok || Shape(kind, m) != nil {
		return nil, ErrInvalid
	}
	q, c, a, g := Obj(m, "request"), Obj(m, "config"), Obj(m, "admission"), Obj(m, "reserved_grant")
	if kind == "HostedInvocationV2" && checkRetrievalPin(q) != nil {
		return nil, ErrInvalid
	}
	if CanonicalHash(c) != Str(a, "config_hash") || CanonicalHash(a) != Str(q, "admission_hash") || !same(a, q, "run_id", "attempt_id", "config_hash", "grant_id") || !same(q, g, "run_id", "attempt_id", "config_hash", "grant_id", "admission_hash") || !same(c, a, "endpoint_evidence_hash", "privacy_evidence_hash", "compatibility_evidence_hash") {
		return nil, ErrInvalid
	}
	if (c["upstream_version"] == nil) != (c["version_missing_reason"] != nil) || Int(c, "provider_completion_tokens") > Int(c, "provider_context_tokens") {
		return nil, ErrInvalid
	}
	if p, ok := ProfileOf(c); !ok || Int(c, "provider_context_tokens") < p.ContextTokens || Int(c, "provider_completion_tokens") < p.CompletionTokens {
		return nil, ErrInvalid
	}
	admitted, e := time.Parse(time.RFC3339Nano, Str(a, "admitted_at"))
	if e != nil || now.Before(admitted) || now.Sub(admitted) > 60*time.Second {
		return nil, ErrInvalid
	}
	for k, seconds := range map[string]int64{"endpoint_checked_at": 3600, "privacy_checked_at": 3600, "compatibility_checked_at": 3600, "key_checked_at": 60} {
		t, e := time.Parse(time.RFC3339Nano, Str(a, k))
		if e != nil || t.After(admitted) || admitted.Sub(t) > time.Duration(seconds)*time.Second || now.Sub(t) > time.Duration(seconds)*time.Second {
			return nil, ErrInvalid
		}
	}
	_, limit, e := Decimal(Str(a, "key_limit_decimal_usd"), false)
	if e != nil || limit <= 0 || limit != Int(a, "key_limit_nano_usd") {
		return nil, ErrInvalid
	}
	_, remaining, e := Decimal(Str(a, "key_effective_remaining_decimal_usd"), false)
	if e != nil || remaining != Int(a, "key_effective_remaining_nano_usd") {
		return nil, ErrInvalid
	}
	lr, _ := new(big.Rat).SetString(Str(a, "key_limit_decimal_usd"))
	rr, _ := new(big.Rat).SetString(Str(a, "key_effective_remaining_decimal_usd"))
	if lr.Cmp(big.NewRat(10, 1)) > 0 || rr.Cmp(lr) > 0 {
		return nil, ErrInvalid
	}
	bound, e := CallBound(c)
	grant := Int(a, "grant_nano_usd")
	if e != nil || grant < 8*bound || grant > remaining || Int(g, "granted_nano_usd") != grant || Int(g, "outstanding_nano_usd") != grant || Int(g, "settled_nano_usd") != 0 || Str(g, "state") != "reserved" || len(g["request_ids"].([]any)) != 0 || len(g["generation_ids"].([]any)) != 0 || m["reserved_ledger_hash"] == a["ledger_hash"] {
		return nil, ErrInvalid
	}
	for x, y := range map[string]string{"context_tokens": "context_tokens", "output_tokens": "completion_tokens", "model_turns": "model_requests", "tool_calls": "tool_calls", "transient_retries": "transient_retries", "model_timeout_ms": "model_timeout_ms", "task_timeout_ms": "task_timeout_ms"} {
		if Int(Obj(q, "budgets"), x) != Int(c, y) {
			return nil, ErrInvalid
		}
	}
	return m, nil
}
