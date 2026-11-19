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
			}))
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
