# Production recovery receipt 2026-12-30

- Host: `yosef-server`
- Active runtime: `/data/web-access-gateway/releases/runtime-nn8hxiti`
- Recovery wrapper hotfix SHA256: `ca56a69840efb8ffb76c4b0eb2a17ab61af35fca5e5e383835acfc79499eff8e8`
- Native manifest: `da01fcb0b384366fc75b0f6fcb3c1a23d5bf2f5c1d024fb30270c5b3dd7df780`
- Native recovery manifest SHA256: `d68a869c89225fc49c7f02ad846a69fc8a6b1ea7d8ca738429e51474d6379085`

## Observed state

- All WAG services were stopped and sender prechecks were run through the official maintenance wrapper.
- The ledger contains no rows with `attempts.outcome IS NULL`.
- The ledger still contains one `poison` row with reason `unfinished_attempt`.
- `snapshot` therefore reports `unfinished_attempt`.

## Recovery result

The official `terminated-sender` flow reached its native recovery call and returned `evidence_unknown`. The current A artifact requires at least one unfinished attempt for a terminated-sender recovery. It cannot atomically clear a stale `unfinished_attempt` poison after the attempt has already been reconciled. Direct SQLite edits were intentionally not used.

## Service state after the investigation

`searxng.service`, `web-access-egress-proxy.service`, `web-access-crawl4ai.service`, `web-access-playwright.service`, and `web-access-gateway.service` are active. Residual rollback hold drop-ins left by the failed release commit were removed and systemd was reloaded.

## Remaining engineering action

Add an approved native stale-poison recovery operation in the A artifact, then run the WAG wrapper against that operation. This requires a new reviewed A artifact or an explicitly supported native API. WAG-only changes cannot safely clear the poison while preserving the ledger recovery contract.
