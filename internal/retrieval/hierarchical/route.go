package hierarchical

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"regexp"
	"sort"
	"strings"

	"mcpbench/internal/retrieval"
)

// Frozen routing values from contracts/retrieval/v1/protocol.json → hierarchy.
const (
	RoutingTool         = "select_domains"
	RoutingSystemPrompt = "Choose at most 2 tool domains needed for the user request. Call select_domains exactly once with domain IDs from the list. Do not answer the request."
	MaxDomains          = 2
	// RoutingArgument is the single property of the select_domains arguments.
	RoutingArgument = "domain_ids"
	// routingToolDescription is the fixed select_domains tool description.
	routingToolDescription = "Select 1 to 2 tool domain IDs from the list."
)

// Frozen routing values of contracts/retrieval/v2/protocol.json → hierarchy (T049).
const (
	RoutingSystemPromptV2    = "Choose at most 3 tool domains needed for the user request. Call select_domains exactly once with domain IDs from the list. Do not answer the request."
	MaxDomainsV2             = 3
	routingToolDescriptionV2 = "Select 1 to 3 tool domain IDs from the list."
)

// Protocol is the hierarchy section of one frozen retrieval protocol.
type Protocol struct {
	ID              string
	Domains         []Domain
	MaxDomains      int
	SystemPrompt    string
	ToolDescription string
}

// ProtocolV1 is mcpbench-retrieval-v1: five core domains, at most 2 routed.
func ProtocolV1() Protocol {
	return Protocol{retrieval.ProtocolID, CoreDomains(), MaxDomains, RoutingSystemPrompt, routingToolDescription}
}

// ProtocolV2 is mcpbench-retrieval-v2: core plus breadth domains, at most 3 routed.
func ProtocolV2() Protocol {
	return Protocol{retrieval.ProtocolV2ID, V2Domains(), MaxDomainsV2, RoutingSystemPromptV2, routingToolDescriptionV2}
}

// ProtocolByID returns the frozen hierarchy protocol named id ("" is v1).
func ProtocolByID(id string) (Protocol, bool) {
	switch id {
	case "", retrieval.ProtocolID:
		return ProtocolV1(), true
	case retrieval.ProtocolV2ID:
		return ProtocolV2(), true
	}
	return Protocol{}, false
}

// BreadthDomains returns hierarchy.breadth_domains of protocol v2, ascending by
// ID (the descriptions of internal/catalog/scaled names_v2.go; tests pin both).
func BreadthDomains() []Domain {
	return []Domain{
		{"analytics", "Look up fictional dashboards, metrics and usage reports."},
		{"assets", "Look up fictional company equipment and device assets."},
		{"calendar", "Look up fictional calendar events and meeting schedules."},
		{"contacts", "Look up fictional people in the shared address book."},
		{"documents", "Look up fictional documents, folders and file versions."},
		{"expenses", "Look up fictional employee expense reports and receipts."},
		{"hr_directory", "Look up fictional employees, teams and org charts."},
		{"inventory", "Look up fictional warehouse stock levels and SKUs."},
		{"issues", "Look up fictional bug reports, issues and sprint boards."},
		{"knowledge_base", "Look up fictional help articles and internal how-to guides."},
		{"marketing", "Look up fictional marketing campaigns and audiences."},
		{"messaging", "Look up fictional chat channels and messages."},
		{"shipping", "Look up fictional shipments, parcels and carrier tracking."},
		{"support_tickets", "Look up fictional help desk support tickets."},
		{"surveys", "Look up fictional surveys, questions and responses."},
	}
}

// V2Domains is every protocol-v2 routable domain (core plus breadth), ascending by ID.
func V2Domains() []Domain {
	ds := append(CoreDomains(), BreadthDomains()...)
	sort.Slice(ds, func(i, j int) bool { return ds[i].ID < ds[j].ID })
	return ds
}

// Domain is one routable domain with its fixed short description.
type Domain struct {
	ID          string `json:"domain_id"`
	Description string `json:"description"`
}

// CoreDomains returns hierarchy.core_domains of protocol v1, ascending by ID.
func CoreDomains() []Domain {
	return []Domain{
		{"customers", "Look up fictional customer records."},
		{"invoices", "Create or read fictional draft invoices."},
		{"items", "Look up fictional catalog items and canonical prices."},
		{"projects", "Look up fictional projects."},
		{"timesheets", "Look up fictional timesheets."},
	}
}

// ToolSpec is the routing tool offered to the model.
type ToolSpec struct {
	Name        string          `json:"name"`
	Description string          `json:"description"`
	InputSchema json.RawMessage `json:"input_schema"`
}

// RouteRequest is the complete, deterministic routing call. It contains only
// the query and authorized domains: no tool IDs, descriptions or schemas.
type RouteRequest struct {
	// System is RoutingSystemPrompt, a blank line, then one
	// "{domain_id}: {description}" line per offered domain, ascending by ID.
	System string `json:"system"`
	// User is the query (the AgentRequest prompt) unchanged.
	User string `json:"user"`
	// Tool is the only tool; the model must call it exactly once.
	Tool ToolSpec `json:"tool"`
	// Domains are the offered (authorized) domains, ascending by ID.
	Domains []Domain `json:"domains"`
	// MaxOutputTokens is the remaining shared output budget for this call.
	MaxOutputTokens int `json:"max_output_tokens"`
}

// ToolCall is one tool call in the model's raw routing output.
type ToolCall struct {
	Name      string
	Arguments json.RawMessage
}

// Usage is what one routing call consumed; it is charged to the task's shared
// turn, token, timeout and spend totals. CostNanoUSD is meaningful only when
// CostKnown is true.
type Usage struct {
	ModelCalls       int
	PromptTokens     int
	CompletionTokens int
	DurationUS       int64
	CostNanoUSD      int64
	CostKnown        bool
}

// RouteResponse is the model's raw routing output plus usage. The chosen
// domain IDs are the parsed arguments of the single select_domains call; see
// ParseRoute.
type RouteResponse struct {
	Text  string
	Calls []ToolCall
	Usage Usage
}

// Router performs exactly one routing model call with no retry. The agent backs
// it with the cohort model and settings. On error it still returns any usage
// already consumed so it can be charged.
type Router interface {
	Route(ctx context.Context, req RouteRequest) (RouteResponse, error)
}

// RouterFunc adapts a function to Router.
type RouterFunc func(ctx context.Context, req RouteRequest) (RouteResponse, error)

func (f RouterFunc) Route(ctx context.Context, req RouteRequest) (RouteResponse, error) {
	return f(ctx, req)
}

// ErrDomainSelectionInvalid is invalid routing output (detail
// domain_selection_invalid); FailureCode maps it to retrieval_unavailable.
var ErrDomainSelectionInvalid = errors.New("retrieval: domain_selection_invalid")

// ErrRouting is a routing call that failed; it maps to retrieval_unavailable.
var ErrRouting = errors.New("retrieval: routing call failed")

// Rejection reasons recorded in Routing.Detail.
const (
	ReasonTextAnswer         = "text_answer"
	ReasonNoCall             = "no_call"
	ReasonMultipleCalls      = "multiple_calls"
	ReasonWrongTool          = "wrong_tool"
	ReasonMalformedArguments = "malformed_arguments"
	ReasonEmpty              = "empty"
	ReasonTooMany            = "too_many"
	ReasonDuplicate          = "duplicate"
	ReasonUnknownDomain      = "unknown_domain"
	ReasonUnauthorizedDomain = "unauthorized_domain"
	ReasonUsage              = "invalid_usage"
)

// SelectionError carries the rejection reason; it Is ErrDomainSelectionInvalid.
type SelectionError struct {
	Reason string
	// Shape is a value-free description of malformed arguments (keys and JSON
	// types only), for operator triage; it never contains argument values.
	Shape string
}

func (e *SelectionError) Error() string {
	return ErrDomainSelectionInvalid.Error() + ": " + e.Reason
}
func (e *SelectionError) Is(target error) bool { return target == ErrDomainSelectionInvalid }

func reject(reason string) error { return &SelectionError{Reason: reason} }

var domainID = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)

func validDomains(ds []Domain) error {
	seen := map[string]bool{}
	for _, d := range ds {
		if !domainID.MatchString(d.ID) || seen[d.ID] || strings.TrimSpace(d.Description) == "" ||
			len(d.Description) > 256 || strings.ContainsAny(d.Description, "\r\n") {
			return fmt.Errorf("%w: invalid domain %q", retrieval.ErrInvalidRequest, d.ID)
		}
		seen[d.ID] = true
	}
	return nil
}

// BuildRouteRequest renders the deterministic routing call for query over the
// offered domains (sorted here by ID). The select_domains schema restricts
// domain_ids to the offered IDs, 1–2 unique items.
func BuildRouteRequest(query string, offered []Domain, maxOutputTokens int) RouteRequest {
	return BuildRouteRequestFor(ProtocolV1(), query, offered, maxOutputTokens)
}

// BuildRouteRequestFor is BuildRouteRequest under protocol p (its system
// prompt, tool description and max_domains).
func BuildRouteRequestFor(p Protocol, query string, offered []Domain, maxOutputTokens int) RouteRequest {
	ds := append([]Domain(nil), offered...)
	sort.Slice(ds, func(i, j int) bool { return ds[i].ID < ds[j].ID })
	lines := make([]string, len(ds))
	ids := make([]string, len(ds))
	for i, d := range ds {
		lines[i] = d.ID + ": " + d.Description
		ids[i] = d.ID
	}
	schema, _ := json.Marshal(map[string]any{
		"type": "object",
		"properties": map[string]any{RoutingArgument: map[string]any{
			"type": "array", "items": map[string]any{"type": "string", "enum": ids},
			"minItems": 1, "maxItems": p.MaxDomains, "uniqueItems": true,
		}},
		"required":             []string{RoutingArgument},
		"additionalProperties": false,
	})
	return RouteRequest{
		System:          p.SystemPrompt + "\n\n" + strings.Join(lines, "\n"),
		User:            query,
		Tool:            ToolSpec{Name: RoutingTool, Description: p.ToolDescription, InputSchema: schema},
		Domains:         ds,
		MaxOutputTokens: maxOutputTokens,
	}
}

// SHA256 hashes the canonical JSON of the routing request.
func (r RouteRequest) SHA256() string {
	b, _ := json.Marshal(r)
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:])
}

// ParseRoute strictly validates raw routing output: exactly one select_domains
// call, no text answer, arguments exactly {"domain_ids":[...]} with 1–2 unique
// IDs, each offered. known lists every catalog domain so that unknown and
// unauthorized IDs are distinguished. IDs are returned in the model's order.
// Any rejection is a *SelectionError; there is no retry or fallback.
func ParseRoute(resp RouteResponse, offered []Domain, known []string) ([]string, error) {
	return ParseRouteFor(ProtocolV1(), resp, offered, known)
}

// ParseRouteFor is ParseRoute with protocol p's max_domains.
func ParseRouteFor(p Protocol, resp RouteResponse, offered []Domain, known []string) ([]string, error) {
	if strings.TrimSpace(resp.Text) != "" {
		return nil, reject(ReasonTextAnswer)
	}
	switch {
	case len(resp.Calls) == 0:
		return nil, reject(ReasonNoCall)
	case len(resp.Calls) > 1:
		return nil, reject(ReasonMultipleCalls)
	}
	call := resp.Calls[0]
	if call.Name != RoutingTool {
		return nil, reject(ReasonWrongTool)
	}
	ids, ok := decodeArguments(call.Arguments)
	if !ok {
		return nil, &SelectionError{Reason: ReasonMalformedArguments, Shape: ArgumentShape(call.Arguments)}
	}
	switch {
	case len(ids) == 0:
		return nil, reject(ReasonEmpty)
	case len(ids) > p.MaxDomains:
		return nil, reject(ReasonTooMany)
	}
	offer, all := map[string]bool{}, map[string]bool{}
	for _, d := range offered {
		offer[d.ID] = true
		all[d.ID] = true
	}
	for _, k := range known {
		all[k] = true
	}
	seen := map[string]bool{}
	for _, id := range ids {
		switch {
		case seen[id]:
			return nil, reject(ReasonDuplicate)
		case !all[id]:
			return nil, reject(ReasonUnknownDomain)
		case !offer[id]:
			return nil, reject(ReasonUnauthorizedDomain)
		}
		seen[id] = true
	}
	return append([]string(nil), ids...), nil
}

// decodeArguments accepts exactly one JSON object with the single exact key
// "domain_ids" whose value is an array of strings, and nothing else.
func decodeArguments(raw json.RawMessage) ([]string, bool) {
	dec := json.NewDecoder(bytes.NewReader(raw))
	var obj map[string]json.RawMessage
	if tok, err := dec.Token(); err != nil || tok != json.Delim('{') {
		return nil, false
	}
	obj = map[string]json.RawMessage{}
	for dec.More() {
		tok, err := dec.Token()
		key, isKey := tok.(string)
		var v json.RawMessage
		if err != nil || !isKey || dec.Decode(&v) != nil {
			return nil, false
		}
		if _, dup := obj[key]; dup {
			return nil, false
		}
		obj[key] = v
	}
	if tok, err := dec.Token(); err != nil || tok != json.Delim('}') {
		return nil, false
	}
	if _, err := dec.Token(); err != io.EOF {
		return nil, false
	}
	v, found := obj[RoutingArgument]
	if !found || len(obj) != 1 {
		return nil, false
	}
	// Protocol v1.1 amendment (2026-11-23, development pilot evidence): the live
	// model sends a single domain as a bare string; it is read as a one-element
	// list. Every other non-array form stays malformed; the ID is still checked
	// against offered/authorized domains by the caller.
	if trimmed := bytes.TrimSpace(v); bytes.HasPrefix(trimmed, []byte(`"`)) {
		var one string
		if json.Unmarshal(trimmed, &one) != nil || one == "" || strings.TrimSpace(one) != one {
			return nil, false
		}
		return []string{one}, true
	}
	if !bytes.HasPrefix(bytes.TrimSpace(v), []byte("[")) {
		return nil, false
	}
	var ids []string
	if json.Unmarshal(v, &ids) != nil {
		return nil, false
	}
	return ids, true
}

// ArgumentShape describes raw JSON arguments by structure only, e.g.
// object{domain_ids:string} or string; values are never included.
func ArgumentShape(raw json.RawMessage) string {
	var v any
	if json.Unmarshal(raw, &v) != nil {
		return "invalid_json"
	}
	var shape func(any, int) string
	shape = func(v any, depth int) string {
		switch x := v.(type) {
		case map[string]any:
			if depth > 1 {
				return "object"
			}
			keys := make([]string, 0, len(x))
			for k := range x {
				keys = append(keys, k)
			}
			sort.Strings(keys)
			parts := []string{}
			for _, k := range keys {
				name := k
				if len(name) > 32 {
					name = name[:32]
				}
				parts = append(parts, name+":"+shape(x[k], depth+1))
			}
			return "object{" + strings.Join(parts, ",") + "}"
		case []any:
			if len(x) == 0 {
				return "array[]"
			}
			return "array[" + shape(x[0], depth+1) + "]"
		case string:
			// Value-free class of the string: a JSON-encoded array, a single
			// identifier-like token, a delimited list, or other text.
			t := strings.TrimSpace(x)
			var inner []any
			switch {
			case json.Unmarshal([]byte(t), &inner) == nil:
				return "string(json_array)"
			case t != "" && !strings.ContainsAny(t, " ,;|\n"):
				return "string(single_token)"
			case strings.ContainsAny(t, ",;|"):
				return "string(delimited_list)"
			}
			return "string(text)"
		case float64:
			return "number"
		case bool:
			return "bool"
		case nil:
			return "null"
		}
		return "unknown"
	}
	return shape(v, 0)
}
