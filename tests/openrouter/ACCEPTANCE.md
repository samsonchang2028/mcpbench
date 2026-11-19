# T043 independent Go acceptance

Candidate: pending exported provider seam and frozen source identity. Test execution
is UNRUN until the coordinator supplies fresh cached-test resource admission.
Only fake HTTP transport or explicitly owned 127.0.0.1 mocks; fictional temporary
credentials; no provider, Docker, SQL, downloads, or inference.

| Case | Expected | Mutant killed |
| --- | --- | --- |
| Canonical Unicode/HTML/integer wire | Go bytes/hash equal Python canonical_bytes | HTML escaping, ASCII escaping, float rounding |
| Closed private invocation dispatch | malformed/unknown kind rejected before key access, never native fallback | permissive decoder/backend fallback |
| Full invoice workflow | model tools traverse shared validation and MCP result projection | hosted-only billing bypass |
| Key boundaries | API key only HTTP auth; MCP secret only MCP auth; no verifier key read | auth-envelope/prompt/key crossover |
| Fixed HTTP request | fixed endpoint, exact provider/privacy/settings/tools/bounds | redirect/proxy/fallback/setting omission |
| Malformed/duplicate/missing usage | typed terminal failure, known cost retained, missing facts explicit | success default or free malformed reply |
| Actual identity unavailable/drift | comparison false and terminal; observed drift retained | display-name trust, copied requested route |
| Permanent/unknown failures | no retry; unknown holds entire remaining grant | generic retry/free timeout |
| Known charged transient | one same-payload retry, new ID, request and cost count twice | invisible retry/reused ID/charge loss |
| Request/tool/retry/context caps | shared global limits include retries; oversized input stops before HTTP | separate retry budget/off-by-one |
| Reasoning continuity | next payload retains private reasoning/details, artifacts exclude them | reasoning discard or trace leak |
| Durability ordering | reserve and dispatch fsync before HTTP, journal error prevents send | journal-after-send |
| Valid failed result | legacy AgentResult plus hosted failure evidence published before nonzero exit | success-only artifact write |
| Redaction | malicious response cannot leak key/MCP capabilities in errors, facts or hashes | redact-after-hash/raw-body dump |

Acceptance requires actual results against a fixed candidate. Existing server money,
idempotency and ACL regression checks remain distinct from fake-provider success;
none of these establish real provider compatibility or deployment isolation.
