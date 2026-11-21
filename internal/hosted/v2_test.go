package hosted

import (
	"os"
	"testing"
	"time"
)

// freshInvocation loads a contract example and re-admits it now: timestamps
// are refreshed and the admission hash is rebound in request and grant.
func freshInvocation(t *testing.T, path string) Object {
	t.Helper()
	b, e := os.ReadFile(path)
	if e != nil {
		t.Fatal(e)
	}
	v, e := Parse(b, true)
	if e != nil {
		t.Fatal(e)
	}
	m := v.(map[string]any)
	a := Obj(m, "admission")
	now := time.Now().UTC().Truncate(time.Second).Format(time.RFC3339)
	for _, k := range []string{"admitted_at", "endpoint_checked_at", "privacy_checked_at", "compatibility_checked_at", "key_checked_at"} {
		a[k] = now
	}
	for _, row := range []Object{Obj(m, "request"), Obj(m, "reserved_grant")} {
		row["admission_hash"] = CanonicalHash(a)
	}
	return m
}

func validate(m Object) error {
	raw, e := Canonical(m)
	if e != nil {
		return e
	}
	_, e = ValidateInvocation(raw, time.Now())
	return e
}

func TestInvocationV2AcceptsPinnedStrategies(t *testing.T) {
	if e := validate(freshInvocation(t, "../../contracts/hosted/v1/invocation.example.json")); e != nil {
		t.Fatalf("v1 invocation: %v", e)
	}
	if e := validate(freshInvocation(t, "../../contracts/hosted/v2/invocation.example.json")); e != nil {
		t.Fatalf("v2 invocation: %v", e)
	}
	for _, strategy := range []string{"semantic_top_k", "hierarchical"} {
		m := freshInvocation(t, "../../contracts/hosted/v2/invocation.example.json")
		q := Obj(m, "request")
		q["strategy"] = strategy
		Obj(q, "retrieval")["exposure"] = strategy
		if e := validate(m); e != nil {
			t.Fatalf("%s: %v", strategy, e)
		}
	}
	m := freshInvocation(t, "../../contracts/hosted/v2/invocation.example.json")
	q := Obj(m, "request")
	q["strategy"] = "full_context"
	q["retrieval"] = Object{"exposure": "full_context", "catalog_size": 10, "k": nil, "index_sha256": nil, "embedder_config_sha256": nil}
	if e := validate(m); e != nil {
		t.Fatalf("full_context: %v", e)
	}
}

func TestInvocationV2RejectsInconsistentPins(t *testing.T) {
	sha := "6fb1b38c37cee10a6d689471ca8776f5ce30cd19a56b12134359f111625716de"
	for name, edit := range map[string]func(Object){
		"pin labels another strategy": func(q Object) { Obj(q, "retrieval")["exposure"] = "semantic_top_k" },
		"ranked without index":        func(q Object) { Obj(q, "retrieval")["index_sha256"] = nil },
		"ranked without embedder":     func(q Object) { Obj(q, "retrieval")["embedder_config_sha256"] = nil },
		"ranked without k":            func(q Object) { Obj(q, "retrieval")["k"] = nil },
		"k outside the grid":          func(q Object) { Obj(q, "retrieval")["k"] = 4 },
		"pin missing":                 func(q Object) { delete(q, "retrieval") },
		"smoke exposure":              func(q Object) { Obj(q, "retrieval")["exposure"] = "smoke3" },
		"v1 request body":             func(q Object) { q["schema_version"] = 1 },
		"unknown strategy":            func(q Object) { q["strategy"] = "bm25"; Obj(q, "retrieval")["exposure"] = "bm25" },
		"budget changed":              func(q Object) { Obj(q, "budgets")["model_turns"] = 9 },
		"full context with index pin": func(q Object) {
			q["strategy"] = "full_context"
			q["retrieval"] = Object{"exposure": "full_context", "catalog_size": 10, "k": nil, "index_sha256": sha, "embedder_config_sha256": nil}
		},
		"full context with k": func(q Object) {
			q["strategy"] = "full_context"
			q["retrieval"] = Object{"exposure": "full_context", "catalog_size": 10, "k": 5, "index_sha256": nil, "embedder_config_sha256": nil}
		},
	} {
		m := freshInvocation(t, "../../contracts/hosted/v2/invocation.example.json")
		edit(Obj(m, "request"))
		if validate(m) == nil {
			t.Errorf("%s: accepted", name)
		}
	}
	// A v1 invocation cannot carry a retrieval pin, and v2 cannot omit one.
	m := freshInvocation(t, "../../contracts/hosted/v1/invocation.example.json")
	m["schema_version"] = 2
	if validate(m) == nil {
		t.Error("v1 request inside a v2 invocation accepted")
	}
	m = freshInvocation(t, "../../contracts/hosted/v2/invocation.example.json")
	m["schema_version"] = 1
	if validate(m) == nil {
		t.Error("v2 request inside a v1 invocation accepted")
	}
}
