# T043 independent host acceptance

Candidate: pending stable launcher/ledger exported interfaces and frozen hashes.
Execution UNRUN pending coordinator resource admission. Fixtures are synthetic,
stdlib-only and temporary; no keys, provider, database, Docker or model operations.

| Case | Expected | Mutant killed |
| --- | --- | --- |
| Initial durable reserve | full eight-call amount persisted before agent starts | reserve-after-launch |
| Lifetime reopen | settled costs and immutable identity survive reopen | in-memory/reset ledger |
| Atomic concurrent admission | cap and unresolved-prior-grant rules hold across processes | read-then-write race |
| Raw capacity | exact decimals reject >10USD, contradictory remaining, subnano excess | round-before-limit/float |
| Crash/missing output | full remainder held; actual exit/partial evidence retained; AgentResult absent | fabricated failure result/free crash |
| Missing/corrupt/rollback state | fail closed, including stale durable tip and replay | auto-init/reset/rollback acceptance |
| Unknown charge | blocks all later runs with entire remainder outstanding | release last-call amount only |
| Canonical invocation | exact bytes/no newline, size/hash/config/admission/grant binding | pretty JSON or swapped receipt |
| Strict operator config | reject unknown fields and caller-controlled source refs | permissive config/paths |
| Key isolation | four fixed mounts; verifier/evaluator never receive key | secret permission/mount expansion |
| Freshness/quota/process/fence | recheck before launch; existing safety lifecycle retained | stale admission/unsettled reset |
| Hosted result metrics | every request counted once, retries/known failure cost included | core/host double count/subsets added |
| Independent verdict | hosted eligibility conjunct only; DB success unchanged | infer task success from completion |
| Legacy invariants | no fabricated local digest or silent 4096/512 metadata | hosted-as-local manifest |

A test report will retain PASS/FAIL/BLOCKED/UNRUN per criterion, exact commands and
candidate identity. Real provider proof and effective container mounts remain T044.
