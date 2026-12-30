# Production recovery receipt 2026-12-30

- Host: `yosef-server`
- Active runtime: `/data/web-access-gateway/releases/runtime-nn8hxiti`
- Recovery wrapper hotfix SHA256: `ca56a69840efb8ffb76c4b0eb2a17ab61af35fca5e5e383835acfc79499eff8e8`
- WAG stale-poison diagnostic wrapper SHA256: `f609e05db30327e6ca49dd5c3a93d58f7acbd7f5479595ccbe41330aec90be5f`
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

The diagnostic wrapper change is committed as `8dab90b9b`. A formal protected release was prepared and activated with this wrapper, but commit reached the native overlay/protection verification and timed out because the stale native poison remains. The transaction was restored, all rollback hold files were removed, and all five production services were restarted and verified active. The current committed release remains `runtime-nn8hxiti`.

## Completed native recovery and redeployment

The stale-poison contract was built into native artifact `ef30495ab965a98427904c8200f28e62aaca6c94011f753201ce6f0d6b326e9b`.
Its manifest SHA256 is `e66764dbd071684a807b1327f4fa8e3207643da6221ba16338e2a81585fad771`.
Fresh isolated validation passed after rebuilding the wheel and installed RECORD files.

Native recovery completed with `recovery_id=12`, `decision=stale_poison`, `terminated_count=0`, and `reanchored_count=0`.
The committed WAG runtime is now `/data/web-access-gateway/releases/runtime-sqzj_n02`.
All five production services are active. The native descriptor reports `admission=available` with `reason=null`.
Ledger verification reports `unfinished_attempts=0` and an empty `poison` table.
The authenticated readiness endpoint reports `core_ok=true`. Public connectivity remains degraded until fresh live evidence is collected.
