# Fixed provider canary refusal

The target's one-send canary refused the fixed Baidu q008 observation before
entering its HTTP client. No response, reservation, fallback, retry, or result
content was produced. The release-gate instruction is to stop on a refusal, so
no further provider observation ran.

The redacted row is in
[spec138-provider-observation-refusal-20261229.json](spec138-provider-observation-refusal-20261229.json).
It records attempted_at as null, response_received as false, and reserved_cents
as null. The offline provider-supply aggregator classifies this as one
other_not_attempted decision in the 2026-12-28 20:00 UTC hour, with zero
attempts and no latency denominator.

## Reproduction

The target used Node v22.23.2, the existing systemd environment file, and the
runtime provider adapter. The script and adapter SHA-256 values were
fbd6a65447ebffdf707a63703fe2fd93024e502d735750d6a7b1886a7f056616 and
264f8a34829cbd7410bf3818fb4b585c3b5ab85d628651360a7ca4f63e513f47.

Recompute the sanitized hourly classification locally:

    node gateway/search-quality-probe.mjs --provider-supply \
      docs/spec138-provider-observation-refusal-20261229.json

No runtime flag was changed to turn the provider on. No Release Check ID was
created or consumed. This refusal does not add a provider attempt and does not
establish a settlement amount.
