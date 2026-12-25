# Protected sender recovery and follow-up sample

- Date: 2026-12-25 UTC
- Approved native artifact: `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`
- Native manifest SHA-256: `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`
- Recovery: `terminated_sender`, recovery ID `6`, one terminated unfinished dispatch
- Post-recovery admission: `available`
- Sender state: WAG, SearXNG, Crawl4AI, Playwright, egress proxy and WAG health/cleanup timers restarted after recovery
- Post-restart readiness: `core_ok=true`, public connectivity `degraded`; SearXNG search and egress evidence remain `not_checked`

The first active gateway capture (`general-zh-01`) returned a typed protection refusal with `blocked_reason=unfinished_attempt`. Its receipt remained in the private server directory. No query was retried. The authorized native terminated-sender maintenance command recorded the interrupted dispatch as unknown and returned recovery ID 6.

A separate capture using the next frozen non-historical query (`general-zh-02`) returned a typed partial refusal. Bing was refused with `cooldown` and reserved zero requests. Yandex recorded one connection attempt, one HTTP attempt, two ledger reservations, and `runtime_error`. The capture wrote `pending-or-stopped.json` and was not retried.

These results are active WAG gateway evidence. They do not establish successful search supply, strict-day compliance, publisher-page verification, or SPEC82 P0 quality. The protected engine cooldown remains in force. No ledger file or row was edited directly.

## Restart and read-only admission follow-up

After the owner authorized a restart, the target's WAG and SearXNG units were active while the egress proxy, Crawl4AI, Playwright, and WAG healthcheck timer were inactive. The committed startup order was applied to SearXNG, egress proxy, Crawl4AI, Playwright, and WAG. The WAG healthcheck and artifact-cleanup timers were started. All seven units reported active afterward.

The installed `healthcheck.sh --core-only` exited successfully. Process, gateway, Crawl4AI, and Playwright checks passed, and the readiness response reported `core_ok=true`. It reported public connectivity as degraded and kept SearXNG search and egress evidence `not_checked`.

A single read-only native `check-admission` initially returned `provenance_error` because the command paired `/data/web-access-gateway/config/searxng/protection-artifact.json` with the SHA-256 belonging to `/data/searxng/config/protection-artifact.json`. The WAG-side file hashes to `fd27c5f779adfa6ff9b0e7ead0d127ab5c32b31e694816c178256b87c0634a79`; the SearXNG-side file hashes to `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`.

The command was rerun read-only with the SearXNG-side path and matching digest. It returned `admission=available` with artifact `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`, config `a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1`, and registry `70cee163a44e8605db16e1fc1c7b7fb7fe7fdbd675100e27f58abdf2d3fef03d`. A subsequent read-only `snapshot` validated the same descriptor but returned no `public_snapshot`, leaving public evidence unknown. No sender query, retry, ledger mutation, or settings change followed. Live sampling remains stopped while public evidence is unknown.

## Installed source comparison on 2026-12-25 UTC

The active manifest identifies fork commit `d3b52a0d4d80b81e9545dcafc8e4a1c0c381d6d6`, which WAG pinned at `3f0868ca4970e8bece7340f4bc4a5ac3b87345c8`. The later CI pin at WAG `eacb29d76` covers the staged candidate described below. For each file below, the installed bytes, manifest entry and GitHub contents at that commit produced the same SHA-256.

| File | SHA-256 |
| --- | --- |
| `wag_protection/ledger.py` | `d172e4cff7de78110ef15175d28574a60b125b2ae13aaad6e823ee46fc815934` |
| `searx/network/protected.py` | `25ffcbed37c6f94a5e3e8cdf2eee061fe9ef61f5be2962db862a4a13d23d2466` |
| `searx/search/processors/online.py` | `3a9b135c25e6fd445454ee6ca945fefe0e55a3277d485d0a2bd2fda57b4e2d8a` |

In this revision, `_execute_engine` in `ledger.py` maps a caught `ProtectionError('capability_refused')` to `runtime_error`. Multiple checks can emit that refusal. The retained Yandex outcome cannot identify the exact check. The comparison covers these three files only. All seven units were active on recheck and core-only health still reported both public checks as `not_checked`. No search was sent.

### Interpreting the missing snapshot

The [installed revision's public_snapshot](https://github.com/williamxhero/searxng-ex/blob/d3b52a0d4d80b81e9545dcafc8e4a1c0c381d6d6/wag_protection/ledger.py) selects the newest claim for the artifact and configuration. It checks the evidence ID against that row. It receives no WAG transaction ID. A missing row, incomplete claim, unused ingress, different boot, missing evidence or age outside 0 through 60 seconds can all yield `evidence_unknown`. The [adapter](../../scripts/searxng-protection-state.py) then omits `public_snapshot`. The saved descriptor alone cannot distinguish those cases or establish an interrupted dispatch.

[Release replay](../../gateway/release-search-evidence.mjs) separately requires the requested release ID to match the transaction, snapshot and saved evidence. The [one-shot checker](../../scripts/searxng-release-check.py) requires an activated pending transaction. The committed transaction cannot be used to refresh the record. No new claim or recovery follows from this source review.

## Native proxy regression and merged fork build

On the installed revision's source (`d3b52a0d`), a loopback Bing fixture using native search and a CONNECT proxy reproduced `runtime_error` after two reservations, one connection and one HTTP attempt. The dispatch observer rejected the second accounting notification from the bound event-loop task after the origin reservation committed. The fixture exercises the shared transport. It does not identify the exact exception in the historical live Yandex request.

[Downstream PR #28](https://github.com/williamxhero/searxng-ex/pull/28) permits that notification only for the active dispatch's own bound task. Completion publication remains worker-only. The regression verifies both completed rows, one connection and two HTTP attempts. A separate test rejects a child task and a foreign thread. The [merged protection job](https://github.com/williamxhero/searxng-ex/actions/runs/51764092688/job/160025825240) recorded 216 tests, two native positive headers and zero unexpected skips.

- Fork commit `ec767dc167b41c5a336c746896ce051b28c8c242`
- Source tree `11fec7f0c10e9f27663405eb4a52820e119f6c96`
- CI wheel SHA-256 `c2b4cb51dad64a658999bafebba4271af3f441bd7908da9bdaa3ea770ab36d88`

WAG head `66cf43a31` passed [installed and main CI](https://github.com/williamxhero/WAG/actions/runs/51764453375) and [RSSHub offline](https://github.com/williamxhero/WAG/actions/runs/51764453337) with this build.

## Self-contained launchers

[Downstream PR #29](https://github.com/williamxhero/searxng-ex/pull/29) passed [six candidate checks](https://github.com/williamxhero/searxng-ex/actions/runs/51765376535). Its merged tree matches the candidate. The new CI pin uses merged commit `2cb32065262d6dbbe32ac93ef7195842abcc8bb5`, tree `b1e733efb472d3fa07cce2b54b77b82c595f926b`, wheel SHA-256 `6bb22beb051e83a01beef7fd309bfdcfa0349586318b0cc6efe52f9d82371822`.

Two fresh Linux staging directories produced the same artifact `34d3d6397b030ce722ed4712f36a260f14ff696213d4ccebfd97b8a30e40dedd` and projected target manifest SHA-256 `a51dcea41dfa78eb234601d0a4f54c1dbd213bd05b95a321acd0ac670cca0a79`. The local manifests differ in absolute module root. The gateway import policy loaded httpx using pinned RECORD evidence. Removing one launcher from the approved inventory caused validation to fail even after recomputing the projection.

The projected artifact was copied to that digest path on the target and its manifest installed read-only at the artifact root. The manifest SHA matched the projection. WAG UID 1000 and SearXNG UID 999 each validated it successfully. The read-only `check-admission` command returned `available` for the candidate manifest. A separate isolated native SearXNG load using the existing settings also verified the manifest and recomputed the same config digest. The active overlay, gateway environment, and running services still point to the prior approved artifact.

## Embedded uWSGI check

The candidate was also started as a separate uWSGI process under the SearXNG account in an isolated network namespace. It loaded the candidate `site-packages` path and a temporary copy of the current SearXNG settings with only the artifact-manifest path changed to the candidate manifest. Embedded Python reported 3.12.3, the local `/healthz` returned HTTP 200, and the process and temporary settings were removed after the check. The five production service states remained active. No provider or external network request was possible in the isolated namespace. The installed uWSGI service configuration and active settings remain unchanged.

Run from WAG with an independently reviewed baseline directory, the pinned wheel and a new output path. The builder only reads the baseline manifest and its named dependency wheels.

```sh
/usr/bin/python3.12 -I -S -B scripts/spec103-stage-bundle.py "$baseline" \
  0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65 \
  config/searxng/native-ci-artifact.json "$wheel" "$output"
/usr/bin/python3.12 -I -S -B scripts/spec103-stage-bundle-check.py "$output"
```

The production overlay still points to the earlier approved artifact. The projected manifest requires independent validation at its destination. No live request, registry amendment, deployment or production acceptance is implied by these offline results.

## Coordinated rotation checks

For WAG `e0bb528de83a4a7c5f4680cecb86c190bdca5c50`, the [installed native job](https://github.com/williamxhero/WAG/actions/runs/51784270233/job/160090644336) and [RSSHub offline job](https://github.com/williamxhero/WAG/actions/runs/51784270228/job/160090644315) passed. Local Linux tests passed 77 deploy and 18 overlay cases. Eight release cases passed with one opt-in browser case skipped. The local Node run had 837 passes, one skip and two missing browser fixture dependencies. All ten proxy pinning cases passed on rerun with locked Playwright and crawler API dependencies.

Two subsequent Linux CLI tests covered cancellation before activation, admission refusal with the previous descriptor still visible, successful rotation, commit and held restore. Both passed. These checks use disposable service fixtures. They do not establish the production status of the candidate.

The target still reported committed transaction `runtime-g0mo4rjp` and five running services. The full healthcheck unit was failed. A new core-only check passed with HTTP 503 on readiness, both public checks unknown and no public query. The stopped samples remain excluded from acceptance.
