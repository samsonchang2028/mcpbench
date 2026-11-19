# T043 contract errata independent review

Candidate: `8fc6adbbf1debaadaf42d075c26e3270ead4ac9f`, base `5a7a77f`.
Reviewer: independent subagent `/root/t043_contract_review`, 2026-11-19.
Verdict: **APPROVE**, no findings. This report transcribes its returned verdict.

BUG046 permits truthful positive directory link counts while preserving regular
file count exactly1, private ownership/mode and symlink constraints. BUG048 bounds
model retry count by the global model-plus-tool count and retains the single
retry cap and existing payload/charged-transient restrictions. Hosted schema hash
matches the manifest; historical contracts/v1 and contracts/v2 are unchanged.
No tests executed by reviewer. Runtime collector must still reconcile actual tool
retry evidence; this scoped approval does not complete T043 or authorize runtime.
