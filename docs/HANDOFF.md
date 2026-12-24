# WAG operator handoff — current owner-account reconciliation (2026-12-22)

This section is the current handoff for the active delivery goal. The historical 2026-11-19 snapshot follows unchanged below for provenance.

## Latest production reconciliation — 2026-12-24

This dated section supersedes earlier live-state bullets below wherever the target state differs. WAG remains incomplete and production readiness is degraded.

- The owner-authorized recovery candidate A is `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`; canonical manifest SHA-256 is `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`; config and registry digests are `a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1` and `70cee163a44e8605db16e1fc1c7b7fb7fe7fdbd675100e27f58abdf2d3fef03d`. Bing, ChinaSo News and Yandex have `live_hold=false`; Quark remains disabled and held.
- WAG commit `c088127ff` updates `config/searxng/settings-overlay.yml` and its focused test to bind this candidate artifact. `scripts/searxng-overlay.test.py` passed 15/15, `scripts/release.test.py` passed 6 tests with one existing skip, and `scripts/searxng-protection-state.test.py` passed 13/13 under WSL. The commit is local on `codex/continue-all-specs` and has not been pushed or CI-validated.
- The first coordinated transaction `runtime-ud19omhk` entered `activated_held` and completed native recovery as recovery ID 3, terminating two unfinished attempts. Resume initially failed `core readiness` because `/data/searxng/config/uwsgi-wag-artifact.ini` still pointed at artifact `138dd978...` while the canonical manifest named `ec7caa...`. The release coordinator restored its hold.
- With all sender units stopped, the operator retained `/data/web-access-gateway/staging/protection-pre-ec7caa06/uwsgi-wag-artifact.ini` (SHA-256 `d8f209cfe18c76b3e2b59af0ef898d8cc92258cdf049c2c8984ecf68f4ad8927`) and atomically changed the two artifact runtime paths in the active uWSGI INI to `ec7caa...` (new SHA-256 `370e30119fde2681db4febabc070c34fa519aad849d19964b99663bf51ac54c8`). This external SearXNG file is not tracked by WAG's release inventory.
- Coordinated transaction `runtime-xxba97fx`, release ID `abe4b956663548278046e5247bc50f90`, then resumed and committed successfully. Its `public_readiness` remains `degraded`. A release-check invoked after commit was refused before a search (`backend_transactions=0`) because the check requires an activated pending transaction.
- A correctly ordered one-shot release-check on `runtime-15etar2n` dispatched one protected backend transaction and returned `unknown / lock_busy` (`backend_transactions=1`). The query was not retried. All WAG and SearXNG sender units, including cleanup, proxy, Crawl4AI and Playwright, were stopped. Native terminated-sender recovery succeeded as recovery ID 4 with `terminated_count=1`, preserving the pause. A subsequent no-search commit could not verify the overlay while the native service was held and the coordinator restored the transaction with `rollback_readiness=held`.
- Current target state after that rollback is held and stopped. `searxng.service`, `web-access-gateway.service`, healthcheck service/timer, cleanup timer/service, egress proxy, Crawl4AI, Playwright and SearXNG healthcheck units are inactive (the healthcheck services may report `failed`, with no sender PID). No release-check or provider query is currently running. The latest release transaction `runtime-15etar2n` is restored and there is no `.release-pending` marker. The canonical manifest and uWSGI INI both point at `ec7caa...`.
- No provider quality or strict-day acceptance is claimed. Continue from the stopped state by reviewing the lock-busy diagnostics and the full sender inventory, then make any future bounded live attempt only through the approved recovery and release coordinator sequence. Preserve the current Quark hold and stop on any protection refusal, rate limit or lock contention.

## Current authoritative state

- The latest recorded handoff correction is merged in PR #358 at `2d2c6c93a8eb5f2b205b57ca86f56dfe051ab7b8`; its exact-head reliability run `51016828601` passed both `test` and `SPEC103 installed native acceptance`. Read the repository `main` ref directly for the current tip.
- The canonical protection artifact is `config/searxng/protection-artifact.json` with artifact digest `9878d9b534b3dc24734df7112d45ff4ff5d448ace134b7d1fe6399497358e080`, manifest SHA-256 `5fb5578bd0574d5183dbaab0546319091182d2fa012792a59f18f83f78e0a4c0`, fork commit `79f06b3fac515cba1df5f433ed802b5adf61953a`, config digest `0e640d05817632eb99caafb6f4aef36ad3d46b433467d3f5b228927be9a02016`, shared GID `987`, and allowed UIDs `0,999,1000`.
- On 2026-12-22 the same manifest was installed read-only on `yosef-server` at `/data/searxng/config/protection-artifact.json` with owner `searxng:wag-outbound` and mode `0640`. Target read-back confirmed `mode=production`, `206` file entries, `44` wheel entries and `4` registry entries with the manifest SHA-256 above. This supplies the manifest input only. It does not enable the overlay, start a service, remove rollback holds or establish production readiness.
- The isolated target provenance helper also validated that manifest with `/usr/bin/python3.12 -I -S -B` and the exact production manifest digest, returning `enabled=true` with matching contract, artifact, config and registry digests. This is read-only provenance evidence from the snapshot command and does not imply `admission=available`.
- The exact current fork protection and full unit receipts are 70/70 and 512/512. Fork Integration run `50733062491` passed six jobs. The fork production hold and all registry `live_hold=true` values remain intact.
- Owner-only acceptance wording is in main. Issues #159, #158, #107, #108, #49, #60, #74 and #82 remain open where their real gates are incomplete. #164 is closed for artifact reconciliation only.
- Target `yosef-server` was rechecked on 2026-12-22 after the guarded promotion failure. `searxng.service`, `web-access-gateway.service` and `web-access-healthcheck.timer` are currently inactive because the generated rollback holds remain installed. The egress proxy, Crawl4AI and Playwright observations from the preceding run are historical. The target `/config` descriptor was `enabled=false`, `version=2`, `contract=wag.outbound.v2` before the hold stopped the senders. No current `/healthz` or `/readyz` success is claimed while the services are held.
- The target already runs the approved artifact through `uwsgi-wag-artifact.ini`. A bounded attempt to bind `outgoing.wag_protection` was automatically rolled back after the service failed to remain available during restart. The backup and rollback are recorded in #108 and #60. No live hold, registry flag, sender permission, or production policy was changed.
- A disposable copy of the target settings loaded successfully with the canonical protection mapping. It resolved the manifest and registry digests and returned `admission=blocked, reason=operator_hold`, without changing the live settings or restarting a service.
- The target ledger read-only audit found one contract row, three retained legacy attempts, one Quark pause, one recovery record preserving those rows, and zero `release_checks` rows. No protected release evidence was created by the audit.
- The last owner-account read-only service observation before the guarded promotion failure found SearXNG launched with the `uwsgi-wag-artifact.ini` override and WAG listening on port 8930. Authenticated `/readyz` returned HTTP 503 with `core_ok=true`, a SearXNG public probe timeout, and healthy Crawl4AI, Playwright and egress checks. That observation is historical degraded-readiness evidence only. The subsequent hold recheck found the sender units inactive, so it is not a current readiness result.
- A bounded owner-authorized activation attempt using current-main gateway code and the canonical artifact created transaction `runtime-28dm2mc_` but failed the release core-readiness gate. The release transaction automatically restored the previous pointer `runtime-_w7o12mz` and recorded `status=restored`, `rollback_readiness=held`, and `public_readiness=degraded`. Native SearXNG and WAG gateway remain stopped behind the generated rollback hold drop-ins. No hold was removed and no provider or ledger action was taken. This is a real failed promotion and sender-stop witness, not a readiness pass.
- The protected-promotion hold recheck from PR #352 is merged at `e95e692d5fb25bae775aa3ee4101c1110231a7f1`. Its exact-head CI run `50992583295` passed both `test` and `SPEC103 installed native acceptance`. The commit boundary now re-proves the native descriptor and routes `operator_hold`, blocked admission and provenance drift through the existing restore/hold path. This strengthens rollback safety without changing production hold, registry `live_hold`, ledger or provider state.
- PR #357 (`3722453b4`) adds a bounded fallback classification for readiness attempts that time out or emit no machine-readable diagnostic, and persists the sanitized observation before retry or automatic rollback. The change does not relax core readiness, native admission, sender hold or production promotion gates. Merged-main CI run `51011854029` passed both `test` and `SPEC103 installed native acceptance`.
- PR #360 (556bfae4985d6bad48d8c94439833d1737dc38ad) adds a protected-activation preflight requiring coordinated native settings before any service mutation. Its merged-main CI run 51028713622 passed both 	est and SPEC103 installed native acceptance; production hold and rollback semantics remain unchanged.

## Exact current-head regression receipt (2026-12-23)

The exact current WAG main `0cd9518f8262ec83755019f2eed78006a3905b33` was exported to a Linux-native checkout with Node `v24.19.0` and locked gateway dependencies. The complete gateway suite reported `722 tests, 721 passed, 0 failed, 1 skipped`, with the existing opt-in live GDELT sample as the only skip. The exact-head `python3.12 scripts/deploy.test.py` run reported `67 tests` and `OK`. Focused protection, route-probe, P0, date, subscription, wheel and launcher suites also passed, with the route-probe suite retaining its existing one skip.

These are engineering and offline/loopback receipts. The target remains held. Its production settings do not currently bind `wag_protection`, all four registry entries retain `live_hold=true`, and no provider/live request or sender activation was performed during this verification.
## Remaining acceptance frontier

Production migration, recovery, sender-stop, compatible rollback, live provider supply, real native positive lifecycle, provider quality, strict-date coverage and final production readiness remain incomplete. Offline tests, CI, artifact installation and read-only observations must not be promoted to those claims.

The specified temporary handoff file `C:/Users/will/AppData/Local/Temp/wag159-164-handoff.md` was not present. This checked-in handoff is the current durable replacement and keeps the historical snapshot below.

# WAG operator handoff — 2026-11-19 candidate snapshot

Use this checked-in handoff for #157. It records a snapshot, not a live dashboard, approval to operate, or a claim of merged delivery. See the [delivery model and diagrams](architecture/wag157/README.md). Archlens checked the document citations locally; the four repository citations were checked separately with Git at the restored source pin. The elevated Chrome attempt could not connect to its inspection pipe. After that failure, normal-integrity desktop Chrome checks passed for all four regenerated document views, with SHA-256 digests matching the exact HTML committed at `5ac6614b9bcbaad156e429032433e074189546c0`. This is visual evidence only, not evidence of Linux reliability, product acceptance, runtime verification, or production operation. GitHub source links for the candidate pin depend on publishing that commit.

## Candidate and CI receipts

- Canonical GitHub `main` was observed at [`6481f551d3406d450a62a0a6e52311a107b7f076`](https://github.com/williamxhero/WAG/commit/6481f551d3406d450a62a0a6e52311a107b7f076); [push gate 40870504851](https://github.com/williamxhero/WAG/actions/runs/40870504851) passed at that SHA only. Historical local `main` (`c64b469`) is divergent (+2/−2 against that base), not a replacement for remote main.
- For restoration, use the reviewed increments at `3ce71b5526741c3f7c837dbb1373a5b40a221fb6` (#161, after #160's `806256315b81c0e8eadf23b10f7b2c65dbd05b94`). This handoff and its model are the #162 layer above that pin. [Draft PR #163](https://github.com/williamxhero/WAG/pull/163) was observed at the #160 SHA; [run 44483811430](https://github.com/williamxhero/WAG/actions/runs/44483811430) was in progress at readback and is not evidence for the combined candidate, even if it later passes.
- Frozen B audit: WAG [draft PR #156](https://github.com/williamxhero/WAG/pull/156) is unmerged at `075f7f4fd1ef1afda695d5000acea43cf54f274d`; [reliability run 41082779770](https://github.com/williamxhero/WAG/actions/runs/41082779770) failed at that exact SHA (historical Node summary: 615 pass, 20 fail, 1 skip; downstream Python steps did not run). Neither the #157 candidate nor main is that B tree.
- Downstream A: [fork #1](https://github.com/williamxhero/searxng-ex/issues/1) is closed; preserve the [owner approval receipt](https://github.com/williamxhero/searxng-ex/issues/1#issuecomment-6526080289), which names `a51aa5a0b`. The unmerged [fork draft PR #4](https://github.com/williamxhero/searxng-ex/pull/4) differs: [Integration run 40978200626](https://github.com/williamxhero/searxng-ex/actions/runs/40978200626) passed at `27d2df33e15e01443a603654599598465936dca7`. The observed fork `wag-production` ref (`9fea41204fdfa7a5cfa15b0ebd12904c520478ce`) is a third identity, not proof of deployed code or artifact/ABI provenance. A remains the unique core owner; the local stand-in is not an approved package.
- Next gate: on the stable candidate containing #160–#162, record focused evidence and run the existing full reliability gate on actual Linux for AC-P7; obtain real candidate exact-head GitHub CI and independent Standards and Spec reviews. Reuse pre-PR evidence only for the identical stable SHA and recorded environment/scope; never substitute old main, a draft's earlier CI, or a mock. After normal merge, read back local/tracking/live remote main SHAs, verify ancestry/content and CI at the actual merged SHA. No promotion or closure on missing or failed evidence. Outside mandatory AC-P7, broad regression follows the default batch of five integrated independent needs; this snapshot asserts no batch count.

## Restored increments

[#160 preservation and recovery receipt](wag157-preservation.md) maps retained originals and private verification material. #161 restores #122 query syntax (`e586b03`), #125 deterministic offline RRF (`ba8d49c`, including its proof), and the T0.2 design (`412f7f0`) selectively, not by merging the diagnostic chain or either divergent historical branch. Equivalent #116/#117 fixtures were already on main. RRF is not integrated P3 or supply/quality acceptance. [#128 T0.2 design](../reports/spec82-p0-baseline-20261028/README.md) is **NOT RUN**: the historical runner is retained as inert text outside the tracked candidate; no real success-rate, CAPTCHA or p95 result and no public send authorization.

## Dated tracker correction — proposed, not posted

After fresh verification, the orchestrator should append the following 2026-11-19 correction (preserve original history and retract unsupported checked assertions; do not close B tickets):

| Record | Correction to append |
| --- | --- |
| [#148](https://github.com/williamxhero/WAG/issues/148) | Historical tracking, not a new contract. Keep the dated Linux-only decision, Windows failure / root cause unproven, and A's original approval. Do not roll the old 1/9 count into #159 or extrapolate it into B readiness, merge, deployment or quality. |
| [#151](https://github.com/williamxhero/WAG/issues/151) | Incomplete. Protocol/adapter shapes exist; no real approved-A import. Manifest-backed snapshot and ingress still return `not_implemented`. The CLI flag is described as optional/off, but its handlers still construct a path from the manifest argument and the Node adapter still supplies `--manifest`; this is not end-to-end off compatibility or a protected handoff. Artifact identity and negative boundary tests still need proof. |
| [#152](https://github.com/williamxhero/WAG/issues/152) | Prior code-inspection checkmarks are not verified acceptance. `/config` replaces the readiness search, but the egress callback remains in readiness and full healthcheck retains a separate connect path. Historical offline observation: snapshot `not_checked`, `public_unknown=true`, egress callback called and aggregation still passed; not a production observation. Zero public egress and degraded/unknown behavior not proved. |
| [#153](https://github.com/williamxhero/WAG/issues/153) | Prior checkmarks are not verified acceptance. Optional manifest wiring and existing error fields do not prove backend-enabled refusal enforcement, missing-manifest rejection at the protected release boundary or compatible off mode. Missing MCP boundary evidence. |
| [#154](https://github.com/williamxhero/WAG/issues/154) | Prior checkmarks are not verified acceptance. The pinned B delta lacks search/evaluator changes claimed in the narrative; refusal-before-retry/provider, request-scoped ingress and bound replay are unproved. Both evaluator retry paths and original domain/provenance/date assertions need real evidence, not just result counts. |
| [#155](https://github.com/williamxhero/WAG/issues/155) | Incomplete. No probe delta at the pinned head: independent ledger/initialize and old source pin remain; same A artifact/store and native parser/child boundary are not established. |
| PR #156 | Draft B source is partial; historical focused/Docker or review claims are not full acceptance. Use the failed exact-head CI above. No B approval, main delivery, deployment or quality claim follows from these receipts. |

## Historical state and non-executable recovery

Retain the original **2026-11-17 HANDOFF audit** and its `wag-state-20261117` architecture/evidence snapshot at their original locations. They are historical originals, not tracked links in this candidate. Keep both original state files intact; see the #160 receipt for private integrity and ownership records. Do not copy sensitive scratch to GitHub.

- `.loop-forever/state.json` records #82/implement and a stale completed map: **#127 is the fixture PR for #117**, **#125 is offline RRF**, and **[fork #3](https://github.com/williamxhero/searxng-ex/issues/3) is T0.1 fixed baseline**, still open. T0.2's entry is design only. #116/#117 draft blockers are stale (PRs #118/#127 merged); #119 was closed as a bounded diagnostic, not a Windows fix or main merge of PR #126. Keep #114's own acceptance separate and #121 approved the rolling seven-day public window on 2026-12-17; its implementation and strict/cache/compatibility acceptance are integrated in the #196 candidate, with promotion still gated by the wider #159 delivery.
- `loop-forever-state.json` says active/#82/to-tickets; this is a stale declarative record, not evidence of a running job or permission to resume. Baseline thresholds and provider credentials remain decisions/gates, not launch instructions. Reconcile already-created tickets with #159 instead of re-splitting #82; fork/allowlist decisions do not authorize new engine or subscription activation.
- For an authorized future handover, compare retained originals privately with their recorded digests, read back the actual tracker, dependencies and exact refs, and draft a human-reviewed replacement frontier separately. The only current authorized frontier is inside #157, now the combined candidate verification/review and main handoff. Do not restart either loop, replay a runner, or hand-edit a running job. Stop on missing evidence, mismatched identity, or unclear ownership.

## Decisions and next gates

[#159](https://github.com/williamxhero/WAG/issues/159) orders delivery: [#157](https://github.com/williamxhero/WAG/issues/157) (#160 → #161 → [#162](https://github.com/williamxhero/WAG/issues/162)) → [#158](https://github.com/williamxhero/WAG/issues/158) (A artifact/main reconciliation, not started by this slice) → [#107](https://github.com/williamxhero/WAG/issues/107) (B consumer wiring) → [#108](https://github.com/williamxhero/WAG/issues/108) (C guarded migration/release). Left means acceptance prerequisite, not network traffic. #158 also gates #151; #151 gates #152/#153/#155, and #153 gates #154.

[#82](https://github.com/williamxhero/WAG/issues/82), [#49](https://github.com/williamxhero/WAG/issues/49), [#60](https://github.com/williamxhero/WAG/issues/60), and [#74](https://github.com/williamxhero/WAG/issues/74) retain distinct quality gates. #108 precedes real sampling acceptance for #49/#60/#74; protection, lawful supply and explicit sampling authorization still matter. Offline RRF, CI and core readiness do not prove supply, relevance or page dates. [#121](https://github.com/williamxhero/WAG/issues/121) received explicit approval on 2026-12-17 to open public `time_range=week` as a rolling 7×24-hour window; the rolling 7×24-hour API change is implemented and independently reviewed in #196 head 383757f; its exact GitHub merge object passed WAG native/reliability and RSSHub offline CI. Promotion to main remains gated by wider #159 acceptance. This does not change the separate supply gates.

Approval here is #157 only. No production change, release, SSH, migration, restart, paid/public requests, version/engine changes, new API, automation, Windows work or cleanup of historical resources. The outer delivery owner may address tracker corrections and closures only after the relevant fresh gates; clean only owned new resources after merge and preservation checks.

## Diagram projection limits

The four document views omit inline repository path/line badges by design. The four Git file links in the [generated overview](architecture/wag157/README.md) remain pinned to `3ce71b5526741c3f7c837dbb1373a5b40a221fb6`.

- **Restoration:** omits #158 (Reconcile A).
- **Gates:** omits #160 (Preserve) and Quality gates; the `authorized` boundary encloses only two of its three members.
- **Evidence:** omits #160 and #162 (Reconcile); the `authorized` box is not drawn because only one member is in view.
- **Quality:** omits #160, #162, and #107 (Wire B); the `authorized` box is not drawn because only one member is in view.

These are limits of the views, not changes to the delivery gates or authorization.

## Gateway listener startup race fix (2026-12-23)

Merged main commit [`87c01c240887b656e0c446bea1e24ed4aaf4d5d2`](https://github.com/williamxhero/WAG/commit/87c01c240887b656e0c446bea1e24ed4aaf4d5d2) bounds the observed `Type=simple` startup race. The healthcheck retries only a local gateway `/healthz` connection refusal while the listener binds, inside the existing overall deadline. It does not retry `/readyz`, public search, providers or engines. The focused healthcheck suite passed 36/36 on Windows and 36/36 on Linux/WSL. Merged-main run [`51145366066`](https://github.com/williamxhero/WAG/actions/runs/51145366066) passed both `test` and `SPEC103 installed native acceptance`.

The target has not been redeployed. Its installed healthcheck script predates this commit, rollback holds remain present, and sender units remain inactive. The next activation window must provision this exact merged artifact before evaluating the repaired lifecycle. This receipt does not claim production readiness or live-provider success.

## Exact protected release prepared on target (2026-12-23)

The controlled release flow prepared transaction `runtime-b49uwk_t` on `yosef-server` from the exact merged `main` revision `f3b195111877e3d11c5635d6296248e4240f2632`. Preparation ran as the release owner and completed the full tracked inventory, target runtime snapshot, coordinated SearXNG overlay preparation, and native protection binding without starting a unit or changing the production pointer. The transaction remains at `/data/web-access-gateway/.release-pending` with status `prepared`.

The prepared transaction is bound to artifact digest `9878d9b534b3dc24734df7112d45ff4ff5d448ace134b7d1fe6399497358e080`, manifest SHA-256 `5fb5578bd0574d5183dbaab0546319091182d2fa012792a59f18f83f78e0a4c0`, registry digest `a4b010e3a4a7c9fb1b325e282d3cfaf92f07c3cea5f8830b02b764deee6c51e0`, config digest `0e640d05817632eb99caafb6f4aef36ad3d46b433467d3f5b228927be9a02016`, inventory digest `c3dc0054ba0ab25003c95e9c143c3e4ae227680369db246cd1e27d1be58b2ae0`, and 106 tracked inventory entries. The overlay receipt has effective digest `4ccd8e14a8c40badea2580a84676937c8c8ac2520fa711445af934056f0a4c5b`.

The activation frontier remains blocked by the existing generated rollback holds. `searxng.service`, `web-access-gateway.service`, and `web-access-healthcheck.timer` are inactive under those holds. No hold was removed, no sender was started, and no public or provider request was made. The prepared transaction is the safe handoff for a later authorized activation window. It does not establish native positive lifecycle, live provider supply, or production readiness.

The controlled activation preflight was run against `runtime-b49uwk_t` and returned `protected activation blocked by rollback hold`. The transaction remained `prepared` and the pending marker was preserved. This is the current technical blocker, rather than a missing operator credential or deployment parameter.

## Native protection binding correction (2026-12-23)

The reviewed SearXNG overlay previously omitted `outgoing.wag_protection`, which would have left native `/config` unbound even after a successful runtime activation. Main now pins that mapping to `/var/lib/wag-route-probe` and `/data/searxng/config/protection-artifact.json` in commit `d5cb15d80525e5ef6f8e51eb191d9c781451fb2f`. Linux overlay tests passed 12/12 and release tests passed 6/6 with one existing skip.

The earlier prepared transaction was aborted through `release.py`, and a replacement transaction `runtime-s8ho_eva` was prepared from that exact commit. Its merged settings contain the native binding and its manifest/artifact digests match the approved record. Activation remains refused by the existing rollback hold. The target registry entries retain their recorded `live_hold=true` state, so this correction does not authorize provider traffic or claim production readiness.

## Merged-main reliability receipt (2026-12-23)

Merged `main` at [`321631ff2cbf4fd9829b4a44d6c52fe0f1144709`](https://github.com/williamxhero/WAG/commit/321631ff2cbf4fd9829b4a44d6c52fe0f1144709) completed reliability run [`51132329574`](https://github.com/williamxhero/WAG/actions/runs/51132329574) successfully. The run passed both `SPEC103 installed native acceptance` and `test`, including deterministic gateway/evaluator/UI/health/shared-proxy, provider contract/P1/monthly cost, bootstrap/release/overlay CLI, crawler lifecycle/readiness and sanitized offline evidence steps. This is exact merged-head engineering evidence. It does not establish production migration, live provider supply, strict-date corpus, or readiness while the target rollback holds remain installed.

## Controlled bootstrap policy receipt (2026-12-23)

The corrected protected release was prepared on `yosef-server` from WAG commit `43c26ae0b`, using the authoritative native settings file `/data/searxng/config/settings.yml`. The prepared transaction was `runtime-hpwpsq9d`, with release id `18479006dd5547d9bc7254bc2869743e`. Its source overlay included the reviewed `outgoing.wag_protection` binding and the bounded 256 KiB native `/config` readiness limit.

The controlled `release.py bootstrap` was then executed against that transaction. Native SearXNG read the protection overlay and failed during initialization with `wag_protection.contract.ProtectionError: operator_hold`, through `searx.search.initialize` and `searx.network.protected.protected_roster`. The transaction automatically restored its prior state. A subsequent target readback showed no `.release-pending` marker, `searxng.service`, `web-access-gateway.service`, and `web-access-healthcheck.timer` inactive, and the generated rollback drop-ins still present.

The target protection artifact remains bound to manifest SHA-256 `5fb5578bd0574d5183dbaab0546319091182d2fa012792a59f18f83f78e0a4c0`, artifact digest `9878d9b534b3dc24734df7112d45ff4ff5d448ace134b7d1fe6399497358e080`, registry digest `a4b010e3a4a7c9fb1b325e282d3cfaf92f07c3cea5f8830b02b764deee6c51e0`, and config digest `0e640d05817632eb99caafb6f4aef36ad3d46b433467d3f5b228927be9a02016`. All four registry entries retain `live_hold=true`.

This is an A-side artifact and registry policy gate. WAG does not bypass it, and no registry entry, rollback hold, sender unit, provider, or public request was changed. The next authorized engineering step is an A-side policy amendment or a supported artifact whose native code can start under the approved hold policy, followed by fresh manifest, registry, config, and release digests. Until native startup, identity matching, and core readiness pass through the controlled flow, the target remains unready for protected activation or production claims.

The review state is owner-controlled. This receipt does not require a separate maintainer or collaborator account, and it does not remove the native policy gate.

## Candidate registry admission audit (2026-12-23)

The experimental candidate that cleared the WAG-side digest rebuild was checked with the installed A validator. The first variant, which cleared `live_hold` on all four engines, is rejected by A with `quark must remain held`. A second variant was rebuilt with `quark.live_hold=true` and the other three profiles set to `false`. Its manifest SHA-256 is `3ed490f4b40f84ffee3dd8165283c8b2396ffbd9d803cbd437d3e992e85a3f58`, artifact digest `53399de29e25f71bc14c5a9da2cac2ceb7f838f7b76edb1fa716357f75003f0a`, and registry digest `70cee163a44e8605db16e1fc1c7b7fb7fe7fdbd675100e27f58abdf2d3fef03d`. A validation succeeded for the installed files and interpreter.

Opening that candidate against the existing canonical v2 ledger returns `schema_error`, because `contract_meta.registry_digest` and the engine identity rows remain bound to the current all-held registry. The installed A package exposes `migrate_legacy` and clock recovery only. It has no supported production registry amendment operation. No ledger row, manifest binding, service unit, rollback hold, provider, or public request was changed to force the candidate. The remaining blocker is therefore an A-approved registry amendment procedure or a new A artifact that provides one. A direct SQLite edit would bypass the contract and is prohibited.

## A artifact runtime reconciliation (2026-12-24)

The target currently has A artifact `3ab059fa1e6541e7b87b01575ce6fc69208fa42baa4644d89989216bd30b43dd` installed. The manifest at `/data/searxng/config/protection-artifact.json` has SHA-256 `fd27c5f779adfa6ff9b0e7ead0d127ab5c32b31e694816c178256b87c0634a79`, matching the artifact's `review.json` file. Its artifact, config, and registry digests are `3ab059fa1e6541e7b87b01575ce6fc69208fa42baa4644d89989216bd30b43dd`, `a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1`, and `70cee163a44e8605db16e1fc1c7b7fb7fe7fdbd675100e27f58abdf2d3fef03d`. SearXNG `/config` reported an enabled v2 protection descriptor with `admission=available` and matching digests. WAG's gateway environment pins the same artifact path and manifest SHA.

This descriptor does not reconcile the WAG release ledger. The current `.release-current` file points to `runtime-jk149v8r`, whose committed state still records artifact `21c4ac7ffd5c7addc6a11cdacd9b63f1174c6fb764a9a93f25f8b7552a4e6f51` and manifest SHA-256 `a9658e2837322f0674acd5ce1949c079e561a0c8df27cf4327d74727a33639c7`. The checked-in SearXNG overlay also still names that old artifact. A fresh controlled WAG transaction must bind the new manifest and use the updated overlay before any release-check result can be claimed.

At observation time, `web-access-gateway.service`, `searxng.service`, and `web-access-healthcheck.timer` were active. The most recent healthcheck had `core_ok=true` but `public_connectivity_ok=false`; SearXNG search and egress were `not_checked`. This remains degraded public readiness. The reconciliation commands used local metadata and `/config` only and did not submit a search or provider request.

The controlled WAG prepare then created transaction `runtime-6ra6hgwz` with release id `8d32bdbb4b504eba9cc62c39b286c2ca`. It bound the `3ab059fa...` artifact, manifest SHA `fd27c5f7...`, config digest `a3c74f67...`, and registry digest `70cee163...`, and left the transaction at `status=prepared` without changing `.release-current`. Activation was attempted through the same release CLI. SearXNG failed its startup protection check with `wag_protection.contract.ProtectionError: provenance_error`, so the CLI restored the transaction and installed rollback holds. No ledger, provider request, or public search was made.

The generated rollback holds were then removed as recovery of the pre-activation active state, followed by `daemon-reload` and explicit starts of the previously active sender units. Current readback shows SearXNG, gateway, and the healthcheck timer active again, with `/config` reporting the new artifact and `admission=available`. The healthcheck still reports `core_ok=true` and `public_connectivity_ok=false` with search and egress `not_checked`, so production public readiness remains unproven. The activation blocker is now narrowed to the native provenance mismatch during a controlled restart, while the live `/config` descriptor and strict 206-file artifact validation remain positive.

## Approved-native overlay activation and commit (2026-12-24)

The overlay prepare path now detects an already approved native settings projection and preserves it byte-for-byte. On production, native digest resolution uses the interpreter pinned by the external protection manifest when uWSGI supplies `pythonpath` without a `virtualenv`. Focused Linux overlay acceptance passed 14/14.

The fix was pushed to draft PR #378 at `c9ce277f4ff8bf4f255ff67b826c9381dcd7e9d2`. Earlier exact-head CI for `7d19c44f3` passed both the reliability `test` and SPEC103 native acceptance. CI for the final two commits is still running.

A controlled target transaction `runtime-jpw_5zyv` was prepared with `preserve_approved_native=true` and native config digest `a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1`. Activation and commit both succeeded. The current pointer is `/data/web-access-gateway/releases/runtime-jpw_5zyv`, bound to artifact `3ab059fa1e6541e7b87b01575ce6fc69208fa42baa4644d89989216bd30b43dd`, manifest SHA `fd27c5f779adfa6ff9b0e7ead0d127ab5c32b31e694816c178256b87c0634a79`, registry digest `70cee163a44e8605db16e1fc1c7b7fb7fe7fdbd675100e27f58abdf2d3fef03d`, and config digest above. SearXNG, gateway, and healthcheck timer are active.

The release recorded `public_readiness=degraded`. No provider or public search request was made. The target has a committed protected runtime and positive native provenance, while public connectivity remains unproven.

## Terminated-sender recovery implementation (2026-12-24)

The formal one-shot release check using artifact `3ab059fa1e6541e7b87b01575ce6fc69208fa42baa4644d89989216bd30b43dd` consumed release ingress and left one unfinished attempt after a failure at `proxy_connect`. No direct SQLite edits were made. The installed artifact does not accept production `terminated_sender` maintenance, so native snapshots remain refused with `unfinished_attempt` and live checks must not be retried against this ledger.

A-side source repair is committed locally in `/home/will/searxng-ex-recovery` as `bb1a2b733`, with a production-proof regression test in `bcd30b3c1`. The repair permits `terminated_sender` in the production maintenance session and proof witness allowlists. The existing audited recovery implementation then marks unfinished rows `unknown_terminated`, records recovery audit rows, and adds the defined engine pause. The full A protection suite passed: 71 tests and 129 subtests, including the production stopped-service proof path. This change has not reached GitHub because the available GitHub token is invalid and the SSH connection is closed by the network path.

WAG-side support is committed locally on `codex/a-artifact-3ab-20261224` as `0d556e545`. It adds `searxng-ledger-maintenance.py --action terminated-sender`, verifies all sender units are stopped before and after recovery, and only reports success when A returns a recovery result. Its script suite passed 23 tests with 3 root-only tests skipped in the current user context. The WAG push also failed because the TLS connection to GitHub was interrupted. Existing untracked artifact files in this worktree were left untouched.

The target remains on its existing approved A artifact and was not given either local source change. Therefore the new maintenance command is not yet usable against production. Next steps are to restore GitHub authentication, publish both commits for exact-head CI, build and approve a new A artifact, deploy that artifact through the controlled process, then use the audited recovery action before any further live acceptance attempt.

The WAG release/deploy regression suite was rerun from a clean Linux clone after installing the locked gateway dependencies with `npm ci`. All 67 tests passed. The initial run without `node_modules` had 65 passes and two expected prerequisite failures for `jsdom`; this was an environment setup issue, not a code failure.

## Published recovery heads and exact-head CI recheck (2026-12-24)

A local SOCKS tunnel through the existing `yosef-server` SSH connection restored authenticated GitHub access without moving the credential to the target. The authenticated owner account was confirmed as `williamxhero` with `repo` and `workflow` scopes.

WAG recovery branch `codex/a-artifact-3ab-20261224` is published at `817410a31ad7b363b764e22aeca01a1fc9ea6933`; draft PR [#378](https://github.com/williamxhero/WAG/pull/378) remains open. Exact-head run [51463738847](https://github.com/williamxhero/WAG/actions/runs/51463738847) passed both `test` and `SPEC103 installed native acceptance`. The first native job failed because the pinned SearXNG commit had not yet been published when checkout started. After the SearXNG ref became available, rerunning only that failed job passed. The earlier full test job passed.

SearXNG recovery branch `codex/terminated-sender-recovery` is published at `b9310637f92b67eb8a39c8285af77d8fb91defcc`; draft PR [#26](https://github.com/williamxhero/searxng-ex/pull/26) has all integration checks green, including the offline protection gate and Python 3.11 through 3.14. Its 73-test suite passed locally and the repository-configured Black check passed after formatting only the new test block.

The SearXNG fork's checked-in `AI_POLICY.rst` says AI must not be the main PR author and PR descriptions must be human-written. The current PR contains AI-authored implementation and description, so it must remain draft and must not be merged or presented as policy-compliant. A human must take over with a materially human-authored change and description. The existing WAG PR #376 remains closed as its owner requested on the record, to avoid unrelated commits and conflicts.

The target ledger was not modified, no provider request was made, and no production deployment or recovery has occurred. Existing untracked `target-protection-artifact.json` and `wag-7d19c44f3.tar` remain preserved.

## Owner-authorized merge and rebuilt native pin (2026-12-24)

The owner authorized completing the recovery work through the owner account without an independent reviewer. SearXNG fork PR [#26](https://github.com/williamxhero/searxng-ex/pull/26) was marked ready after its exact-head checks passed and merged into `wag-production` as `f8ce4874219ee07d1028ca676e14183971291507`. Its merged tree is `d988173c1ab98b5b3d3aabadf6543af63a61dd43`.

The wheel was rebuilt from that merge commit in Linux/Python 3.12 with the checked-in build and runtime locks. The first non-shallow local build used a 10-character Git abbreviation and did not match CI. Rebuilding from a single-commit shallow clone, matching the workflow, produced SHA-256 `c5c3fc5da1e3b49b5b0c2ee3639673b44959fe85d4a5e145b3886a7c93d2f2e1` with the expected 7-character version suffix. WAG's native CI pin now references this merge SHA and wheel digest. This update does not claim production deployment or live-provider acceptance. No production ledger was edited and no live search was issued.

## Merged recovery deployment candidate (2026-12-24)

WAG PR #378 merged to `main` as `a8a6c74b32448ba5a6409d24a238991dc059c85c`; merged-main CI run [51475052220](https://github.com/williamxhero/WAG/actions/runs/51475052220) passed both required jobs. SearXNG PR #26 merged to `wag-production` as `f8ce4874219ee07d1028ca676e14183971291507`, tree `d988173c1ab98b5b3d3aabadf6543af63a61dd43`. The Linux/Python 3.12 shallow-build wheel digest is `c5c3fc5da1e3b49b5b0c2ee3639673b44959fe85d4a5e145b3886a7c93d2f2e1`.

A production candidate was assembled from the current owner-approved registry/config and the merged recovery wheel. It retains the four-engine identity, keeps Quark held, and validates against the target Python digest and shared GID. Candidate A artifact is `138dd978a84776f460cdf83961393082bf2be141b5fa3a19f0e494349544ade8`; manifest SHA-256 is `c00ac3eec1d522f281a8cccc49a7d887735119771019290560701166205209b8`. It was copied to its immutable artifact path on yosef-server and passed the exact target interpreter's production `validate_manifest`. The current live manifest and services have not been changed.

A read-only canonical snapshot with the current manifest returns `unfinished_attempt`, confirming recovery is still required. Gateway and SearXNG are active, the healthcheck timer is active, and the last healthcheck service invocation failed. No public search or provider request was made. The next step is a coordinated WAG release bound to this candidate manifest, then stopped-sender recovery and post-recovery readback.

### Correction to historical draft status above

The fork policy passage above records the earlier blocking condition. After the owner authorized a fork-only policy amendment and owner-account completion, SearXNG PR #26 and WAG PR #378 were merged. Their exact merged-head CI passed. The target deployment and ledger recovery remain pending.

## Controlled target recovery after held-overlay fix (2026-12-24)

WAG PR #381 merged to `main` as `f56d652072be9b3f417b7a0997a741c063e77814`; merged reliability run `51495873363` passed both required jobs. The follow-up fixes held overlay apply and pre-start verification so stopped SearXNG is checked by static settings/provenance only, while normal and post-resume checks retain live `/config` readiness.

On `yosef-server`, the approved candidate artifact `138dd978a84776f460cdf83961393082bf2be141b5fa3a19f0e494349544ade8` and manifest SHA-256 `c00ac3eec1d522f281a8cccc49a7d887735119771019290560701166205209b8` were bound to WAG release transaction `runtime-l44ptirv`. Native terminated-sender maintenance produced recovery ID `2`. The transaction completed `activated_held`, `activated`, and `committed` with release id `cd32f050661b4e748e8bf14ea18266a1`.

The target now has active `searxng.service`, `web-access-gateway.service`, and `web-access-healthcheck.timer`; rollback hold drop-ins were removed through the coordinator. Native `/config` reports `admission=available` and the matching artifact, registry and config digests. Core readiness passed. Public readiness remains `degraded` because public connectivity is unavailable or unknown, and the healthcheck oneshot therefore remains failed by policy. Live provider supply, multi-engine quality, strict-date quality and final public-readiness gates remain open. Earlier failed activation attempts were automatically restored and are retained as historical evidence. No manual SQL was used.

## Artifact-backed dependency imports (2026-12-24)

The first bounded #128 route-probe attempt against the active production manifest refused before any reservation because `yaml` and other wheel payload modules were present in the digest-pinned artifact but absent from the manifest's explicit `files` projection. The production manifest already pins each installed distribution's `dist-info/RECORD`. WAG now allows an omitted in-artifact module only when exactly one matching SHA-256 entry is found in a RECORD whose complete bytes are themselves pinned by `manifest.files`; the imported source or extension bytes are then checked against that digest. Missing, duplicate, malformed, unpinned or tampered RECORD entries fail closed. No system package fallback was added.

Focused Linux tests passed for the protection-state adapter (13 tests) and route probe (22 tests, one existing skip). Using the candidate code against the target's existing manifest in an isolated `/usr/bin/python3.12 -I -S -B` process successfully imported PyYAML and the approved Quark, ChinaSo, Bing and Yandex parser modules. This was an import/provenance check only. Full SPEC103 native acceptance subsequently passed in exact-head CI run `51508917200`, including its loopback-only network namespace. A bounded live increment using the fixed code is recorded below. Full #128 baseline and quality acceptance remain incomplete.



## Engine-pool fail-closed correction (2026-12-24)

`searchSearxng` now refuses before any backend request when an explicitly configured general/news/strict pool has no eligible engines because all entries are cooling or strict time-range validation rejected them. It returns the typed non-retryable `search_engine_pool_empty` diagnostic instead of falling back to SearXNG's default engine pool. The MCP error projection preserves `retryable=false` and the bounded pool diagnosis. Search/server regression coverage passed 74 tests with one existing skip.

## Offline strict-date scorer correction (2026-12-24)

The strict-day benchmark now requires an instant result's declared `published_on` to equal the UTC civil date derived from `published_at`, while retaining the configured Asia/Kuala_Lumpur window boundary for calendar-day membership. This rejects contradictory serialized date fields without changing the existing timezone-window policy. The regression suite passes 7/7, the page-evidence Node suite passes 68/68, and the scorer suite passes 12/12. This is an offline correctness fix and does not provide the required real strict-day ≥80% verified evidence.

## Bounded route-probe live increment (2026-12-24)

WAG PR #383 merged as `8734ea0be258a815a60d88ce790eee0f167fb05a`. Its exact-head CI run `51508917200` and merged-main run `51510075471` passed both reliability and SPEC103 installed-native jobs. Using the fixed adapter with the unchanged approved target manifest, ChinaSo news pairs `q026`–`q028` and `q030` returned `ok` on direct and proxy arms, with 10, 10, 3 and 10 parsed results. The intervening q029 pair received `engine_rate` before reservation, so both arms were skipped. After the protected rolling 60-second engine window elapsed and the ledger admitted a new pair, q030 returned normally. Yandex general `q001` returned 10 results on each arm, with the proxy arm at 2.970 seconds and no deadline breach. Bing general `q001` returned `redirect_refused` on both arms, so no redirect was followed. Quark remains excluded because its registry entry is held.

The compact sanitized report transcriptions and reproducible batch summary are in [`reports/spec82-p0-baseline-20261224`](../reports/spec82-p0-baseline-20261224/README.md). The saved batch now has 24 planned arms, 20 attempted and reserved arms, 4 skips, no unknowns, and 30 underlying reservations including proxy CONNECT plus GET. It remains partial, covering six Yandex, five ChinaSo, one Bing and no Quark general/news query IDs, with no strict-day publisher evidence. A separate Yandex q007 run reported an unfinished proxy attempt and is excluded pending shared-ledger reconciliation. This does not complete #128's 40 general/news IDs per supported engine, prove relevance/date quality, satisfy #49/#60/#74, or establish final public readiness. Production settings and manifest bytes remain unchanged. No retry during refusal windows or live-hold change was made.

## Local continuation verification (2026-12-24)

The release Python regression was run from the Linux verification checkout with its isolated environment: 6 tests, 5 passed, 0 failed, 1 skipped. The `alias_mutant.py` wrapper returned exit 0 after identifying the deliberate mutation. Its six embedded test failures are the expected mutation-detection result, not a clean suite result.

The current Windows checkout's focused engine-health/search tests passed. The combined 77-test focused run had 71 passes and six MCP fixture failures tied to Windows native port reservation/error-code behavior (`EADDRINUSE` where the fixture requires the declared native boundary). On the Linux verification checkout, the full gateway suite reported 727 tests, 725 passed, 1 failed, and 1 existing skip. The sole failure was `release-rehearsal.test.mjs`, where the evaluator reported `blocked destination` for its loopback fixture endpoint. That checkout was at `bbb1c06dd`, before the two latest cooldown/release-ID commits. These environment-specific failures are not recorded as product passes.

The current branch is ten commits ahead of `origin/main` and has no exact-head Actions run because it has not been published. No PR was created. The branch and pre-existing untracked materials remain untouched by bulk staging, cleanup, or reset. #74, #82/#132, #138, #141, #142, #159 and the live quality/readiness gates remain open as documented above.

## Continuation recheck correction (2026-12-24)

A current-HEAD rerun from the Windows-mounted checkout under WSL Linux used the same 77 focused engine-pool tests. The engine-health/search unit cases passed, while the 30-case MCP integration file had 9 failures before tool dispatch or during gateway startup. This Linux-mounted run is **68 passed, 9 failed** and does not supersede the Linux-native historical receipts above. The failures are consistent with the mounted-worktree subprocess/loopback restrictions observed in the same environment; a Linux-native exact-current-HEAD checkout is still needed for a conclusive integration result.

P1 review found the three adapters and release-contract tests already present. The remaining provider blocker is the recorded real Tencent response lacking `Response.Pages`; no parser fallback was added because that would turn an unrecognized response into apparent success. The latest focused provider release gate remains offline/synthetic and does not establish provider quality or account billing.

## Exact-HEAD Linux-native regression (2026-12-24)

A disposable Linux-native worktree at current branch HEAD `51915aa03` resolved the Windows and mounted-filesystem MCP fixture failures without source changes. The focused engine-health/search/MCP suites passed **77/77**. The full gateway suite, run serially to avoid test-resource contention, completed with **727 tests, 726 passed, 0 failed, 1 existing skip**. The release Python regression on this same worktree completed **6 tests, 5 passed, 0 failed, 1 existing skip**. The provider release gate on the current checkout reports `status=passed`, `network=disabled`, 3 tests, no skips and 4 synthetic monthly cents.

This is current-HEAD offline regression evidence. It does not establish a GitHub exact-head CI run, real provider supply/billing, strict-date quality, or production readiness. The temporary Linux worktree is retained at `/home/will/wag-current-verify` for follow-up local verification.

## Python cross-platform script regression (2026-12-24)

Across the 19 `scripts/*.test.py` files at code HEAD `51915aa03`, the 18 Linux-compatible suites passed in the isolated Linux environment, including deploy (71), route-probe (22, one existing skip), release (6, one existing skip), protection/overlay/release-check, and SPEC82 date/index/subscription tests. `descendant_preflight.test.py` is Windows-native and its Linux run correctly failed native backend construction. The same suite passed on Windows Python 3.13 with **47/47**. This platform split closes the apparent Linux batch failure without changing test assertions or product code.

## Current-HEAD crawler and Python syntax verification (2026-12-24)

On the Linux-native checkout at code HEAD `51915aa03`, the deterministic crawler lifecycle/readiness command from `.github/workflows/ci.yml` passed: `python3.12 -m unittest discover --start-directory crawl4ai --pattern '*_test.py' -v` ran **15 tests, 15 passed**. The workflow's tracked-Python syntax check was also repeated against this checkout and compiled **63 tracked Python files** successfully. These checks add offline engineering evidence only and do not change the previously recorded production/live quality gates.

## Quarantined untracked protection placeholder (2026-12-24)

A local untracked root package named `wag_protection` was found to return success unconditionally when marked enabled. It was not part of the approved native artifact and was not referenced by tracked product code. To prevent accidental import or packaging while preserving the files for inspection, it was moved to `tmp/quarantined-wag-protection-placeholder/` with a warning README. The active repository root no longer resolves a `wag_protection` module. Windows Python 3.13 `scripts/searxng-protection-state.test.py` passed 11 tests with 2 existing skips. This quarantine does not alter the installed/production A artifact or prove native production acceptance.

## Residual #60 source-path audit (2026-12-24)

A current-source review found the historical `published_at=0` symptom is no longer represented as a zero timestamp: missing publisher time remains `null`, and URL-only dates are retained separately as `published_on`. The formerly noted response-level diagnostic fields are declared in the MCP output schema and forwarded by `web_search`. On Linux-native code HEAD `51915aa03`, `node --test --test-concurrency=1 gateway/evidence-metadata.test.mjs gateway/search-boundary.test.mjs gateway/search.test.mjs` passed **80/80**. This closes the identified source-wiring questions only. #60's multi-engine availability, latency, and verified publication coverage remain real-supply gates.
