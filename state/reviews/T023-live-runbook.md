# T023 — one live OpenRouter draft invoice (2026-11-21)

**DAG:** T022 must close before first payable invoice attempt (operator judgement;
this script does not enforce T022 artifacts).

**Task:** `smoke-invoice` — draft invoice 25,000 cents via MCP, graded against DB oracle.

**Preflight:** `scripts/t044-probe/preflight.py` (credits + effective_remaining > 0).

**Run (after T044/T022):**

```bash
cd ~/projects/mcpbench
.venv/bin/python3 scripts/t023-live/run_t023_invoice.py build-only   # optional refresh
.venv/bin/python3 scripts/t023-live/run_t023_invoice.py
```

Exit codes match T044 probe (4 = no credits, 3 = admission, 6 = monitor abort).

**Success (T023 acceptance):** `original_pass` true in launcher summary JSON;
evaluation/oracle match; usage and settlement artifacts under private run tree;
ledger reconciled within $10 cap; pin `openai/gpt-oss-20b` + `deepinfra/bf16`.

**UNRUN:** replay stability proof, full host measurements archive, independent V sign-off.

**Then:** T045 repeated baseline → T024 live ten-tool validation.