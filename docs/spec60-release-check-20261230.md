# SPEC60 protected release-check receipt

At 2026-12-30T10:52:32Z, the active candidate release ran the repository's protected `searxng-release-check.py` exactly once with the approved isolated interpreter. The native contract recorded one backend transaction.

The search was degraded with `quality_failed`, six results, one responsive engine, and one cooldown refusal. Egress was not checked. The transaction was committed afterward. `/readyz` now reports `core_ok=true`, `public_connectivity_ok=false`, and `status=degraded` with an explicit `quality_failed` reason instead of `evidence_unknown`.

This receipt is negative quality evidence. It does not establish dual-engine supply or public readiness.
