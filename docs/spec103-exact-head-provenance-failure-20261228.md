# Exact-head protected release attempt — provenance failure

This receipt records a failed exact-head deployment attempt on `yosef-server`.
The native coordinator preserved the failure and restored the previous committed
runtime. No search or egress request was sent after the provenance check failed.

## Attempt

- Source revision: `aa5106cd1b37b7a34bc2d4e9ca482e9ed1115b19`
- Transaction: `runtime-foduojfm`
- Release ID: `8f482360d03a4560a504228a821517d4`
- Activation result: `activated`, `public_readiness=degraded`
- Protected release check result: `status=not_checked`, `reason=provenance_error`, `backend_transactions=0`
- Coordinator recovery: `abort` returned `restored`
- Rollback readiness: `compatible`
- Restore errors: none

## Diagnosis

The transaction was bound to the reviewed artifact digest
`34d3d6397b030ce722ed4712f36a260f14ff696213d4ccebfd97b8a30e40dedd`, while the
legacy `protection-artifact.json` identifies artifact
`ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`. The
active settings and uWSGI paths both referenced the transaction's reviewed
artifact. Read-only coordinator admission on the restored release was available.
The legacy file does not establish a binding mismatch.

The invocation used the transaction's `candidate/scripts` directory. In
production, `check()` rejects any directory other than the installed target's
`scripts` before it verifies the transaction binding. The generic error does
not identify a failed digest. Use the installed checker with the pinned
interpreter, `-I -S -B`, and the gateway service's authenticated environment.

No manifest, registry, ledger or service hold was manually changed. The failed
transaction remains retained under the target release directory for audit, and
the prior committed runtime remains active with public readiness degraded.

## Acceptance boundary

This proves the exact-head deployment path and provenance guard fail closed. It
does not provide exact-head live provider, strict-day or release-search evidence.
The failed transaction must not be replayed.

## Corrected invocation and successor transaction

The error was reproduced as a checker-location failure, not an artifact
digest mismatch. A new transaction was prepared from the CI-passed WAG source
at `fbab46f98b4c414706c8d67eb42083ee4998171c`, with the approved SearXNG
artifact `5a9d0a79626218195e7bfe5bf9cc7940efc4de2f9058470bea53043b253d67b9`.
Its wheel hash matches the exact shallow-build CI pin. The installed checker
ran with `/usr/bin/python3.12 -I -S -B` and the gateway's systemd environment.

- transaction: `runtime-se6h7irw`
- release ID: `cbf88045df424ff19d7bfd3ecd1518c1`
- coordinator: committed, read-only admission available
- protected search: one backend transaction, six results, Yandex admitted,
  Bing refused with `cooldown`, overall quality `degraded`
- protected egress: not checked by the release checker because its contract
  only performs the proxy check after a passing search
- separate bounded proxy HEAD: HTTP 200 in 284.767 ms
- authenticated readiness: `core_ok=true`, public connectivity false,
  status degraded
- gateway, SearXNG, egress proxy, Crawl4AI, Playwright and healthcheck timer:
  active

This verifies the corrected exact-head checker path and records an honest
partial search. It does not satisfy multi-engine, strict-day, P0/P1 quality,
provider, RSSHub source-permission, or public-readiness gates. The separate
proxy HEAD is not native release evidence and does not upgrade the release
search status.
