# T021 independent stream and metrics review

Candidate: `137313026b74a5fe6143799cbf785e86ce36030d` in `.worktrees/T021-metrics`.
Reviewed cumulative changes from merge-base `d3e19c75a42f059fd0cab7fc25fb0c3f587f6010`, including metrics helper `0084f4a` and UUID repair `1373130`.

Verdict: **CHANGES REQUIRED**. One open P1 blocks acceptance. FULL review; source inspection only, using the token-efficient-coding workflow. No tests, network, Docker, SQL, model operations, or private configuration/evidence reads were performed by this reviewer.

## P1 — Evaluator splits a valid external interruption away from its operation

Location: `eval/runner/lifecycle.py:337–339`, with failure at `eval/runner/metrics.py:18`, `eval/runner/lifecycle.py:481` and recovery at `eval/runner/lifecycle.py:188`.

Trigger: provide an otherwise valid combined trace containing a v2 agent `model.started` and a v2 launcher `operation.interrupted` whose `operation_stream_id`, operation kind and call ID identify that start. Both producer sequences start at one and retain independent clocks. This is explicitly supported by `observability/README.md`'s combined-trace interruption rule and by the new helper's combined-input interruption regression. The producer's open operation is correctly closed by the launcher marker when `traces()` validates the combined evidence.

The evaluator then constructs `metric_streams` by source. This puts the start in the `agent` list and the interruption in the `launcher` list. `_streams()` validates each named list independently: the agent list now has an unclosed operation and the launcher list has an interruption without an open target. Finalization consequently raises while deriving metrics. Its exception handler calls `evaluation()` against the same metric inputs and raises again, so the intended quarantine evaluation and terminal ControlResult are not published. A valid interrupted attempt loses its summary rather than retaining known token subtotals and explicit missing remainder. This is a production integration defect even though the direct helper accepts the same combined trace.

Smallest useful repair: preserve operation/marker correlation groups when constructing metric inputs, keeping each UUID in exactly one named input and maintaining the separately replaceable continuous MCP snapshot. Do not renumber events, move clock origins, or copy the same launcher UUID into multiple groups. Ensure the quarantine-summary path can still publish explicit unavailable metrics if metrics derivation itself fails. Such a fallback must record incomplete evidence, a failure reason and invalid comparison; it must never convert invalid metrics into a passing comparison or fabricate task success. Add a lifecycle-level interrupted-trace regression; helper-only coverage does not exercise the source partition. Also exercise malformed/duplicate metric inputs through exception recovery and assert terminal evidence is retained with no valid comparison or invented success.

## Static acceptance observations

- Frozen v1 schema/examples and historical artifacts are untouched by the cumulative candidate. New Event v2 requires a lowercase UUIDv4 stream ID, is independently registered in the manifest and Python registry, and uses the same schema bytes in both Go embedded copies. All three v2 SHA-256 values inspected were `4c68c938302d91167aad681744faec212ed66db4d89bb7706141fa41cf1bc4f4`.
- Both durable writers create one UUID per writer; the evaluator creates one UUID per invocation, resets local sequence/time, and retains historical rows. Stream validation scopes sequence, clock, operation ID and event labels to the UUID; run/attempt/source consistency and explicit interruption target identity are checked. Restarted producers may reuse local labels.
- Metrics validation precedes attribution and rejects UUID reuse across named inputs, duplicate/conflicting events, and exact historical-stream copies. The documented v1 full-content fingerprint limitation is appropriate: altered or partial historical copies cannot be reliably identified without durable identity.
- Duration unions remain within producer UUID, phase and measurement layer. Retry/model counts and known token subtotals are derived from actual events; unknown counters, CPU, cost and energy remain explicit. Integer financial canonicalization and payload hashing are unchanged; the separate artifact wire encoder supports finite fractional metrics and rejects non-finite JSON.
- Selection precision/recall use private task annotations and actual exposed IDs. The full-context event adds no retrieval engine or evaluator gold to model requests. Campaign aggregation retains failed attempts and explicitly reports admission/not-started and invalid-comparison denominators; zero-success/missing-measurement ratios remain null.
- Read-grader denial correlation now uses producer UUID plus local call ID. The verifier remains model-free; no provider/backend, billing, ACL, dependency or budget expansion was found in the cumulative change.

## Evidence and acceptance limits

The root reported Go `./...` PASS and 178 core Python tests PASS in 21.757 seconds on this frozen candidate. Those are coordinator-reported results, not checks run by this reviewer, and do not cover the lifecycle partition defect above. Independent telemetry/additional synthetic verification was still pending when this report was written.

Re-review the repaired lifecycle grouping and error-summary behavior at its new exact revision, with an integration regression proving a valid externally interrupted attempt produces a terminal evaluation/ControlResult with known usage retained and missing usage explicit. Re-run affected independent verification before integration. No approval or runtime admission follows from the static observations above.

Root main contains the approved 2026-11-15 OpenRouter amendments; they supersede older local-model assumptions and must survive integration. This candidate does not establish hosted usage/cost validity, new provider compatibility, live-model success, resource admission, or T021 completion. Preserve those acceptance limits and current DAG gates.
