# SPEC103 ledger maintenance

The protection artifact and its approved, nonsecret manifest live outside WAG release trees. The manifest binds the installed SearXNG wheel, dependencies, interpreter, registry, configuration, canonical ledger and allowed writers. The same artifact serves SearXNG, the WAG adapter and the probe.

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

## Roll back a release

Restore the WAG code and SearXNG configuration only after confirming compatibility with the current schema-v2 ledger, the same external identity, and the prior approved artifact. Confirm the WAG caller has zero-search readiness and a compatible protection adapter. If either side is incompatible or unverified, keep the affected search process and automated callers stopped. Report degraded readiness until a compatible configuration is verified.

The ledger, anchor and artifact store stay outside release snapshots. The rollback keeps consumed claims, history, pauses and unknown attempts. A configuration change invalidates public evidence bound to the replaced configuration. Verify core readiness and artifact fingerprints without issuing a new public search.
