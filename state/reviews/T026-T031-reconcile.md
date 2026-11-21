# T026–T031 reconciliation (2026-11-21)

Root reconciliation of the retrieval lane. All six implementations were already
integrated on main; the task table still read WAITING because T028's memory
clause was unrun. Independent R/V for this offline round was waived by the user
(2026-11-20 offline-build split); the user later delegated gate judgement.

| Task | Integrated | Acceptance evidence |
|---|---|---|
| T026 | e8e1ab4 | Protocol `docs/benchmark/RETRIEVAL_PROTOCOL.md` frozen before any live strategy data; production embedder pinned at f9a1fb0. |
| T027 | 3fba8aa, seam 9d67358 | `internal/retrieval` selector API and full-context adapter; common contract tests PASS. |
| T028 | d5a24e7 | Snapshot/index builder; missing/stale index errors; limits. Memory measured below. |
| T029 | 313b57e | Semantic top-k; frozen ranking/tie/ACL tests PASS. |
| T030 | 9b4e991 | Hybrid (authorization prefilter, BM25 + cosine RRF); tests PASS. |
| T031 | e4ffca2 | Hierarchical single-call domain routing; tests PASS. |

## T028 memory measurement

Evidence: `artifacts/admission/t028-index-memory-20261121/` (admission.json,
measure.sh, measure.log, go-test-retrieval.log, out/*.time).

- Fresh 60 s admission passed: minimum available RAM 23.38 GiB, swap streak 1
  (not sustained), disk and container baseline OK.
- Every committed scaled index (10/100/1000, dev and production embedders)
  rebuilt byte-identical by `catalog-build build`.
- Peak RSS: build 8.2–50.9 MB; verify/load 8.5–76.3 MB. Largest: production
  1000-tool index load 76,272 KB in 0.71 s.
- `--max-tools 999` on the 1000-tool catalog fails with `index input limit
  exceeded`.
- `go test -count=1 ./internal/retrieval/... ./cmd/catalog-build/...` PASS.

## UNRUN

- Live strategy runs, scaled-catalog MCP serving and held-out query vectors
  (T032/T033/T039 onward).
- The committed manifests still say memory UNRUN; they are hash-pinned, so the
  measurement is recorded here instead of rewriting them.
