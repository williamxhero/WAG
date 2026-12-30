# SPEC103 target release receipt — 2026-12-27

This is a sanitized owner-authorized receipt from the target host. It records the
native transaction outcome and its acceptance boundary. It contains no tokens,
credentials or raw provider payloads.

## Transaction

- Target host: `yosef-server`
- Transaction: `runtime-vgebr66o`
- Release ID: `a601825b45fb4f8c8d8de6fef21cb984`
- Artifact digest: `34d3d6397b030ce722ed4712f36a260f14ff696213d4ccebfd97b8a30e40dedd`
- Config digest: `a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1`
- Native transaction result: `committed`
- `.release-current`: `/data/web-access-gateway/releases/runtime-vgebr66o`
- `.release-pending`: absent after commit

The transaction was finalized with `sudo -n python3 /data/web-access-gateway/scripts/release.py commit` through the native coordinator. No hold bypass, manual SQL, ledger edit or second recovery call was used.

## Protected release search

The retained `search-evidence.json` was checked at `2026-12-27T11:05:30.013158+00:00`.

- `backend_transactions`: `1`
- results: `6`
- outbound protection status: `partial`
- admitted engine: `yandex`
- refused engine: `bing`, reason `cooldown`
- `degraded`: `true`
- `retryable`: `false`

This is a real protected release-search receipt. The search is partial and does not establish multi-engine supply, strict-day quality or provider quality.

## Readiness boundary

After commit, authenticated `/readyz` returned `status=degraded` with `core_ok=true` and `public_connectivity_ok=false`. The SearXNG config, Crawl4AI and Playwright core checks were healthy. Public SearXNG search and egress checks were reported as `not_checked` with `lookup_reason=evidence_unknown` by the readiness endpoint. The retained release-search receipt has no egress result, so this document makes no proxy-pass claim.

The sender units were observed active after commit, including the gateway, SearXNG, egress proxy, Crawl4AI, Playwright and healthcheck timer. This observation does not override the degraded public-readiness result.

## Separate egress diagnostic

After the transaction was committed, one explicit read-only HTTPS `HEAD` to
`https://example.com/` was sent through the existing `http://127.0.0.1:7895`
egress proxy. It returned HTTP `200` in `207.783ms` on the target at
`2026-12-27T19:22:25Z`. This validates that the proxy path was reachable for
that bounded request. It is recorded separately because the native
`search-evidence.json` has no `egress` field and the `/readyz` response still
reported public connectivity as `unknown`.

## Acceptance decision

The transaction lifecycle and one-shot protected search evidence are complete for
the recorded release. The following remain open and must not be closed from this
receipt alone:

- live multi-engine and strict-day thresholds
- provider quality and cost acceptance
- RSSHub source permission and live sampling
- public connectivity and egress validation
- final owner acceptance for the overall delivery issue
