# MCPBench

Benchmarking MCP tool retrieval with a Go MCP service/agent, a separate Python
evaluator and PostgreSQL. The approved first live backend is GPT-OSS-20B through
OpenRouter; native Ollama remains optional and untouched. The first live milestone
is one synthetic draft invoice with full-context tool exposure. Later comparisons remain
subject to the [task DAG](docs/TASK_GRAPH.md).

Implemented: Go MCP billing server/agent, fictional PostgreSQL data, Python
independent grading/reset lifecycle, launcher and JSONL artifacts. The real
scripted-agent workflow passed T019; a native Qwen tool-only probe passed T040.
The runtime security gate remains incomplete; T021 functional v2 trace/metrics
checks passed on a scripted run, which remains excluded from research comparisons
for its outer resource-monitor flag. The hosted adapter, private-key
delivery checks and durable spend accounting passed T043 offline review/testing.
Effective container isolation, provider privacy/identity/key ceilings and the real
OpenRouter invoice remain unverified behind T044 and later gates. See the approved [migration](docs/OPENROUTER_MIGRATION.md) and
[current DAG](docs/TASK_GRAPH.md); no scripted result proves live model success.

The initial hosted tranche is capped at $10 total. Provider pinning, no automatic
fallbacks, strict ZDR and revised contracts are required before paid calls. The
user owns Altair charts; planned T045 exports repeated invoice results as CSV/JSON.

Read [project context](docs/PROJECT_CONTEXT.md), [architecture](docs/ARCHITECTURE.md),
[admission and stop rules](docs/IMPLEMENTATION_PLAN.md), and the [host audit](docs/NODE1_AUDIT.md).
See the [bug log](docs/BUGS.md) for fixed bugs, open findings and validation evidence.
Fresh resource/connectivity admission is required before dependency downloads or
compilation. Container startup and live inference have separate DAG gates.

With installed Go 1.26.8, CPython 3.14.4, and uv 0.13.4, from this repository root:

```sh
# Only after fresh admission; downloads packages into caches and a local .venv.
make setup
# Sequential dependency verification, Go compile/vet, 46 static tests and fixture CLI.
make check
```

`PYTHON=/absolute/path/to/python3.14 make setup check` selects an existing interpreter.
No interpreter, Go toolchain, or source-built Python dependency is downloaded.
See [dependency selections and evidence](docs/DEPENDENCIES.md) and
[image pins](config/images.lock.json). These commands do not start containers,
connect to PostgreSQL/MCP/Ollama, or execute live model tests.

`cmd/` and `internal/` contain Go boundaries. `eval/` owns Python fixtures, grading,
reset, and lifecycle orchestration; `db/` contains migrations/seeds, and
`observability/` contains JSONL instrumentation. Existing contract and fixture
validation commands remain documented in [contracts](contracts/README.md) and
[fixtures](eval/fixtures/README.md). Only synthetic data is permitted.
