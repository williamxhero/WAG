# SPEC103 ledger maintenance

The protection artifact and its approved, nonsecret manifest live outside WAG release trees. The manifest binds the installed SearXNG wheel, dependencies, interpreter, registry, configuration, canonical ledger and allowed writers. The same artifact serves SearXNG, the WAG adapter and the probe.

## Stage a fork wheel with unchanged engine sources

Use the reviewed production artifact directory as `baseline` and its independently
verified `review.json` SHA-256 as `baseline_sha256`. Check the active release
binding first. The archived CI baseline can refer to a different registry.
Use a new output path in a private staging directory outside the artifact store.
Supply the fork's pinned `requirements-protection.lock` and a directory containing
exactly its dependency wheels. Keep the candidate SearXNG wheel separate.

```sh
/usr/bin/python3.12 -I -S -B scripts/spec103-stage-bundle.py \
    "$baseline" "$baseline_sha256" config/searxng/claim-ci-artifact.json \
    "$wheel" "$output" --dependency-lock "$lock" --dependency-dir "$dependencies"
/usr/bin/python3.12 -I -S -B scripts/spec103-stage-bundle-check.py "$output"
```

The root `build_target_artifact.py` entry accepts the same arguments. Both
entries preserve the pinned wheel and require a new destination. A digest
mismatch stops staging before the destination is created. Inspect any partial
output from later failures separately. The check exercises the staged native
validator, parsers, engine imports and launcher inventory without starting a
sender. Confirm the engine sources, registry, holds and configuration against
the active baseline. Changed engine sources require a separate review bound
to that baseline. Never substitute a review for a different registry.

Compare `target-review.json` across independent builds. The local
`review.json` contains the absolute staging path and will differ. The projected
manifest still requires verification at its final destination and the regular
release procedure before activation.

## Read public readiness without sending a search

When `core_ok` is true and public connectivity is unknown, inspect `lookup_reason` on the search and egress dependencies. A lock refusal such as `lock_busy` concerns the local read. The installed adapter can withhold a missing, incomplete or stale record as `evidence_unknown`. Only a matching snapshot whose age reaches the 60-second limit during evaluation yields `evidence_expired`. Neither value establishes a provider failure. Expired counts and provider reasons are discarded. Readiness polling does not refresh public evidence or authorize another release check.

## Inspect one release claim without changing the ledger

### Inspect retained rollback files

Run the reviewed coordinator on the deployment host with release lock access.

```sh
python3 scripts/release.py inspect-rollback "$(cat /data/web-access-gateway/.release-current)"
```

The command checks the current installation, retained protection binding,
previous marker, snapshot layout and each previous inventory file by SHA-256.
Service links must point to inventoried systemd files and dependency links to
the previous candidate's directories. It does not hash dependency trees,
change service state, restore files or issue a search. A failure calls for
investigating the retained files before scheduling a rollback exercise.

On 2026-12-30 the candidate command ran from stdin on the deployment host
against committed transaction `runtime-4pshww0c` and target `runtime-l2a_86oa`.
It checked 150 snapshot entries and verified 138 inventory files. The target
provenance SHA-256 was `117440e0d8ef08566d8d921e462cc5d7fe28ca58656043d897d2ea6abff5e3e4`.
Both transactions used the same artifact. The result had
`rollback_performed: false`. A live compatibility exercise remains outstanding.

### Inspect the current claim

For a committed deployment, run the coordinator from a reviewed checkout with
access to the release inventory. Read the transaction path from the deployment
marker. The coordinator checks it again under the release lock.

```sh
python3 scripts/release.py inspect-current-claim "$(cat /data/web-access-gateway/.release-current)"
```

The command requires a committed coordinated release, no pending transaction
or sender holds, and matching provenance, installed files and manifest pin.
It takes the ID and manifest from that transaction and calls the installed
read-only adapter once. A historical manifest left in the configuration
directory can refer to a different registry and produce `schema_error`.
Check the transaction binding before diagnosing ledger damage. A complete
claim with stale evidence confirms previous consumption only. It cannot
refresh readiness or authorize another search.

A `release_consumed` refusal leaves the current claim unverified and exits
with status 1. The adapter can reject an invalid fingerprint, a missing row
or a row with different artifact or configuration digests. The refusal alone
does not establish consumption or reuse. Do not substitute another release's
receipt or retry the search.

If the release helper reports `status=unknown`, `reason=storage_error` and
`backend_transactions=0` while claiming an ID, keep the reported `release_id`.
SQLite may already have committed the claim before a directory sync or lock
close failed. Zero counts only the backend searches in that invocation.
Stop the release and preserve the transaction for review. Do not retry the
search with the same or a new ID.

When an owner audit needs to distinguish an unknown claim from a clean record,
use the installed adapter with the exact release, manifest and manifest digest.
The command is read-only and requires the canonical A method
`reconcile_release_claim`. It reports the claim state, ingress consumption,
evidence state, boot binding and bounded age. It does not consume ingress,
start a sender, refresh evidence or edit SQLite. An older A artifact that lacks
the method returns `invalid_response` and must not be treated as reconciled.

```sh
"$APPROVED_PYTHON" -I -S -B "$WAG_ROOT/scripts/searxng-protection-state.py" \
    reconcile-release-claim --root /var/lib/wag-route-probe \
    --manifest "$APPROVED_MANIFEST" --manifest-digest "$APPROVED_MANIFEST_SHA256" \
    --release-id "$RELEASE_ID"
```

Keep the senders in their current guarded state while reviewing the result.
This read does not authorize a retry, recovery, release or sampling window.

## Migrate an existing ledger

1. Use the approved maintenance window and record the artifact, manifest file digest, actual service UIDs, approved shared group, and rollback decision. Confirm the manifest names the current canonical root and exact installed Python. The maintenance CLI uses the interpreter invocation whose path matches the installed wheel launchers.
2. Stop the SearXNG and WAG gateway services and stop the WAG healthcheck timer and service. Stop standalone probes, evaluators, release checks and any other cooperative senders. Confirm their processes and any children are gone. The CLI checks the packaged systemd senders separately from the operator's confirmation of all other senders.
3. Run the command as root from the installed WAG release. Use the SHA-256 from the approval record and a nonsecret window reference.

   ```sh
   "$APPROVED_PYTHON" -I -S -B "$WAG_ROOT/scripts/searxng-ledger-maintenance.py" \
       --manifest "$APPROVED_MANIFEST" --manifest-digest "$APPROVED_MANIFEST_SHA256" \
       --authorization "$MAINTENANCE_REF" --senders-stopped
   ```

   The utility checks the existing lock, internal identity and external anchor, stages access for root only and invokes the native transactional migrator. On success it publishes the approved group access with directory mode `2770`, lock and ledger `0660`, and identities `0640`. The original lock and identity are retained.
4. Verify the actual stopped units use the approved group and `UMask=0007`. Configure the minimal state-directory write exception if required by their filesystem sandbox. The external anchor only needs read access. Under each approved identity, verify the native read-only snapshot and the maintenance record. Confirm approved native configuration and the WAG core-only checks before a separate release authorization.

If the command returns a refusal or is interrupted, keep the senders stopped. Review the refusal with the maintenance owner before proceeding. Retain any SQLite journal, completion marker, poison and clock information for A's offline recovery. Recovery uses A's sender termination and authorization proof. A forensic copy is evidence only and must never become an admission ledger or rollback source.

## Reanchor a legacy clock checkpoint

Use this only when the approved maintenance decision explicitly selects `clock_reanchor` for the canonical ledger. The installed A package must export `begin_production_maintenance`, `ProductionRecoveryProof`, and the clock-poison selection API, and its exact artifact and manifest must already pass the project owner acceptance gate. This command does not install or promote an A artifact.

Keep the SearXNG, WAG gateway, healthcheck service and timers, standalone probes, evaluators and release callers stopped and held. Invoke the maintenance command from the installed WAG release using the approved interpreter and manifest pin:

```sh
"$APPROVED_PYTHON" -I -S -B "$WAG_ROOT/scripts/searxng-ledger-maintenance.py" \
    --action clock-reanchor \
    --manifest "$APPROVED_MANIFEST" --manifest-digest "$APPROVED_MANIFEST_SHA256" \
    --authorization "$MAINTENANCE_REF" --senders-stopped
```

The operation binds a single in-process proof to the boot, complete recorded systemd sender inventory, stopped cgroups and captured PID lifetimes, canonical ledger snapshot, identity files and inode tuple. It rechecks those facts at the recovery transaction boundary. Only selected `clock_error` poison rows can be cleared. Mixed or unknown poison, a missing or unexpected unit, a sender restart, a changed boot, ledger or identity, or uncertain storage state refuses the operation. The transaction records the old checkpoint and recovery decision atomically with the new checkpoint.

The command leaves every sender held and does not restart services. After success, verify the read-only native snapshot through the approved installed artifact and record the recovery receipt. A refusal or interrupted command leaves the hold in place. Do not edit the SQLite checkpoint or poison rows manually, and do not retry with a new authorization until the previous transaction outcome has been reconciled.


If the stopped-sender recheck or session close fails after a valid clock recovery, the command exits with code 2 and reports the failure stage and a historical `recovery_reference`. Keep senders stopped. Use the reference to reconcile the maintenance record before making a release decision. A missing or malformed receipt yields no reference.

## Recover an interrupted sender transaction

Check service admission separately from public release evidence. With the approved interpreter and the release's pinned manifest, run

```sh
"$APPROVED_PYTHON" -I -S -B "$WAG_ROOT/scripts/searxng-protection-state.py" check-admission \
    --root /var/lib/wag-route-probe --manifest "$APPROVED_MANIFEST" \
    --manifest-digest "$APPROVED_MANIFEST_SHA256"
```

An `available` result means the read-only service check succeeded. It grants no engine permit and supplies no recovery ID. Missing or expired public evidence alone does not justify maintenance. The terminated-sender command now stops before opening a maintenance session with `no_unfinished_attempt` when admission succeeds. Only an explicit `unfinished_attempt` from the native admission check can proceed to witness validation. Keep holds in place on any refusal. Coordinated resume still requires the audited recovery ID and checks admission again before releasing holds.

Use recovery only when the canonical snapshot identifies an unfinished attempt whose sender was terminated. Keep the WAG gateway, SearXNG, the healthcheck timer and service, standalone probes, evaluators, release checks, and other writers stopped. Confirm the full systemd sender inventory is inactive before invocation. The installed WAG maintenance CLI and A artifact must be the exact owner-accepted versions bound to the manifest.

### Coordinated held release

For a pending `activate-held` release, use the matching release coordinator under
the approved maintenance window. Confirm the target transaction, installed files,
manifest and stopped writers before running the one maintenance command.

```sh
python3 scripts/release.py recover-held "$TRANSACTION" \
    --authorization "$MAINTENANCE_REF" --senders-stopped
python3 scripts/release.py status "$TRANSACTION"
```

The coordinator journals the release ID, manifest digest and digest of the
nonsecret window reference before calling the installed terminated-sender CLI.
It preserves the holds. A successful response records
`sender_recovery.outcome=confirmed`, the native `recovery_id` and the positive
terminated count. Review the native audit rows, pause and sender state before
separately authorizing resume. Only then run
`python3 scripts/release.py resume "$TRANSACTION" --recovery-id "$RECOVERY_ID"`.
Resume rechecks the installed inventory, overlay and native admission.

CI records synthetic results in `held-recovery.json` in both the
`wag-spec103-native-evidence` and `wag-spec103-claim-candidate` artifacts.
The verifier requires each profile's WAG and fork revisions, dependency
lock, Python identity, installed file count and ledger digest from the
pinned wheel. It checks the coordinator and CLI together on three
disposable ledgers. The search and probe cases each link two interrupted
attempts to one recovery and retain a pause. The empty ledger must refuse
with `no_unfinished_attempt` and zero recovery rows. Each case must keep
the sender holds and run maintenance exactly once.
The host checks and clock are simulated. This evidence cannot authorize
resume or establish that production senders stopped.

On refusal, lock contention, interruption or an uncertain result, stop. Inspect
`status` without retrying. An `unconfirmed` intent may already have changed the
native ledger. Any `reconciliation_reference` is for audit only. An abort after
the intent preserves sender holds even with a compatible rollback target.
Never replace the journal, copy an earlier release's ID, or create a new
transaction to retry maintenance. Older held transactions without a bound
receipt need operator reconciliation. An available admission check and
`no_unfinished_attempt` cannot produce a receipt.

### Standalone maintenance

The following command is for separately authorized maintenance outside the
coordinated held-release path. Its output cannot unlock a held transaction.
Do not invoke both commands for one interruption.

```sh
"$APPROVED_PYTHON" -I -S -B "$WAG_ROOT/scripts/searxng-ledger-maintenance.py" \
    --action terminated-sender \
    --manifest "$APPROVED_MANIFEST" --manifest-digest "$APPROVED_MANIFEST_SHA256" \
    --authorization "$MAINTENANCE_REF" --senders-stopped
```

A verifies the native production witness and stopped sender inventory, records the interrupted attempt as `unknown_terminated`, writes a recovery receipt and keeps the engine pause. The command does not restart senders. After success, use the same approved artifact to take a read-only snapshot and record the recovery id, audit rows, attempt outcome, pause and service states. On any refusal or uncertain result, keep all senders stopped and reconcile the transaction before doing anything else. Never retry the interrupted query or edit the ledger directly.

If the final sender check or session close fails after native recovery returned
a valid result, the command exits 2 with `senders: hold`. The optional
`recovery_reference` identifies the record to reconcile with the maintenance
owner. It does not authorize resume. A `recovery_receipt` failure means the
returned result could not be validated. Keep the hold and investigate even if
the next read-only admission check succeeds.

Use `python3 scripts/release.py status "$TRANSACTION"` to compare a previous
operator-supplied reference with that release's status and rollback readiness.
A restored release can retain a reference. It cannot establish a fresh receipt.

## Bind gateway reads to the approved manifest

For protected operation, configure the gateway and release evaluator with the same absolute
`WAG_PROTECTION_MANIFEST` path, approved `SEARXNG_PYTHON` interpreter and
`WAG_PROTECTION_MANIFEST_SHA256` value. Use the 64 lowercase hexadecimal characters
from the approved release record's `manifest_sha256` field. This digest covers the exact
file bytes, including any final newline. Do not derive it at request time from the file
being checked or substitute the manifest's internal `artifact_digest`.

The gateway passes the digest as `--manifest-digest` on both snapshot and ingress
consumption. A missing or mismatched production pin fails before importing the package.
The legacy path variable `ARTIFACT_MANIFEST_PATH` requires the same pin. Leave both
paths and the pin unset for an unconfigured gateway. Protected prepare, activation,
commit and the production claim check require the configured gateway binding to
match the transaction. Evidence replay compares the evaluator's path and digest
with the transaction before requesting a snapshot. Before resuming a protected
rollback, verify that the gateway environment names the retained manifest and its
matching digest. A mismatch or a prior release without the protection binding in
its provenance keeps the senders on hold. A legacy `verified_cli_pin: true` record
also keeps senders on hold even if the binding matches. The current record must
list both verified commands. Protected prepare exercises the staged CLI commands
`snapshot` and `consume-release-ingress` with an empty package directory.
A missing or incorrect pin must fail before
package lookup, while the correct pin must reach the expected missing-package error.
If the CLI rejects the valid fixture before import, check whether the release
account can traverse the approved artifact directory and whether its interpreter
matches the expected path. This failure can occur even with a correct pin.
Leave the release stopped until both commands return the expected results.

Before claiming a release, the checker makes an authenticated, zero-search request
to the existing gateway health endpoint. It sends a fresh 16-byte nonce as lowercase
hex in `X-WAG-Manifest-Nonce`. The gateway's `X-WAG-Manifest-Proof` is the SHA-256
of the nonce text, startup manifest path and startup manifest digest joined with
NUL bytes and encoded as UTF-8. A missing or mismatched response stops the check
before the claim. Ordinary health requests and their JSON bodies stay unchanged.

Each release MCP request carries the same proof format in X-WAG-Manifest-Proof,
using the release ID in place of the nonce. The receiving gateway compares it to
its own startup binding before consuming ingress, including after a restart or
instance change. A mismatch leaves the claim incomplete and sends no search.
The proof checks configuration consistency. Bearer authentication remains required.
Keep senders stopped until all serving instances enforce this check. Older gateways
can ignore the proof header. Preserve both release headers end to end. A proof
without an attempt ID is rejected. If both headers are stripped, the gateway cannot
distinguish the request from an ordinary search.

## Apply an independently reviewed engine source revision

Use this only when A's native source-revision API accepts the exact prior and replacement manifest pair. Both production manifests must be canonical, independently reviewed, retained under the external artifact store, and bound to the installed dependency and interpreter identities. The candidate WAG and fork CI must pin the replacement wheel and engine review. A registry mismatch is not a reason to edit SQLite directly or retry a search.

Stop every unit returned by the maintenance inventory, including gateway, SearXNG, probes, evaluators, health checks and timers. Confirm all senders are stopped before invoking the source-revision action with root, the installed Python and the replacement artifact manifest. Keep all senders held on any refusal or uncertain result. The action binds the exact prior and replacement manifest digests, seals A's stopped-sender proof and commits through A's `begin_source_revision` and `commit_source_revision` APIs. It preserves ledger identity and attempts, records the registry change in the native audit table, and does not switch settings, restart services, create a recovery ID or issue a public request.

```sh
"$APPROVED_PYTHON" -I -S -B "$WAG_ROOT/scripts/searxng-ledger-maintenance.py" \
    --action source-revision \
    --manifest "$REPLACEMENT_MANIFEST" --manifest-digest "$REPLACEMENT_MANIFEST_SHA256" \
    --prior-manifest "$PRIOR_MANIFEST" --prior-manifest-digest "$PRIOR_MANIFEST_SHA256" \
    --authorization "$MAINTENANCE_REF" --senders-stopped
```

The command verifies both manifest file digests and canonical bytes, the pinned registry transition and source installations, then rechecks the complete sender inventory at the transaction boundary. A successful receipt identifies the audit row and old/new registry digests. Afterward, independently run read-only `check-admission` with the replacement artifact. Continue to coordinated release activation only if admission is available and release preflight accepts the same replacement binding. Otherwise keep the senders stopped and reconcile the existing audit row before any further action.

## Rotate an approved native artifact

Use this path only for a healthy, committed protected release with an independently validated replacement. Keep both external artifacts and manifests available. Confirm the actual systemd unit reads the intended INI, stop independent probes and evaluators, and check that the registry and resolved configuration digests match across versions. A change to the resolved configuration digest is rejected during prepare. A registry digest change is accepted only when the replacement artifact's approved interpreter runs the read-only `check-source-revision` adapter against the exact prior and replacement manifest paths and SHA-256 pins. The adapter verifies canonical manifest bytes and installed source identities through A's source-revision verifier without opening the native ledger. A missing, stale, mismatched, or refused pair rejects prepare and removes the incomplete transaction before `.release-pending` is written. After prepare, the separately authorized `source-revision` maintenance action still requires all senders stopped and its own audit receipt before activation.


During the maintenance window, use the reviewed coordinator with the usual explicit source, target and unit roots. Supply all three prepare options together.

- `--searxng-settings` names the live settings file. The coordinator records the path of `WAG_UWSGI_CONFIG`, which defaults to `/data/searxng/config/uwsgi-wag-artifact.ini`. Both files must reside in the same directory.
- `--protection-manifest` names the new `/opt/wag-searxng/artifacts/<artifact_digest>/review.json`.
- `--switch-manifest-sha256` supplies the independently reviewed digest of that exact file.

Prepare leaves the active bindings unchanged. Use ordinary `activate` on the returned transaction. It refuses existing sender holds, stops and checks the sender units, checks admission and switches the gateway pins, native settings and uWSGI paths while senders remain held. The files are replaced individually. Keep the journal and snapshots for interrupted activation. The operator's gateway environment stays outside the release tree. Only the two literal manifest assignments are rewritten.

Check the native descriptor and core readiness before commit. A rotation does not issue a recovery receipt or run a public search. Keep public readiness degraded until matching evidence exists. On failure inspect the journal and service holds. Use the same coordinator and transaction for abort or restore. Aborting before activation retires the prepared journal without stopping services. Once rotation starts, cross-artifact restore keeps senders held even after restoring the old files. An admission refusal also leaves the holds in place. Never reuse a recovery ID to restart them.

For a restored registry rotation with a consumed unknown claim, first run
`release.py reconcile-rotation TRANSACTION --release-id ORIGINAL_ID --inspect-only`.
Expect `rotation=verified` with the original holds intact. This checks the stopped
senders, prior installation, retained candidate, reviewed registry pair, native
admission and same-boot claim without sending a query. Stop on any mismatch.
Run the same command without `--inspect-only` once to archive both journals and
the claim under `held-rollback/` and restore core through held activation.
If interrupted, preserve the archive and pending marker for inspection.
Commit the same activated transaction with native and gateway services running.
The consumed claim stays unknown and public readiness stays degraded.

If a reviewed image engine addition failed at `native_start` before any release
claim, inspect the restored, held transaction with
`release.py reconcile-rotation TRANSACTION --release-id ORIGINAL_ID --startup --inspect-only`.
The coordinator checks the original release ID against the ledger in read-only
mode. An existing claim or an unreadable ledger keeps senders held. Proceed only
after `rotation=verified`. Repeat the command once without `--inspect-only`,
keeping `--startup`. Verify core readiness before committing. This restores
core services without sending a search or establishing public readiness.

## Review disabled search engines

With `WAG_SEARCH_REVIEWED_ONLY=1`, a failed engine stays out of both default
and explicit requests after its cooldown expires. The gateway unit sets
`WAG_SEARCH_EXCLUSION_DIR` to `/data/web-access-gateway/data/engine-exclusions`
so exclusions survive restarts. Each marker uses the URL-encoded engine name
and a `.disabled` suffix. It records only a failure category. A persistence
error leaves the in-memory exclusion active and logs a warning. Repair storage
and confirm the marker exists before restarting.

After independent verification of recovery, archive only that engine's marker
outside the directory and restart the gateway. Native holds and rate limits
still apply. An empty search or a busy shared ledger alone does not disable
an engine.

## Roll back a release

Restore the WAG code and SearXNG configuration only after confirming compatibility with the current schema-v2 ledger, the same external identity, and the prior approved artifact. Confirm the WAG caller has zero-search readiness and a compatible protection adapter. If either side is incompatible or unverified, keep the affected search process and automated callers stopped. Report degraded readiness until a compatible configuration is verified.

Protected releases record prior compatibility from the retained committed WAG inventory, its bound manifest, and the native `/config` response. On restore the coordinator installs a persistent systemd hold for SearXNG, WAG gateway, and the healthcheck service and timer before copying files. Verified compatible rollback removes those conditions in order, proves the restored native descriptor and runs the restored gateway's core-only check before resuming the timer. The report gives `rollback_readiness=compatible` or `held`. Public readiness remains degraded pending separate release evidence.

A held rollback can restore the old files while leaving search and health automation unavailable. Leave the `90-wag-protection-rollback.conf` drop-ins installed until the maintenance owner has verified the replacement native artifact and the compatible WAG caller. WAG does not select or install an external SearXNG binary during restore. An already running protected artifact can be verified against the retained prior manifest, or the current protected runtime can be reused when the artifact and registry are unchanged and the prior settings explicitly bind the approved manifest.

The ledger, anchor and artifact store stay outside release snapshots. The rollback keeps consumed claims, history, pauses and unknown attempts. A configuration change invalidates public evidence bound to the replaced configuration. Verify core readiness and artifact fingerprints without issuing a new public search.

The installed CI profiles record `release_lifecycle.rollback` and
`release_lifecycle.after_restore` in `native-evidence.json`. The offline
coordinator checks a real loopback native descriptor before and after the
simulated service restart. It must restore different prior runtime and
settings bytes, preserve the consumed release and leave public readiness
degraded. A repeated restore must make no further native reads. These
checks use disposable state and do not authorize a live restore.

## Record an explicitly approved egress check

When the approved release operation also covers the shared public egress proxy, add `--check-egress` to the installed `searxng-release-check.py` invocation. After search quality passes it sends at most one HTTPS HEAD to `example.com` through the WAG loopback proxy. It verifies TLS, follows no redirects, and spends up to 1.5 seconds from the existing ten-second release deadline. An unsuccessful or skipped egress check leaves public readiness degraded. The A receipt records the result, and health checks and evaluator replays read it without making another request.
