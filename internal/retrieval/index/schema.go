package index

import (
	"bytes"
	"encoding/json"
	"unicode/utf8"

	"github.com/google/jsonschema-go/jsonschema"
)

var jsonTypes = map[string]bool{"array": true, "boolean": true, "integer": true, "null": true,
	"number": true, "object": true, "string": true}

// subschema keywords whose value is a schema, a map of schemas or a list of schemas.
var (
	oneSchema  = []string{"additionalItems", "additionalProperties", "contains", "else", "if", "items", "not", "propertyNames", "then", "unevaluatedItems", "unevaluatedProperties"}
	mapSchema  = []string{"$defs", "definitions", "dependentSchemas", "patternProperties", "properties"}
	listSchema = []string{"allOf", "anyOf", "oneOf", "prefixItems"}
)

// ValidateSchema accepts one tool input schema: at most maxBytes of strict
// UTF-8 JSON, an object schema (top-level "type":"object", "properties" an
// object when present), every nested "type" a JSON Schema type name, and a
// schema that compiles with only local references. Anything else is ErrInvalid
// (ErrLimit when over size). The bytes themselves are never rewritten.
func ValidateSchema(raw []byte, maxBytes int) error {
	if len(raw) > maxBytes {
		return ErrLimit
	}
	if !utf8.Valid(raw) {
		return ErrInvalid
	}
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.UseNumber()
	var v any
	if dec.Decode(&v) != nil || dec.More() {
		return ErrInvalid
	}
	top, ok := v.(map[string]any)
	if !ok || top["type"] != "object" {
		return ErrInvalid
	}
	if p, ok := top["properties"]; ok {
		if _, ok := p.(map[string]any); !ok {
			return ErrInvalid
		}
	}
	if !typesOK(top, 0) {
		return ErrInvalid
	}
	var s jsonschema.Schema
	if json.Unmarshal(raw, &s) != nil {
		return ErrInvalid
	}
	if _, err := s.Resolve(nil); err != nil {
		return ErrInvalid
	}
	return nil
}

func typesOK(v any, depth int) bool {
	if depth > 64 {
		return false
	}
	m, ok := v.(map[string]any)
	if !ok {
		_, isBool := v.(bool)
		return isBool
	}
	switch t := m["type"].(type) {
	case nil:
		if _, present := m["type"]; present {
			return false
		}
	case string:
		if !jsonTypes[t] {
			return false
		}
	case []any:
		if len(t) == 0 {
			return false
		}
		for _, x := range t {
			if s, ok := x.(string); !ok || !jsonTypes[s] {
				return false
			}
		}
	default:
		return false
	}
	for _, k := range oneSchema {
		if c, ok := m[k]; ok && !typesOK(c, depth+1) {
			return false
		}
	}
	for _, k := range mapSchema {
		if c, ok := m[k]; ok {
			cm, ok := c.(map[string]any)
			if !ok {
				return false
			}
			for _, x := range cm {
				if !typesOK(x, depth+1) {
					return false
				}
			}
		}
	}
	for _, k := range listSchema {
		if c, ok := m[k]; ok {
			cl, ok := c.([]any)
			if !ok {
				return false
			}
			for _, x := range cl {
				if !typesOK(x, depth+1) {
					return false
				}
			}
		}
	}
	return true
}
