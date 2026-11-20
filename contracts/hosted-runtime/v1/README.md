# Hosted runtime metadata v1

Use `contracts.hosted_runtime_validate.validate` for these closed, pure entrypoints.
Historical Task/Model/RunManifest v1 and fixture bytes are unchanged.

`HostedRuntimeTask` references the exact frozen oracle task with `source_task_hash`
and records the authoritative execution budgets (8192 context, 1024 completion).
The source task's historical local budgets are not hosted execution settings.
Expected state, registration and replay still use the unchanged independent oracle.

`HostedEvaluatorConfig` binds the actual invocation, mapping and runtime task.
Its canonical hash is the **private evaluator config hash** used in existing
ControlRequest/VerificationRequest/EvaluationResult `config_hash` fields. It is
not the HostedConfig hash used by HostedRequest/HostedCall/HostedResult. Both
hash domains are explicit in `HostedRuntimeManifest`, alongside source task,
runtime task, fixture and exact canonical invocation hashes. No local Model,
weight digest, local runtime settings or provider key appears in this metadata.

These metadata objects describe configuration and integrity, not live provider
compatibility, mount isolation or proof authenticity. T044 remains required.

`HostedEvidenceReceipt` is the closed private operator receipt pinned per
endpoint/privacy/compatibility/key kind. It requires a non-empty
`collection_run_id` (the evidence-collection run) and `attestation_sha256` (the
digest of that run's reviewed attestation). These fields are required for
admission but are not themselves proof: the launcher's attestation verifier
defaults to rejecting until T044 provides authenticated collection.
