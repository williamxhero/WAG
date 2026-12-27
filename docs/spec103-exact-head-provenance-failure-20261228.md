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
currently installed native `protection-artifact.json` still identifies artifact
`ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`. The
transaction's config and registry digests matched the reviewed values, but the
artifact identity did not. The release-check guard therefore refused before any
protected search or proxy validation.

No manifest, registry, ledger or service hold was manually changed. The failed
transaction remains retained under the target release directory for audit, and
the prior committed runtime remains active with public readiness degraded.

## Acceptance boundary

This proves the exact-head deployment path and provenance guard fail closed. It
does not provide exact-head live provider, strict-day or release-search evidence.
The next valid attempt requires an approved native artifact binding that matches
the transaction, followed by the normal protected coordinator flow.
