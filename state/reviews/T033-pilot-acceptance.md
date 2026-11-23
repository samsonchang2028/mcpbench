# T033 catalog scaling + live pilot — acceptance (2026-11-23)

Manifest `docs/benchmark/pilot/t033-pilot-v2.json` (hash `3be99bca…`, seed 20261123), 72 planned
development attempts (4 strategies x 10/100/1000 tools x 3 development tasks x 2 reps, k=5,
reported=false); all 72 executed; summary `artifacts/exports/t033-pilot-v2/pilot.{csv,json}`.
Pilot v1 (one attempt) retained as a wiring-failure record. Operator waived separate R/V.
Pilot results are feasibility measurements, never reported as a comparison (protocol).

Measured: per-attempt spend p90 <= $0.0002 in every cell (total $0.004473); wall-clock ~2-2.5 min
per serial attempt including 60 s admission; full-context overflows the 8 192-token window at
100 and 1000 tools (refused pre-HTTP, $0); hierarchical routing fails (`retrieval_unavailable`)
in every cell; hybrid at 100/1000 frequently calls tools outside its exposure (`unknown_tool`);
no monitor pressure aborts after BUG-054 provenance; host RAM stayed within admission.

Infrastructure defects found and fixed during the pilot (attempts retained, never re-run):
BUG-065/066 (scaled wiring), BUG-067 (empty-stream placeholder), BUG-068 (lost-response
reconciliation), BUG-069 (missing MCP trace quarantined ~20 attempts), BUG-070 (1000-tool
finalize > 5 s), BUG-071 (identity_pending on invalid rows). 34 of 72 rows are quarantined,
almost all by these; their agent outcomes are intact.

Every exposed tool is executable (ten real) or a typed safe mock (served scaled catalogs).
