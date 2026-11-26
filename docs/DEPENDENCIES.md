# T008 dependency selections

Selected 2026-11-08 for the Node 1 Linux/amd64 scaffold. These pins authorize no
runtime deployment. Admission evidence for this implementation is
`artifacts/admission/t008/admission.json` in the orchestrator checkout; artifacts
are ignored by Git. Refresh the [admission gate](IMPLEMENTATION_PLAN.md) before
future downloads/compilation. No global installs, service/configuration changes,
image-layer downloads, containers, or inference are part of T008.

## Native tools and package locks

| Component | Exact selection | Evidence |
| --- | --- | --- |
| Go | 1.26.8, linux/amd64 | `go version`; `go.mod`; Makefile exact-version check, `GOTOOLCHAIN=local` |
| Python | CPython 3.14.4 | Native `/usr/bin/python3.14`; `.python-version` and exact `requires-python` |
| uv | 0.13.4 | `uv --version`; `tool.uv.required-version`; no Python downloads |
| GNU Make | 4.4.1 observed | `make --version`; recipes use ordinary GNU Make features |
| MCP SDK | `github.com/modelcontextprotocol/go-sdk v1.8.0` | [Official release](https://github.com/modelcontextprotocol/go-sdk/releases/tag/v1.8.0), module source/checksums |
| Go PostgreSQL driver | `github.com/jackc/pgx/v5 v5.11.0` | [Official release](https://github.com/jackc/pgx/releases/tag/v5.11.0), GitHub latest-release metadata |
| Python PostgreSQL driver | `psycopg[binary]==3.3.8` | [PyPI release](https://pypi.org/project/psycopg/3.3.8/), [binary distribution](https://pypi.org/project/psycopg-binary/3.3.8/) |

The official SDK's pinned `go.mod` requires Go >=1.25.0; the installed selected
toolchain satisfies it. `go.sum` records direct and transitive module checksums.
The `dependencies` build-tag files retain library selections through `go mod tidy`
and compile-check them without introducing executable server/store behavior.
Later implementation replaces these reservation imports with actual imports.

`pyproject.toml` preserves every exact version from `contracts/requirements.txt`:
attrs 25.4.0, jsonschema 4.19.2, jsonschema-specifications 2023.12.1,
referencing 0.36.2, and rpds-py 0.27.1. `uv.lock` locks all packages, distributions,
and SHA-256 hashes for CPython 3.14.4 Linux/x86_64. It adds only psycopg 3.3.8 and
its matching binary 3.3.8 distribution. This lock intentionally makes no portability
claim for other Python versions, architectures, or operating systems. `uv sync
--locked --no-build --no-python-downloads` installs wheels into local `.venv`;
missing wheels fail instead of compiling a dependency. The binary driver bundles
libpq (observed `psycopg.pq.version() == 180006`, binary implementation); database
connectivity and PostgreSQL compatibility remain UNRUN until T018.

## MCP wire version

Select **2026-07-28** for the later SDK client/server implementation, the default
of pinned SDK v1.8.0. This is read directly from
[`mcp/shared.go` at v1.8.0](https://github.com/modelcontextprotocol/go-sdk/blob/v1.8.0/mcp/shared.go#L44)
and its [compatibility table](https://github.com/modelcontextprotocol/go-sdk/blob/v1.8.0/README.md#version-compatibility).
The source also supports 2025-11-25, 2025-06-18, 2025-03-26, and 2024-11-05.
Streamable HTTP initialization, capabilities, tools/list and tools/call remain
T013 work; negotiation has not been exercised. No OAuth, roots, sampling or
logging feature is needed for the initial slice. SDK protocol support does not
prove runtime authentication, Host/Origin checks, or schema enforcement.

MCPBench's independent application `schema_version: 1` and all bytes under
`contracts/` remain unchanged. Frozen [component protocol](../contracts/PROTOCOL.md)
continues to govern launch arguments, privileges, billing and settlement.

## Official image metadata

[config/images.lock.json](../config/images.lock.json) records official
`docker.io/library` tag references, multi-platform index digests, selected
Linux/amd64 manifest digests, config digests, and published version metadata.
Use the complete tag@**manifest digest** reference for this architecture;
index digests are provenance, not the selected platform's deployment reference.

Resolution used Docker Hub's token endpoint and authenticated GET requests to
`https://registry-1.docker.io/v2/library/<name>/manifests/<tag-or-digest>` with OCI
and Docker v2 index/manifest Accept types. Exactly one linux/amd64 child was
selected from each index, then its manifest and configuration JSON were fetched
and platform checked. No filesystem layers were requested or downloaded.

| Role | Official tag | Published version metadata |
| --- | --- | --- |
| Go builder | `golang:1.26.8-bookworm` | `GOLANG_VERSION=1.26.8` |
| Python evaluator | `python:3.14.4-slim-bookworm` | `PYTHON_VERSION=3.14.4` |
| PostgreSQL | `postgres:17-bookworm` | `PG_VERSION=17.11-1.pgdg12+2` |
| Go runtime base | `debian:bookworm-slim` | Debian bookworm slim; content identity is its manifest digest |

Moving tags are pinned by digest in the lock, never treated as immutable by name.
Official image sources: [Go](https://github.com/docker-library/golang),
[Python](https://github.com/docker-library/python),
[PostgreSQL](https://github.com/docker-library/postgres), and
[Debian](https://github.com/debuerreotype/docker-debian-artifacts).
Image build, pull, runtime libraries/non-root setup, Compose, and live PostgreSQL
checks remain gated by T015/T018. Metadata proves published identity only.

## Checks

`make setup` requires exact preinstalled native versions, resolves no new lock
versions, downloads verified Go modules and installs locked wheels locally.
`make check` runs offline Python lock validation, Go module checksum verification,
serial Go dependency/package compilation and vet, the existing 46 contract/fixture
unit tests, and the read-only fixture CLI. `GOMAXPROCS=2`, `-p 1`, and serial Make
recipes bound compile parallelism. Go packages currently have no behavior tests;
compilation is not evidence of MCP, billing, DB, evaluator, or live-model success.

Go command and Python evaluator stubs fail closed for all fixed protocol arguments
(and all other arguments), leaving stdout empty and returning code 2. The next DAG
tasks supply actual behavior behind the reserved package boundaries.

## Observed implementation checks — 2026-11-08

- `make setup check`: PASS using the exact native tools above and local `.venv`.
  Locked wheel installation installed seven distributions; `uv lock --check
  --offline`, `go mod verify`, tagged Go compile checks, vet, and both binary builds
  passed. Existing `unittest` suite: **46 tests passed** in 2.523 seconds.
- Fixture CLI: PASS, four development tasks, seed fingerprint
  `8303fb14daf4ae93b75a9df9b2faa56ff9f28ab2d0c489689e9159ad848f9c78`.
- `GOMAXPROCS=2 GOTOOLCHAIN=local go mod tidy -diff`: PASS, no lock/module diff.
  Validator requirement-to-lock parity was checked for all five frozen versions.
- Nine subprocess invocations checked agent run/verify/no arguments, server
  normal/invalid arguments, and evaluator prepare/settle-grade/finalize/invalid
  arguments: all returned 2, with empty stdout and stderr under 200 bytes.
- Pre-download/pre-compile and final resource checks retained about 23.6 GiB
  available RAM and over 228 GiB project filesystem space. All 19 existing
  container states/health remained at the admitted baseline, including the
  pre-existing unhealthy Immich ML container.

Image pulls/builds, container startup, database/MCP integration, migrations,
real evaluator execution, live billing and model inference are **UNRUN** by T008.
Independent review/testing and orchestrator integration are separate gates.

## Production embedder (EMB, 2026-11-20)

User-approved decision (no Ollama): a small local model run in-process, offline,
by one pinned build step. Admission evidence: `artifacts/admission/embedder-20261120-02.json`
in the orchestrator checkout (ignored by Git).

| Component | Exact selection |
| --- | --- |
| Model | `sentence-transformers/all-MiniLM-L6-v2`, revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, 384 dimensions, mean pooling, L2 |
| Python packages (uv group `embed`) | numpy 2.5.5, onnxruntime 1.32.0, tokenizers 0.23.3 on CPython 3.14.4 (`uv.lock`) |
| Pinned config | `internal/retrieval/embed/production.json`; `config_sha256` `bfefeccb7abaadf81c859321491b344c269e3739f62abfe400481a2fc5afaba5` |
| Model cache | `~/.cache/mcpbench/models/all-MiniLM-L6-v2/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/` (outside the repo) |

Model file SHA-256 (checked by the build step before loading; mismatch refuses):

| File | Bytes | SHA-256 |
| --- | --- | --- |
| `onnx/model.onnx` | 90405214 | `6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452` |
| `tokenizer.json` | 466247 | `be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037` |
| `config.json` | 612 | `953f9c0d463486b10a6871cc2fd59f223b2c70184f49815e7efbcab5d8908b41` |
| `tokenizer_config.json` | 350 | `acb92769e8195aabd29b7b2137a9e6d6e25c476a4f15aa4355c233426c61576b` |
| `modules.json` | 349 | `84e40c8e006c9b1d6c122e02cba9b02458120b5fb0c87b746c41e0207cf642cf` |
| `sentence_bert_config.json` | 53 | `fc1993fde0a95c24ec6c022539d41cf6e2f7c9721e5415d6fb6897472a9cd4b7` |
| `1_Pooling/config.json` | 190 | `4be450dde3b0273bb9787637cfbd28fe04a7ba6ab9d36ac48e92b11e350ffc23` |

Embedding rules (all part of the hashed config): `tokenizer.json` as shipped
(lowercasing BERT normalizer, `[CLS]`/`[SEP]`), truncation to 256 tokens
including special tokens, no padding (one text per session run); ONNX Runtime
CPUExecutionProvider, intra/inter-op threads 1, sequential execution,
`ORT_ENABLE_BASIC`, deterministic compute; attention-mask mean pooling of
`last_hidden_state` and L2 normalization in float64; vectors stored as
little-endian float64 base64 keyed by sha256 of the UTF-8 text. Query text is
exactly the task prompt (`AgentRequest.prompt`) and tool text exactly
`retrieval.ToolDocument`, both without prefix; the texts are emitted by Go so
Python never re-implements them. The build step makes no network access (no
`huggingface_hub`; sockets refused while it runs).

Build (repeat per catalog: `catalog/v1/ten-tool`, `catalog/scaled/{10,100,1000}`):

```
go run ./cmd/catalog-build embed-inputs --catalog catalog/v1/ten-tool.snapshot.json --out /tmp/ten-tool.inputs.json
.venv/bin/python -m tools.embedder.build --inputs /tmp/ten-tool.inputs.json --out catalog/v1/ten-tool.prod-vectors.json
go run ./cmd/catalog-build build --catalog catalog/v1/ten-tool.snapshot.json --embedder prod \
    --vectors catalog/v1/ten-tool.prod-vectors.json --out catalog/v1/ten-tool.prod-index.json \
    --manifest catalog/v1/ten-tool.prod-index.manifest.json
go run ./cmd/catalog-build verify --index catalog/v1/ten-tool.prod-index.json --catalog catalog/v1/ten-tool.snapshot.json \
    --embedder prod --vectors catalog/v1/ten-tool.prod-vectors.json --manifest catalog/v1/ten-tool.prod-index.manifest.json
```

The Go agent never runs the model: `index.Load` + `Index.QueryEmbedder()` gives a
lookup-only `embed.Precomputed`; an unseen query fails as `index_stale` with no
fallback. Only **development** task prompts are embedded (four distinct prompts
from `eval/fixtures/v1/tasks/*.json` and `contracts/v1/*task*.example.json`);
tasks of any other split are excluded without reading their prompt. Held-out
query vectors are **not included**: they are added only after T039 publishes
`docs/benchmark/PREREGISTRATION.md`, which produces a new index hash.

Observed artifacts (2026-11-20):

| Index | index_sha256 | Index bytes | Vectors bytes |
| --- | --- | --- | --- |
| `catalog/v1/ten-tool.prod-index.json` (= `catalog/scaled/10`) | `838223be20f3af547b181a7e3811f09f4ca37874b9f4c46aec0bd54190f56fe7` | 62594 | 58798 |
| `catalog/scaled/100.prod-index.json` | `f86847fdeb80df972d296fa523c404fb7b6c31c5c79e8a28059165083f3ac96c` | 468494 | 433738 |
| `catalog/scaled/1000.prod-index.json` | `4b5424e8ccb7374df17e8fd9d7035d6f1a86aeb63bfa00feca05b3fb75a5c1f5` | 4522054 | 4183138 |

A rerun of the build step reproduced the vectors files byte-for-byte. Agreement
with the reference sentence-transformers (PyTorch) output was not measured
(sentence-transformers is not installed); index memory after fresh admission is UNRUN.

Registration and agent use (2026-11-20): the pin is registered byte-identically as
`contracts/retrieval/embedder/production-v1.json` under
`manifest.retrieval_embedder_production`. `retrieval/v1/protocol.json` is unchanged
(its `production` entry still reads `unresolved`), and the model digest is the
`onnx/model.onnx` SHA-256 in the pinned config. The Event v3 validator accepts a
non-development embedder label only if it equals this identity. `agent.LoadIndex`
loads a production index with its lookup-only query embedder, or a development
index. A query with no stored vector fails as `index_stale` before any routing call.

Campaign rebuild (T039 Addendum A, 2026-11-23): `catalog/v1/ten-tool`, `catalog/scaled/100` and
`catalog/scaled/1000` production indexes were rebuilt with `--held-out-after
docs/benchmark/PREREGISTRATION.md` (both `catalog-build` and `tools/embedder` gate held-out
tasks on their registered file SHA-256). Tool vectors and the four development query vectors
are byte-identical; three held-out query vectors were added. New index hashes are registered
in `docs/benchmark/PREREGISTRATION.md` Addendum A (`f1623060…`, `33297aa8…`, `88836dbf…`);
the pilot used the earlier hashes in the table above. `catalog/scaled/10` is unchanged and unused.

## Breadth catalog v2 indexes (T049, 2026-11-26)

No new dependency. `catalog/scaled-v2/{10,100,1000}` production vectors and
indexes (real tools with the v2 description overlay) were built with the pinned
embedder above (same model revision, `config_sha256` and uv `embed` group; CPU,
sockets refused), development queries only (4 prompts), with
`catalog-build --protocol mcpbench-retrieval-v2` (index `protocol_id` v2).
Held-out v2 query vectors are a later campaign addendum through
`--held-out-after docs/benchmark/PREREGISTRATION-v2.md` (the only file the v2
gate accepts). `catalog-build verify --protocol mcpbench-retrieval-v2` passes
for all three.

| Index | index_sha256 | Index bytes | Vectors bytes |
| --- | --- | --- | --- |
| `catalog/scaled-v2/10.prod-index.json` | `a514618ae172326a1620edaaf1c1e6dbb6742d9120ed595acc7d595413fd2ff5` | 64047 | 58798 |
| `catalog/scaled-v2/100.prod-index.json` | `c5ae5f26280d1ef5f4a01f1b62c6dd89299ec816f58e36520fef209d3c4cc0b8` | 473151 | 433738 |
| `catalog/scaled-v2/1000.prod-index.json` | `95ef8d2847db1d8c271b6601f88f178785ddf0b6f838fd19f735ece8aa192b42` | 4539118 | 4183138 |
