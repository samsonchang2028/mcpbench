# T044 live probe runbook (2026-11-21)

**Blocker:** OpenRouter account prepaid balance is 0 (`effective_remaining` is
min(account, key_remaining) — key may show $5 while account is $0). Add credits at
openrouter.ai/credits. **Admission:** `build-only` needs a passing 60 s sample (≥20
GiB available RAM throughout); host load can fail admission with exit 3 while instant
RAM looks fine. The probe retries up to three 60 s samples when only RAM fails
(45 s pause between attempts). On 2026-11-21, three attempts still failed
(`ram_min_gib` 15.18–19.34) on first tries; later **build-only PASS** at 0896047 with
`ram_min_gib` 22.53 — see state/reviews/T044-build-20261121.md. Re-run admission +
build if `main` or images drift before live spend.

**Preflight (no spend):** `.venv/bin/python3 scripts/t044-probe/preflight.py` — see
`state/reviews/T022-readiness-preflight.md`.

**When credits exist:**

1. Fresh 60 s admission (script calls `launcher.resource_monitor.admission`).
2. Rebuild owned images from clean `main` HEAD (`mcpbench-*:t044-probe` tags).
3. Write private `live-plan.json` under `artifacts/private/t044-probe-<stamp>/` (mode 0700).
4. Run: `.venv/bin/python -m launcher --hosted-live <plan>` for task `baseline-project` (read-only).

Automated entry: `scripts/t044-probe/run_t044_probe.py` — supervises the launcher with
`launcher.resource_monitor.Supervisor` (writes `artifacts/admission/t044-probe-latest/monitor-<stamp>.json`).
`build-only` skips credits and runs admission + image build only.

Exit codes: 4 = no credits, 3 = admission fail, 6 = monitor interrupted child.

**Prerequisites (unchanged from T019/T020):**

- `artifacts/private/t018-20261108-01/service.pgpass`
- `artifacts/private/t019-20261109-01/control-template`
- `~/.config/mcpbench-secrets/openrouter-api-key` (mode 0400)
- Owned DB stack available for evaluator/MCP (same as T019).

**Success criteria (T044 acceptance):** real provider usage, settlement verifier releases only
with generation + key-usage proof, strict ZDR pin `deepinfra/bf16`, ledger reconciled,
agent isolation retained (current probe agent hash in `state/reviews/T044-build-20261121.md`).

Post-run gate: `state/reviews/T044-live-acceptance-checklist.md` and
`.venv/bin/python3 scripts/t044-probe/verify_attempt.py`.

**Then:** T022 readiness review → T023 draft invoice → paid chain continues.