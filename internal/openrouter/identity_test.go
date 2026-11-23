package openrouter

import (
	"context"
	"io"
	"net/http"
	"strings"
	"testing"
)

func TestGenerationIdentityRequiresActualEndpointObservation(t *testing.T) {
	for _, tc := range []struct {
		name, body string
		valid      bool
	}{
		{"display-only", `{"data":{"id":"generation-1","model":"openai/gpt-oss-20b","provider_name":"FICTIONAL DISPLAY","is_byok":false}}`, false},
		{"explicit-optional-endpoint", `{"data":{"id":"generation-1","model":"openai/gpt-oss-20b","provider_endpoint_slug":"fictional-provider/offline-only","is_byok":false}}`, true},
		{"wrong-generation", `{"data":{"id":"other","model":"openai/gpt-oss-20b","provider_endpoint_slug":"fictional-provider/offline-only","is_byok":false}}`, false},
		{"byok", `{"data":{"id":"generation-1","model":"openai/gpt-oss-20b","provider_endpoint_slug":"fictional-provider/offline-only","is_byok":true}}`, false},
		{"secret-endpoint", `{"data":{"id":"generation-1","model":"openai/gpt-oss-20b","provider_endpoint_slug":"fictional-provider/offline-only","is_byok":false}}`, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			secrets := []string{}
			if tc.name == "secret-endpoint" {
				secrets = append(secrets, "fictional-provider/offline-only")
			}
			collector := GenerationIdentityCollector("fictional-test-key", secrets, roundTrip(func(r *http.Request) (*http.Response, error) {
				if r.Method != "GET" || r.URL.Scheme != "https" || r.URL.Host != "openrouter.ai" || r.URL.Path != "/api/v1/generation" || r.URL.Query().Get("id") != "generation-1" || r.Header.Get("Authorization") != "Bearer fictional-test-key" {
					t.Fatal("identity endpoint escaped")
				}
				return &http.Response{StatusCode: 200, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(tc.body))}, nil
			}), Pin{})
			v, e := collector(context.Background(), "generation-1")
			if tc.valid {
				if e != nil || v.ProviderSlug != "fictional-provider/offline-only" || len(v.EvidenceHash) != 64 {
					t.Fatalf("%+v %v", v, e)
				}
			} else if e == nil {
				t.Fatal("unproven endpoint accepted")
			}
		})
	}
}

const fictionalEndpoint = "00000000-0000-4000-8000-0000000000aa"

func providerRecord(provider, endpoint, status, final string) string {
	return `{"data":{"id":"generation-1","model":"openai/gpt-oss-20b","provider_name":"` + provider + `","is_byok":false,"provider_responses":[{"endpoint_id":"` + endpoint + `","provider_name":"` + final + `","is_byok":false,"status":` + status + `}]}}`
}

func TestGenerationIdentityProviderNameRule(t *testing.T) {
	pin := Pin{Slug: "fictional-provider/region-1", ProviderName: "Fictional Cloud"}
	for _, tc := range []struct {
		name, body string
		valid      bool
	}{
		{"matching-provider", providerRecord("Fictional Cloud", fictionalEndpoint, "200", "Fictional Cloud"), true},
		{"other-provider", providerRecord("Other Cloud", fictionalEndpoint, "200", "Other Cloud"), false},
		{"fallback-provider", providerRecord("Fictional Cloud", fictionalEndpoint, "200", "Other Cloud"), false},
		{"failed-final", providerRecord("Fictional Cloud", fictionalEndpoint, "500", "Fictional Cloud"), false},
		{"bad-endpoint-id", providerRecord("Fictional Cloud", "not-a-uuid", "200", "Fictional Cloud"), false},
		{"no-responses", `{"data":{"id":"generation-1","model":"openai/gpt-oss-20b","provider_name":"Fictional Cloud","is_byok":false}}`, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			collector := GenerationIdentityCollector("fictional-test-key", nil, roundTrip(func(r *http.Request) (*http.Response, error) {
				return &http.Response{StatusCode: 200, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(tc.body))}, nil
			}), pin)
			v, e := collector(context.Background(), "generation-1")
			if tc.valid {
				if e != nil || v.ProviderSlug != pin.Slug || v.EndpointID != fictionalEndpoint || len(v.EvidenceHash) != 64 {
					t.Fatalf("%+v %v", v, e)
				}
			} else if e == nil {
				t.Fatal("unproven provider accepted")
			}
		})
	}
	// An empty pin never accepts the provider-name rule.
	collector := GenerationIdentityCollector("fictional-test-key", nil, roundTrip(func(r *http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 200, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(providerRecord("Fictional Cloud", fictionalEndpoint, "200", "Fictional Cloud")))}, nil
	}), Pin{})
	if _, e := collector(context.Background(), "generation-1"); e == nil {
		t.Fatal("empty pin accepted")
	}
}

func TestGenerationIdentityRetriesLaggingRecord(t *testing.T) {
	retries, delay := identityRetries, identityDelay
	identityRetries, identityDelay = 3, 0
	defer func() { identityRetries, identityDelay = retries, delay }()
	n := 0
	collector := GenerationIdentityCollector("fictional-test-key", nil, roundTrip(func(r *http.Request) (*http.Response, error) {
		n++
		if n < 3 {
			return &http.Response{StatusCode: 404, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(`{"error":{}}`))}, nil
		}
		return &http.Response{StatusCode: 200, Header: http.Header{}, Body: io.NopCloser(strings.NewReader(providerRecord("Fictional Cloud", fictionalEndpoint, "200", "Fictional Cloud")))}, nil
	}), Pin{Slug: "fictional-provider/region-1", ProviderName: "Fictional Cloud"})
	if v, e := collector(context.Background(), "generation-1"); e != nil || n != 3 || v.EndpointID != fictionalEndpoint {
		t.Fatalf("%+v %v n=%d", v, e, n)
	}
	n = -100
	if _, e := collector(context.Background(), "generation-1"); e == nil {
		t.Fatal("persistent 404 accepted")
	}
}
