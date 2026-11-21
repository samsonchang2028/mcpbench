# T044 host evidence code review (2026-11-21)

Independent adversarial review (task 4d52d67e), three rounds, final **APPROVE**,
no P0–P2 open. Integrated 7dce60c..f04acbe.

- Round 1 CHANGES REQUIRED: P1 settlement trusted the agent's call list
  (unreported calls could release capacity); P1 provider pin not enforced;
  P2 prefix model match; P2 endpoint variant unprovable; P3 decimal leniency,
  key ancestor walk, error-code allowlist, retries, read-path mkdir, zero fee
  classes, test reasons.
- Round 2 APPROVE (c4591fa): key-usage completeness, replay rejection, exact
  model, deepinfra/bf16 pin, named attestation reasons; two liveness P2s
  (float-accumulated usage) fixed in 895e779; round 3 APPROVE; P3 precision
  fix f04acbe.
- Live no-cost metadata collection against OpenRouter re-verified all four
  receipts; admission refuses while account credits are $0.

Open P3 (accepted): ~2 nanoUSD/call lag window; 60 s key freshness versus
prepare time to be measured in the probe; settlement cannot prove the endpoint
variant (rests on provider.only and agent route checks).

UNRUN: rebuilt agent image with CA bundle (BUG-057), live harmless probe,
settlement against real generation records.
