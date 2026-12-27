# WAG operator handoff — current owner-account reconciliation (2026-12-25)

This section is the current handoff for the active delivery goal. The historical 2026-11-19 snapshot follows unchanged below for provenance.

### Merged native claim-inspection candidate — 2026-12-27

SearXNG fork PR #30 merged into `wag-production` at `3129c0f5965034145369dec3962cbd93e5ad9ccf`, tree `6a10033cca8301b0f01d8b2848ee5abfc3714ae2`. Exact merged-head Integration run [52128416556](https://github.com/williamxhero/searxng-ex/actions/runs/52128416556) passed all six jobs, including offline protection and Python 3.11–3.14.

The merged source was built in an isolated Linux/Python 3.12.3 environment with the pinned dependency lock `b8becf59015b5e464f75cad0aa86da9a8c20dae07b3e91ec04b0914932bc9541`. For WAG native CI's `williamxhero/searxng` wheel-code identity, two independent shallow-clone builds produced SHA-256 `16c54c287af511c1ff74f7ace72f9fab00a4b9c6f0982a9a2c6360b23b143517`. For claim CI's `williamxhero/searxng-ex` identity, the wheel SHA-256 is `56c642f108d66cf662c1a07e2129a3b2eb19437ac1914fac2267b041f83a94ba`. The native wheel was installed in the isolated runtime and exported `Store.reconcile_release_claim` and `ReleaseClaimInspection` under Python 3.12.3.

The native and claim CI pin files now bind these wheels to the merged fork commit/tree. `scripts/spec103-wheel.test.py` passed 11 tests with one existing skip. This is a build candidate only. It has not been installed into the production artifact store, accepted as a new production A artifact, or bound to the live manifest. WAG CI run [52130091948](https://github.com/williamxhero/WAG/actions/runs/52130091948) correctly rejected the first local wheel hashes. The initial local clone retained extra Git objects and generated a 9-character abbreviated version, while Actions used its `fetch-depth=1` checkout and generated 7 characters. Rebuilding in an exact shallow clone produced the corrected native and claim hashes above. The native wheel passed `scripts/spec103-wheel.py` verification over 614 installed files and exposes the reconciliation method. Corrected WAG pins are pending a new exact-head run.
## Current local continuation evidence — 2026-12-27

### Exact-head CI completion — current PR head

PR #385 head `50631bc8fd47251769144b7ee83f918382b630d5` completed WAG
reliability run [51994452298](https://github.com/williamxhero/WAG/actions/runs/51994452298)
successfully. The full test job and both SPEC103 installed-native and read-only
claim-candidate jobs passed. RSSHub offline deployment run
[51994452344](https://github.com/williamxhero/WAG/actions/runs/51994452344)
also passed. GitHub reports the PR open, draft, and merge state `CLEAN` at this
head. These are exact-head engineering receipts only. They do not provide the
target's missing `public_snapshot`, reconcile stopped capture batches, or meet
live supply, date-quality, production migration, or owner-acceptance gates. No
target deployment or provider request followed these CI runs.

The current local working-tree versions of the three startup-sensitive test
files also passed 11 selected bootstrap, authenticated-token, strict local
search, and one-shot release-transaction cases under WSL. An earlier long local
serial run had started before these test-file edits were loaded and reported
startup timeouts. Its aggregate is not a result for the current working-tree
versions. The exact-head CI test job above remains the full-suite receipt.

The current WSL working tree also passed the full serial gateway suite with
827 tests, 826 passed, 0 failed, and 1 existing skip. The 22 Linux-compatible
`scripts/*.test.py` suites passed 464 tests. WAG119 passed 43, the crawler
lifecycle suite passed 15, and `release.test.py` passed 9 with 1 environment
skip. Across these runs, 531 tests ran, 526 passed, 0 failed, and 5 environment
skips were recorded. The
Windows-native descendant preflight suite passed 47/47 under Python 3.13. The
tracked shell, JavaScript, and 79 Python syntax checks passed. The alias-mutant
wrapper returned success after detecting its deliberate mutation, including
the six expected embedded failures. The provider release gate passed offline
with network disabled. These local results do not establish production
readiness or live quality acceptance.

The SPEC82 baseline scorer failure was caused by Windows `core.autocrlf=true`
rewriting the byte-hashed 2026-12-25 JSON reports as CRLF. `.gitattributes`
now pins that evidence directory to LF. Re-reading the committed report bytes
restored the recorded SHA-256 and the scorer suite passed 17/17. No report
contents or production configuration were changed.

### Exact-head CI completion — 2026-12-27

PR #385 head `a13b4396887fd7c56f253b1e31799c69d3072b2d` completed reliability
run [51988429527](https://github.com/williamxhero/WAG/actions/runs/51988429527)
successfully on attempt 3. The full `test`, SPEC103 installed-native
acceptance, and SPEC103 read-only claim-candidate jobs passed. RSSHub offline
deployment run [51988429510](https://github.com/williamxhero/WAG/actions/runs/51988429510)
also passed. GitHub reports the PR open, draft, and merge state `CLEAN` at this
head. These are exact-head engineering receipts. They do not supply the
target's missing `public_snapshot`, reconcile stopped capture batches, satisfy
live supply or date-quality gates, or establish production migration and owner
acceptance. No target deployment or provider request followed this CI run.

### Read-only target recheck — 2026-12-27

The target still reports `runtime-uy8w6ndi` in `.release-current`, with no
`.release-pending`. SearXNG, WAG, egress proxy, Crawl4AI, Playwright, and both
timers report active; `web-access-healthcheck.service` reports failed.

Using the deployed Python 3.12 CLI and the SearXNG-side manifest with its
matching SHA-256 `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`,
read-only `check-admission` returned `available` for artifact
`ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`, config
`a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1`, and
registry `70cee163a44e8605db16e1fc1c7b7fb7fe7fdbd675100e27f58abdf2d3fef03d`.
The immediately following read-only `snapshot` returned the same descriptor but
omitted `public_snapshot`. The deployed CLI advertises only `snapshot`,
`check-admission`, and `consume-release-ingress`; it does not include the
branch's `reconcile-release-claim` command. No release claim, recovery, ledger
write, provider request, or service action was performed. The stopped capture
batches remain unreconciled and live sampling remains stopped.

The installed helper SHA-256 is
`b2866bb5f90f5b569d791340098cee9bcba8d8617435769f35aee5d92de2a08a`; it differs
from the local branch helper. Exact-head engineering receipts for PR #385 at
`cc7a059c23a6ff2d3edbf1613b3b5e40a9aff508` remain green, but that branch has not
been deployed to the target.

### Exact-head CI completion — 2026-12-26 16:38 UTC

PR #385 exact head `7762549c1cdaacf2a9661b135299fa89a78c48e1` completed
WAG reliability run [51974956830](https://github.com/williamxhero/WAG/actions/runs/51974956830)
successfully. The full `test`, SPEC103 installed-native acceptance, and
SPEC103 read-only claim-candidate jobs passed. RSSHub offline deployment run
[51974956809](https://github.com/williamxhero/WAG/actions/runs/51974956809)
also passed. GitHub reports the PR open, draft, and merge state `CLEAN` at this
head. These exact-head engineering results do not satisfy the missing target
`public_snapshot`, protected recovery reconciliation, stopped capture-batch
review, live supply/date/quality gates, production migration, or owner
acceptance. No production request or state change followed the CI completion.

### Installed target adapter capability gap

The target's current snapshot command, invoked with the approved Python 3.12
interpreter and matching manifest digest, validates the descriptor but returns
no `public_snapshot`. A read-only attempt to inspect release
`a34d9d189f0c4dfcbc3671739d36b0eb` with `reconcile-release-claim` was rejected
by argument parsing. The installed CLI advertises only `snapshot`,
`check-admission`, and `consume-release-ingress`; it does not contain the
read-only reconciliation command present in this WAG branch. The rejection
occurred before opening the ledger. No state changed. Do not infer the claim's
cause from the absent snapshot, and do not retry its search. The updated adapter
must pass the approved release and deployment gates before any target rollout.

### Follow-up exact-head CI and target recheck — 2026-12-26

PR #385 head `43895eabea734ab562a6a6a7724672fca8c8bb33` completed
WAG reliability run [51970123405](https://github.com/williamxhero/WAG/actions/runs/51970123405)
successfully. The full `test`, SPEC103 installed-native acceptance, and read-only
claim-candidate jobs passed. RSSHub offline run
[51970123367](https://github.com/williamxhero/WAG/actions/runs/51970123367)
also passed. The PR remains draft.

At approximately 15:53 UTC, a read-only target recheck found the seven gateway,
SearXNG, crawler, browser, proxy and timer units active, with the healthcheck
oneshot failed. The installed native snapshot validated artifact
`ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c` and its
config and registry digests, but returned no `public_snapshot`. No search,
recovery, release claim or ledger write was performed. Live sampling remains
stopped while public evidence is unknown.

### Exact-head CI completion

PR #385 head `a6f3aa1678dbf60df776dbefbfb1384f645e47bb` completed
WAG reliability run [51968138155](https://github.com/williamxhero/WAG/actions/runs/51968138155)
successfully. The full `test`, SPEC103 installed-native acceptance, and read-only
claim-candidate jobs all passed. RSSHub offline deployment run
[51968138218](https://github.com/williamxhero/WAG/actions/runs/51968138218)
also passed. The PR merge state is clean and the PR remains draft. These exact-head
engineering checks do not resolve the missing production `public_snapshot`, stopped
sample batches, live supply and strict-date quality gates, or final owner acceptance.

### Additional evaluation work on PR #385

The [current-day plan](spec82-p0-threshold-calibration.md#单独测量当日严格日期查询)
adds 30 independent strict queries. Keep the original 150-query golden set and its 30 historical
replays separate. Synthetic regression covers all-attempt, nonempty and verified P95, failed calls,
wrong-day evaluations and stop-marker inspection. No live requests were made for this plan.
The production stop remains in force. Do not start another batch in a new directory or switch plans.

The date benchmark can pool reviewed snapshot batches before labeling. The simulated 200-page
exercise validates the scorer only. The RSSHub coverage report likewise describes missing samples,
and the provider ledger reconciliation still needs the actual monthly statement. None of these
offline results satisfies the live acceptance gates.

### Earlier checkpoints

The implementation head before this documentation update is commit 3123bfe2658b0e6669cb313c91971a063af61046. Since the prior handoff,
the RSSHub one-shot probe rejects disabled and proxy-only direct selections, the strict-day scorer rejects malformed
timestamps and excludes partial-protection responses from verified-query credit while retaining their non-verified
leaks, and the gateway scorer binds each capture set to one protection artifact, registry and config identity. The
P0 report parser rejects duplicate JSON fields and non-finite numbers. The persistent budget ledger now reserves
Tencent at the documented three-cent maximum by default, matching the production router. Focused offline suites passed
RSSHub 36/36, date benchmark 20/20, gateway benchmark 21/21, provider budget/month 27/27, and provider
adapter/contract/month/budget 52/52. The provider release gate passed under Node 24 with network disabled. Exact-head
RSSHub and WAG reliability CI both passed, including the installed-native SPEC103 acceptance.
These are engineering receipts only and do not close live supply, public snapshot, strict-day, migration or owner
acceptance gates.

Subsequent continuation commits aligned the provider release gate and persistent Tencent reservation with the
documented three-cent maximum, rejected ambiguous saved P0 JSON, hardened strict-day timestamp parsing, and kept
disabled or proxy-only RSSHub routes out of one-shot direct sampling. The focused offline receipts remain green for
the date benchmark (20/20), gateway benchmark (21/21), P0 scorer (15/15), and RSSHub suite (36/36 on Linux). The
Windows subscription run still has one environment failure because `openssl` is unavailable, and it does not
represent a product regression.

Code revision `c6d19329b` binds a native refusal to the request's release ID and one backend transaction. A pre-dispatch refusal has zero transactions and no native summary. Missing or contradictory dispatch evidence fails closed. The Linux MCP and replay suites passed 44/44 and the release-check suite passed 13/13 after the change. Production still runs `runtime-g0mo4rjp`. Its core-only check passed with HTTP 503 and both public dependencies unknown.

Before that fix, Linux revision `88c0c72f0` passed 841 of 842 gateway/proxy tests with one opt-in skip. The 22 Linux script suites passed 411 of 416 tests with five skips. The Windows-only descendant preflight was excluded. All 15 crawler tests passed.

The one-shot release client validates duplicate-free, typed MCP result envelopes before recording dispatch counts or running the optional egress check. It rejects boolean/float counts, inconsistent release or query identity, incomplete success payloads, and malformed refusal envelopes. The focused release-check suite passed 13/13, and the release-evidence suite passed 24/24. Python release and deploy regression passed 78/78 with the locked Node 24 runtime on a Linux-native checkout.

The fixed-path Linux-native gateway and proxy regression completed 842 tests with 841 passed, 1 existing opt-in skip, and no failures. The earlier full-run failure was caused by the test environment selecting system Node 18 and omitting the test Python shim. With the locked Node 24 and Python paths, the handshake-timeout and crawler proxy cases passed in the complete run. The focused release-evidence, engine-pool, server-search and outbound-protection suites passed 73/73, and the proxy suite passed 50/50 including real Playwright and crawler routing. These are offline engineering receipts only. No production service or ledger state was changed, and no provider request was made by the local validation.

The current Windows checkout also passed the open-ticket focused Node suite with Node 24.19.0. It completed 157 tests with 151 passed, 0 failed and 6 explicit environment skips across engine health, engine pools, strict time windows, evidence metadata, outbound protection, release replay and SPEC82 evidence/RRF. This remains offline engineering evidence and does not replace the missing production supply or public snapshot.

## Read-only release-claim reconciliation adapter — 2026-12-26

WAG commit `ad61fba42` adds the read-only `reconcile-release-claim` command to
`scripts/searxng-protection-state.py`. It validates the release identifier and
the native `ReleaseClaimInspection` shape, then returns only the claim state,
ingress flag, evidence state, boot binding and bounded age. The command opens
the native store read-only and never consumes ingress, writes the ledger,
admits a request or starts a sender. Older A artifacts without the canonical
method fail closed with `invalid_response`.

WAG [#385](https://github.com/williamxhero/WAG/pull/385) revision
`30c95cd828659db80ffcd45013731af897921e62` rejects contradictory claim fields.
Linux passed all 15 adapter tests. Windows passed 13 with two POSIX skips.
The Linux-only deployment suite failed when invoked on Windows, including missing
`fcntl` and incompatible shell paths. Use Linux CI for deployment results.

Downstream SearXNG PR [#30](https://github.com/williamxhero/searxng-ex/pull/30)
is at commit `c9975d73d8b430fa1a2df167d65486cf5747f18b`. Its integration
run [51859117837](https://github.com/williamxhero/searxng-ex/actions/runs/51859117837)
passed all six jobs. The separate [AI Policy workflow](https://github.com/williamxhero/searxng-ex/actions/runs/51859117787)
reported `startup_failure`. On Linux the isolated WAG CLI loaded this fork's
synthetic manifest and inspected an interrupted release. It returned `unknown`,
`ingress_used=true` and `evidence_state=absent`. The temporary ledger remained
byte-for-byte identical. The two historical production claims remain unresolved.
An absent public snapshot alone cannot identify the cause. Even a completed
release refusal becomes stale after the 60-second freshness window.

## Stopped gateway batches

On 2026-12-26, offline inspection on the target matched five live-mode stop
markers to their intent files, frozen plan and single-query receipts. The
receipt SHA-256 prefixes distinguish the two records for the same query.

| Query | Receipt prefix | Client ms | Result | Native summary |
| --- | --- | ---: | --- | --- |
| general-zh-01 | `46a78d20bf42` | 28 | connection | unavailable |
| general-zh-01 | `ce6c41ce8e64` | 3718 | refused | unfinished_attempt, deadline_exceeded |
| general-zh-02 | `865e2efe95f4` | 2032 | refused | partial, cooldown and runtime_error |
| general-zh-03 | `3440cee51d1c` | 19 | connection | unavailable |
| general-zh-04 | `b386a795c88d` | 1984 | refused | partial, cooldown and runtime_error |

All three native summaries matched artifact `ec7caa06…`, config `a3c74f67…`
and registry `70cee163…`. They reported one, two and two reservations respectively.
Connection failures have no reservation evidence. Keep both first-query records
separate. No successful supply was observed. These are capture receipts only.
They cannot resolve historical release claims or establish current ledger state.
All five markers remain in place. No request was replayed.

## Current production and delivery state — 2026-12-25

The latest controlled Yandex q002 direct/proxy parser probe used the `ec7caa...` artifact matching the active SearXNG artifact at collection time. Both arms returned 10 parsed results. This was an isolated parser probe, not an active WAG/SearXNG search, and is excluded from production supply and P0 quality scoring. It provides no publisher-page or strict-day evidence. The scorer correctly rejects combining q001 from a different artifact.

### Read-only target recheck — 2026-12-26

After the authorized restart, `searxng.service`, `web-access-gateway.service`, `web-access-egress-proxy.service`, `web-access-crawl4ai.service`, `web-access-playwright.service`, `web-access-healthcheck.timer`, and `web-access-artifact-cleanup.timer` all reported `active`. The core-only healthcheck returned HTTP 503 with `core_ok=true`; public connectivity remained false and both SearXNG search and egress stayed `not_checked` with `public_unknown=true`.

The native read-only admission check returned `available` for the active `ec7caa...` artifact and matching config and registry digests. A fresh read-only snapshot returned the same descriptor but no `public_snapshot`. Public ledger evidence therefore remains unknown. No provider query, retry, ledger mutation, or settings change was made. Live sampling remains stopped until a valid public snapshot is available through the existing guarded flow.

A bounded read-only aggregate of the canonical ledger found three release checks. One is complete and two are unknown with ingress consumed but no evidence. The native snapshot selects the newest claim, so those unknown rows correctly keep `public_snapshot` absent. No ledger row was edited or deleted.

After an authorized `terminated-sender` recovery returned recovery ID 6 for one unfinished dispatch, WAG, SearXNG, Crawl4AI, Playwright, the egress proxy and WAG health/cleanup timers were restarted through the committed startup order. Core readiness passed. Public connectivity remains degraded and SearXNG search/egress evidence remains `not_checked`. The first active gateway capture was refused as `unfinished_attempt` and was not retried. A later capture was partial: Bing was refused by cooldown with zero reservations; Yandex recorded one connection attempt, one HTTP attempt, two ledger reservations and `runtime_error`. That capture was retained as pending/stopped and was not retried. Full sanitized evidence is in [the recovery report](../reports/spec103-recovery-20261225/README.md).

A read-only native admission check using the SearXNG manifest path and matching manifest digest returned `admission=available` with the approved artifact, config and registry digests. A subsequent read-only snapshot returned the matching descriptor but no `public_snapshot`, so public ledger evidence remains unknown. No provider query, retry, ledger edit or settings change followed. Do not start live sampling while that evidence is unknown.

On 2026-12-25, the owner-account core-only healthcheck completed successfully. Process, gateway and Crawl4AI checks returned `ok=true`; Playwright returned its expected HTTP 400 MCP handshake; readiness reported `core_ok=true`. The response was HTTP 503 because `public_connectivity_ok=false`, with SearXNG search and egress both `not_checked` and `public_unknown=true`. This core-only check made no provider search and does not authorize live sampling.

A fresh read-only target recheck confirmed `.release-current` names `/data/web-access-gateway/releases/runtime-g0mo4rjp`. The SearXNG manifest, uWSGI configuration and settings hashes remain `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`, `370e30119fde2681db4febabc070c34fa519aad849d19964b99663bf51ac54c8` and `d0f3600faaf3822a39ddc54701d17d2ea88a2e25941d9de112426cb829051fa1`. SearXNG, WAG, Crawl4AI, Playwright and egress proxy were active; the healthcheck oneshot was failed and both healthcheck and artifact-cleanup timers were active. A new core-only check again returned `core_ok=true` and HTTP 503, with `public_connectivity_ok=false` and both public dependencies `not_checked`/`public_unknown`. No native ledger operation or search was made during this recheck.

### Controlled continuation after restart — 2026-12-26

The read-only admission check remained `available` for the same `ec7caa...` artifact and matching manifest, config and registry digests. The native snapshot initially had no `public_snapshot` and no release transaction was pending. Using a source tree reconstructed byte-for-byte from the committed runtime, the coordinator prepared and activated `runtime-uy8w6ndi` with release ID `a34d9d189f0c4dfcbc3671739d36b0eb`. It used the existing artifact `ec7caa...`, manifest SHA-256 `0888df9b...`, config digest `a3c74f67...` and registry digest `70cee163...`; no artifact or engine configuration changed. The one-shot release check recorded one backend transaction, but the gateway refused the fixed sample during an engine cooldown. The claim was complete as a partial refusal with `reason=operation_failed`, zero responsive engines and no quality evidence. The temporary matching public snapshot was read back, then the transaction was committed. `.release-pending` is absent and `.release-current` now names `runtime-uy8w6ndi`.

After that commit, one new frozen-plan gateway capture used `general-zh-03` with the default loopback endpoint. It failed in 19 ms before reaching the gateway because the service listens on `192.168.50.2:8930`; its private batch remains stopped with `pending-or-stopped.json`, and the query was not retried. A separate new capture used the documented `http://yosef-server:8930/mcp` override for `general-zh-04`. It reached the gateway and returned a typed partial protection refusal: Bing was in `cooldown` with zero reservations, while Yandex recorded one connection attempt, one HTTP attempt, two reservations and `runtime_error`. Its private batch also remains stopped and was not retried. The final read-only native admission check remained `available`, while the snapshot again omitted `public_snapshot` because no complete release evidence was established. The temporary capture helper was removed. No SQLite or ledger row was edited, no recovery action was needed, and all seven service/timer units remain active.

This continuation adds production observations only. It does not close the live multi-engine supply, P0 quality, strict-day, RSSHub first-sample, migration/rollback owner-acceptance or final public-readiness gates. The two stopped private capture batches and their pending markers must be reconciled before any future sampling window.

### Read-only target state recheck — 2026-12-26 13:06 UTC

After the owner authorized restart and continued controlled verification, a read-only
check found the committed release pointer at `runtime-uy8w6ndi`, no
`.release-pending`, and manifest SHA-256 `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`.
SearXNG, WAG, egress proxy, Crawl4AI, Playwright and both timers were already
active, so no restart was issued. The healthcheck oneshot remained failed. This
check made no readiness request, native ledger call, provider request or state
change. The prior stopped-batch reconciliation and missing `public_snapshot`
remain unresolved, so live sampling stays stopped.

### Exact-head engineering gate recheck — 2026-12-26 13:12 UTC

WAG PR #385 remains draft/open at exact head
`764a508e7442f7b3b740cf396c8f7eefb5104539` against base
`790062e004367a7ce83b7232e83594ea78f64a94`; GitHub reports merge state
`CLEAN`. Reliability run [51945856213](https://github.com/williamxhero/WAG/actions/runs/51945856213)
passed the full `test`, `SPEC103 installed native acceptance`, and
`SPEC103 read-only claim candidate` jobs. Offline RSSHub run
[51945856242](https://github.com/williamxhero/WAG/actions/runs/51945856242)
also passed. These are engineering checks for this exact PR head. They do not
reconcile the stopped private capture batches, create a current `public_snapshot`,
or satisfy target production migration, live supply/date/quality, and owner
acceptance gates. No production request or state change followed this CI check.

### Target unit inventory confirmation — 2026-12-26

The follow-up `systemctl list-units --all` read confirmed the exact unit names and
states: `searxng.service`, `web-access-gateway.service`,
`web-access-egress-proxy.service`, `web-access-crawl4ai.service`,
`web-access-playwright.service`, `web-access-healthcheck.timer`, and
`web-access-artifact-cleanup.timer` are active. The healthcheck oneshot is failed.
This was a unit inventory read only. It did not query readiness, invoke the native
adapter, inspect ledger contents, or send provider traffic. The release pointer
still names `runtime-uy8w6ndi`; the SSH account cannot read the release's private
SearXNG subtree, so this check does not independently establish its manifest or
artifact contents. The unresolved `evidence_unknown` recovery and absent
`public_snapshot` continue to block live sampling.

### Native read-only recheck — 2026-12-26 13:44 UTC

The target's exact unit inventory remained active with the healthcheck oneshot
failed. Using the installed `runtime-uy8w6ndi` helper as root with the approved
Python 3.12 interpreter and manifest digest, `check-admission` returned
`available` for artifact `ec7caa...` and the pinned config and registry digests.
The subsequent read-only `snapshot` returned the matching descriptor and omitted
`public_snapshot`. No release claim, maintenance session, provider query, ledger
write, or service operation was performed. Admission availability does not
resolve public ledger evidence, so live sampling remains stopped.

[PR #385](https://github.com/williamxhero/WAG/pull/385) adds coordinated artifact rotation. See [the rotation checks](../reports/spec103-recovery-20261225/README.md#coordinated-rotation-checks) and [operator procedure](spec103-operations.md#rotate-an-approved-native-artifact). Check the PR's current commit before using any CI receipt. The downstream launcher validation PR #29 is merged to `wag-production` at `2cb32065262d6dbbe32ac93ef7195842abcc8bb5`, and WAG pins its wheel SHA-256 `6bb22beb051e83a01beef7fd309bfdcfa0349586318b0cc6efe52f9d82371822`.

Exact-head CI for PR #385 commit `c9cdab49e62f0d09f14c900a9ed239675ba8b466` completed successfully in reliability run [51785405598](https://github.com/williamxhero/WAG/actions/runs/51785405598). Both the full `test` job and SPEC103 installed-native acceptance passed, and the offline check passed. The commit covers held sender behavior after rotation admission refusal and clean abort of a prepared, unactivated switch. PR #385 remains draft/open. These receipts validate the engineering head only and do not resolve the target's unknown public ledger evidence or authorize sampling, promotion, or hold removal.

An independently rebuilt candidate artifact `34d3d6397b030ce722ed4712f36a260f14ff696213d4ccebfd97b8a30e40dedd` is staged under its digest path. Projected manifest SHA-256 is `a51dcea41dfa78eb234601d0a4f54c1dbd213bd05b95a321acd0ac670cca0a79`. WAG UID 1000 and SearXNG UID 999 validated the manifest; read-only admission returned `available`, and native SearXNG recomputed the pinned config digest. A separate uWSGI process in a network-isolated namespace loaded the candidate under embedded Python 3.12.3 and returned HTTP 200 from localhost `/healthz`; it was stopped after this check. The active gateway environment, SearXNG settings and production uWSGI paths remain on the prior `ec7caa...` artifact. The staged candidate has not been promoted. These engineering checks do not close the live supply, 150-query P0 quality, strict-day, publisher-date, RSSHub first-sample or public-readiness gates.

## Historical production reconciliation — 2026-12-24

### Read-only admission follow-up

After the refused maintenance attempt, the candidate WAG adapter ran in memory as the target SearXNG user using isolated Python 3.12. The approved native `check_admission()` returned success for the pinned `ec7caa...` artifact and matching config and registry. This did not require or trigger a public provider request. Recovery ID 4 was later confirmed in the owner-session receipt and used only through the release coordinator's guarded resume path, recorded below.

This dated section supersedes earlier live-state bullets below wherever the target state differs. WAG remains incomplete and production readiness is degraded.

- The owner-authorized recovery candidate A is `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`; canonical manifest SHA-256 is `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`; config and registry digests are `a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1` and `70cee163a44e8605db16e1fc1c7b7fb7fe7fdbd675100e27f58abdf2d3fef03d`. Bing, ChinaSo News and Yandex have `live_hold=false`; Quark remains disabled and held.
- WAG commit `c088127ff` updates `config/searxng/settings-overlay.yml` and its focused test to bind this candidate artifact. `scripts/searxng-overlay.test.py` passed 15/15, `scripts/release.test.py` passed 6 tests with one existing skip, and `scripts/searxng-protection-state.test.py` passed 13/13 under WSL. It is now included in the pushed continuation branch and the exact branch head passed reliability run `51590749053`.
- The first coordinated transaction `runtime-ud19omhk` entered `activated_held` and completed native recovery as recovery ID 3, terminating two unfinished attempts. Resume initially failed `core readiness` because `/data/searxng/config/uwsgi-wag-artifact.ini` still pointed at artifact `138dd978...` while the canonical manifest named `ec7caa...`. The release coordinator restored its hold.
- With all sender units stopped, the operator retained `/data/web-access-gateway/staging/protection-pre-ec7caa06/uwsgi-wag-artifact.ini` (SHA-256 `d8f209cfe18c76b3e2b59af0ef898d8cc92258cdf049c2c8984ecf68f4ad8927`) and atomically changed the two artifact runtime paths in the active uWSGI INI to `ec7caa...` (new SHA-256 `370e30119fde2681db4febabc070c34fa519aad849d19964b99663bf51ac54c8`). This external SearXNG file is not tracked by WAG's release inventory.
- Coordinated transaction `runtime-xxba97fx`, release ID `abe4b956663548278046e5247bc50f90`, then resumed and committed successfully. Its `public_readiness` remains `degraded`. A release-check invoked after commit was refused before a search (`backend_transactions=0`) because the check requires an activated pending transaction.
- A correctly ordered one-shot release-check on `runtime-15etar2n` dispatched one protected backend transaction and returned `unknown / lock_busy` (`backend_transactions=1`). The query was not retried. All WAG and SearXNG sender units, including cleanup, proxy, Crawl4AI and Playwright, were stopped. Native terminated-sender recovery succeeded as recovery ID 4 with `terminated_count=1`, preserving the pause. A subsequent no-search commit could not verify the overlay while the native service was held and the coordinator restored the transaction with `rollback_readiness=held`.
- A fresh target read-only check after the continuation attempt found `web-access-gateway.service`, `searxng.service`, and `web-access-healthcheck.timer` inactive with their generated rollback-hold drop-ins present. `web-access-egress-proxy.service`, `web-access-crawl4ai.service`, `web-access-playwright.service`, and `web-access-artifact-cleanup.timer` were active. The cleanup and healthcheck oneshot services had no active invocation. Therefore the whole sender inventory is not stopped and terminated-sender recovery has not been repeated. `.release-pending` is absent and `.release-current` points to `runtime-xxba97fx`.
- The installed read-only native snapshot helper validated the canonical `ec7caa...` descriptor and manifest digest `0888df9b...`, but returned no `public_snapshot`; ledger cleanliness is not established. This snapshot alone could not establish whether any attempt remained unfinished. Preserve Quark's hold and stop on protection refusal, rate limit, or lock contention.
- After that read, the complete discovered sender inventory was stopped through systemd. The audited `terminated-sender` maintenance command, run with the exact manifest digest and isolated Python 3.12 interpreter, returned `evidence_unknown` before a recovery ID was issued. The native read-only snapshot validated the descriptor but returned no `public_snapshot`, so ledger cleanliness and recovery completion remain unproven. All discovered WAG/SearXNG sender units were stopped at that time. Do not retry or bypass the refusal. No provider quality or strict-day acceptance is claimed.

## Controlled recovery and protected runtime release (2026-12-24)

Exact WAG branch head `224b987ada5ca1cf3c6decb315f157443f73c85c` passed reliability run [51604061298](https://github.com/williamxhero/WAG/actions/runs/51604061298), including installed-native acceptance. The installed protection adapter exposes a read-only native admission check. The maintenance command requires explicit `unfinished_attempt` before opening a terminated-sender recovery session, and held-release resume checks admission before removing holds.

Using recovery ID 4 from the owner-session recovery receipt, coordinated transaction `runtime-2ly9x62y` with release ID `9b25b9875c3c458db5c908e14f7f04c8` transitioned `activated_held` → `activated` → `committed`. It remains bound to A artifact `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`, manifest SHA-256 `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`, config digest `a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1`, and registry digest `70cee163a44e8605db16e1fc1c7b7fb7fe7fdbd675100e27f58abdf2d3fef03d`.

The target gateway, SearXNG, healthcheck timer, egress proxy, Crawl4AI, Playwright, and artifact cleanup timer are active. Generated rollback hold drop-ins are absent. Native admission returns `available`. The release is committed and core readiness passed, while public readiness remains `degraded`; the full healthcheck oneshot therefore remains failed by policy. No protected search or provider request was sent during prepare, activation, resume, commit, or readback. Live provider supply, strict-date quality, full #128 coverage, and final public readiness remain open.

### Yandex q008 probe attempt

Continuation commits `67f585af7` and `0d67a4a76` add the missing routing template to the required release inventory, test frozen q008 and candidate-template parsing from a staged install, and refuse paths inside release trees as live SearXNG rollback targets. The focused staged release test passed 8 tests with one existing browser skip. All 72 deployment tests passed locally. Exact-head CI run [51616261352](https://github.com/williamxhero/WAG/actions/runs/51616261352) is running, with installed-native acceptance green.

Review of committed transaction `runtime-_650i4gb` found its saved settings snapshot came from `/tmp/wag-release-ba6e06ec/config/searxng/settings-overlay.yml`, rather than production `/data/searxng/config/settings.yml`. Their SHA-256 digests differ (`32962851…` and `d0f3600f…`). No further production release or live pair was attempted. Production services remained active. This identifies a rollback-snapshot flaw in that prior operator invocation, so no sampled live readiness is inferred from it. The new CLI guard prevents repeating this class of invocation.

Correction and continuation on exact head `e1320bbfad071ca3839e7894bdcc355900dc0831`: the live settings digest also matches multiple retained coordinator snapshots, including the prior active transaction `runtime-xxba97fx`; the live configuration therefore has independently verifiable historical snapshots. The previous paragraph describes a wrong-path snapshot in `runtime-_650i4gb`, not an absence of all valid rollback evidence.

Exact-head CI [51617035578](https://github.com/williamxhero/WAG/actions/runs/51617035578) passed. A new coordinated release `runtime-g0mo4rjp`, release ID `a38abc571b5e4068abdc3fcf91816934`, was prepared with the canonical production settings path. Before activation, its settings snapshot SHA-256 exactly matched the live file (`d0f3600f…`) and native admission returned available. Activation passed core-only readiness and commit completed. The installed route probe now contains both required q008 corpus and CN routing template, and its offline q008 plan matches the frozen corpus. No public search was part of prepare, activation, commit, or offline verification. All seven gateway/SearXNG services and timers checked afterward were active; public readiness remains degraded.

After commit, one read-only native `check-admission` call returned `provenance_error`. No route probe or provider request was started after this refusal, and the check was not retried. The command-line pin error is explained in the corrected chronology above.

A later metadata-only target read confirmed the external manifest digest remains `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`, live settings digest remains `d0f3600faaf3822a39ddc54701d17d2ea88a2e25941d9de112426cb829051fa1`, and active uWSGI configuration digest remains `370e30119fde2681db4febabc070c34fa519aad849d19964b99663bf51ac54c8`. Those file identities match the recorded binding; the read did not identify the native provenance invariant behind the refusal. It did not call the native helper or inspect ledger contents.

WAG commit `9765407331bcab0990bcb803993665baab4a3faf` closes a separate offline probe-evidence gap: once an output path has passed isolation checks, candidate and baseline-pair preflight errors (including frozen-corpus read failures) now write a sanitized `status`/`partial` report to that file. Linux-native route-probe tests pass 25 with one existing skip, release tests pass 8 with one existing skip, and deployment tests pass 72. Exact-head CI [51624642159](https://github.com/williamxhero/WAG/actions/runs/51624642159) passed both reliability jobs including installed-native acceptance. This commit is pushed to PR #385 but has not been deployed: the production transaction remains `runtime-g0mo4rjp` and no further activation or public sampling followed the native refusal.

Release `runtime-_650i4gb` (ID `134dde4cfef84383894711c7a1d4908c`) committed revision `ba6e06ec8` after [CI 51611621095](https://github.com/williamxhero/WAG/actions/runs/51611621095) and 71 passing Linux deployment tests. The installed offline q008 plan verified the corpus. A subsequent file check found the required routing template absent from the installed tree. No new live pair was started during those checks. Public readiness remained degraded.

A single authorized fixed-corpus Yandex direct/proxy pair invocation used q008 after release commit. The deployed route-probe CLI referenced its corpus under reports/, which the release coordinator intentionally excludes. corpus_pair failed before native worker creation, ledger access, reservation, or transport startup, so the invocation sent zero requests. The generic input_or_storage_error report was not saved to the requested file. The corpus is now duplicated under eval/ and included as a required release artifact with an installed-path offline test. The failed invocation remains excluded from scoring. It was not retried before exact-head CI and controlled deployment of the fix. Details are in [the report-side note](../reports/spec82-p0-baseline-20261224/yandex-q008-operator-note.md).

## Historical target observations and supporting receipts

The target and artifact observations in the dated bullets below are historical snapshots, primarily from 2026-12-22 and 2026-12-23. They are superseded by the current production state at the top of this file. Keep their original receipts for provenance and do not use the older `9878d9b...` artifact or stopped-service statements as current state.

## RSSHub isolated offline image verification — 2026-12-25

- The pinned RSSHub `chromium-bundled` image (`sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa`, `linux/amd64`) was already cached locally. Its Compose configuration passed `runtime/rsshub/verify.py`. A disposable `offline` service ran with network mode `none`, no port bindings, no mounts, and a healthy container state. The image ID matched the pinned reference. Local `/healthz` returned 200 and bundled Chromium rendered inline HTML. The container and temporary Compose project were removed. Full receipt: [RSSHub offline image acceptance](spec82-rsshub-offline-acceptance-20261225.md).
- The WSL Docker integration is unavailable, so the repository smoke script could not run through WSL. The equivalent Compose verification and no-network runtime checks used the Windows Docker CLI. No route or publisher was contacted. #141 still requires route/source admission and an approved live feed sample. #142 still requires live strict-day evidence.

## Continuation recheck and offline regression — 2026-12-24

- Remote `main` advanced to `790062e004367a7ce83b7232e83594ea78f64a94` (#386). It updates the pinned native build input and adds production recovery witness coverage. The exact-main reliability run `51564386202` passed both required jobs, including the full test job and installed-native acceptance. This continuation branch merged that main commit as `52cc361e1`; the current A overlay remains bound to the target's canonical `ec7caa...` artifact. The pushed draft PR #385 head `dbbf6285b85ab78665786eb7038c747a32cb60c7` then passed exact-head reliability run `51590749053`, including both full test and installed-native jobs.
- On the Linux-native exact-main worktree, the full serialized gateway/proxy suite completed with **777 tests, 776 passed, 0 failed, 1 existing skip** after provisioning the locked gateway, Playwright, and crawler fixture dependencies. The Python bootstrap, deploy, descendant capture, SearXNG protection/overlay/maintenance, release-check, route-probe, SPEC103 wheel, and SPEC82 date/scorer/index/subscription regression suites also passed, with their existing skips retained. The focused deploy suite passed 71/71, overlay 15/15, protection-state 13/13, date benchmark 7/7, and baseline scorer 12/12. These are offline regression results only.
- A pre-resume target check (superseded by the committed releases above) found all 11 discovered WAG/SearXNG service/timer units are loaded, stopped or failed with no PID, no active cgroup process, and a valid sender inventory. The approved artifact's read-only recovery files, identity bindings, and ledger snapshot can be read. A no-write maintenance witness reached `ProductionRecoveryProof` at `seal`; the prior audited `recover()` call returned `evidence_unknown` and issued no recovery ID. No second `recover()` call, provider query, ledger edit, or sender restart occurred. The later resume used the existing audited receipt 4.
- #141's Docker isolation and static 91-route matching remain offline evidence. Its open acceptance still lacks reviewed route/source admission and a first real feed sample. #132/#142 still lack the required complete P0/strict-day evidence; current partial samples do not close those tickets.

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

## Exact-main regression receipt (2026-12-23)

The exact current WAG main `0cd9518f8262ec83755019f2eed78006a3905b33` was exported to a Linux-native checkout with Node `v24.19.0` and locked gateway dependencies. The complete gateway suite reported `722 tests, 721 passed, 0 failed, 1 skipped`, with the existing opt-in live GDELT sample as the only skip. The exact-head `python3.12 scripts/deploy.test.py` run reported `67 tests` and `OK`. Focused protection, route-probe, P0, date, subscription, wheel and launcher suites also passed, with the route-probe suite retaining its existing one skip.

These are engineering and offline/loopback receipts. The target remains held. Its production settings do not currently bind `wag_protection`, all four registry entries retain `live_hold=true`, and no provider/live request or sender activation was performed during this verification.
## Remaining acceptance frontier

The 2026-12-25 controlled recovery and restart established core readiness and current native admission. Public connectivity remains degraded, and the native snapshot did not provide `public_snapshot`. One gateway capture was refused as `unfinished_attempt`; a later capture recorded Bing `cooldown` and Yandex `runtime_error` and was not retried. Compatible rollback remains unverified by this latest production sequence. Live provider supply, the 150-query P0 quality gate, publisher-page strict-date coverage, the RSSHub first approved sample and final public readiness remain incomplete. Offline tests, CI, artifact installation and read-only admission must not be promoted to those claims.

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

### Stopped SPEC82 batch reconciliation — 2026-12-27

Two preserved target batches were copied read-only into a private local temporary
folder and scored with `scripts/spec82-gateway-benchmark.py --captures`. Their
original pending markers and one-shot records were left unchanged on target.
`general-zh-03` is classified `connection` (19.39 ms), with no structured search
response. `general-zh-04` is classified `refused` with native protection status
`partial` (1.98 s), zero results, Bing `cooldown` with zero reservations, and
Yandex `runtime_error` after one connection attempt, one HTTP attempt, and two
reservations. Both records bind artifact `ec7caa...`, config
`a3c74f...`, and registry `70cee1...`. The combined frozen-plan report counts
2 captured of 150, 0 successful, and 148 not run. This is read-only accounting,
not a retry or quality pass. Both batches remain stopped. No marker or remote
service state was changed.

Local validation of the current uncommitted changes was also repeated. The
release rehearsal and replay pair passed on native Windows Node 24.19 with
Python 3.13 and Git for Windows OpenSSL: 25 passed, 1 existing skip. The full
serial gateway run completed 819 tests with 792 passed, 16 failed and 11
skipped. Failures include WSL bash paths unavailable under native Windows and
fixed-port 1719/2049 preflight conflicts; these results do not constitute a
full-suite pass. A separate WSL run is not a substitute here because its mounted
workspace denied access to the checkout and Windows-shared credentials. Retry
the full suite in the repository's supported Linux CI environment before
claiming all local changes pass.

The nine SPEC82 scorer, replay, subscription, and index Python test files were
rerun from the current checkout. They completed 127 tests with 122 passed, 5
existing skips, and 0 failures. No capture, provider, or production command was
used in these checks.

### Orphaned stopped-record audit support — 2026-12-27

The read-only `--inspect-stopped` verifier now classifies a surviving one-shot
record when its duplicate `.intent` file is absent. It preserves
`receipt=missing_intent` and sets `record_authenticated=false`, while returning
the frozen-plan outcome and original record SHA-256. Malformed or mismatched
intent and record files still fail closed. The verifier does not remove the
pending marker or authorize resume.

Regression coverage passed `scripts/spec82-gateway-benchmark.test.py` 32/32.
The two preserved target records were then inspected in place with the verifier.
Both retained `missing_intent` and `record_authenticated=false`; outcomes were
`connection` and `refused`/`partial` respectively. Their source record hashes
matched the earlier read-only copies. No target files were written.

### Linux-native gateway suite follow-up — current working-tree sources

After moving a copy of the current tracked working-tree files to an Ubuntu ext4
temporary directory and installing the locked gateway dependencies there, the
serial gateway suite passed 827 tests: 826 passed, 0 failed, 1 existing skip.
This run includes the current orphaned stopped-record verifier changes and the
startup fixture edits. The Windows-mounted checkout remained untouched. This
run does not supersede or close the incomplete production, live-supply, strict-
date, or owner-acceptance gates.

The current checkout's 79 tracked Python files compile successfully with
`python -B -m py_compile`. The current SPEC82 orphan-record verifier remains
covered by its 32-test focused suite. The Linux ext4 gateway run is the strong
full-suite result for this working tree. The broader script-loop attempt in a
Git-exported temporary tree is not promoted to a pass because its deploy and
overlay fixtures require deployment-specific filesystem/provisioning state;
those failures were isolated to the temporary tree and did not alter the
checkout. The baseline scorer passes 17/17 directly in the current checkout.

The SPEC82 threshold-calibration documentation now matches the orphaned-record
verifier. It distinguishes an unauthenticated surviving record under
`missing_intent` from a matched `recorded` receipt, and keeps malformed data
fail-closed. The focused verifier suite remains 32/32.

### Stopped-record scoring quarantine — 2026-12-27

An audit found that ordinary `--captures` scoring did not inspect the record's
directory for `pending-or-stopped.json`. A valid-looking single-query receipt
could therefore contribute to a normal report while its batch remained stopped.
The CLI now rejects any candidate or baseline capture whose resolved parent has
that marker, including a dangling marker symlink, and checks marker presence
again after reading. Resolving the capture path also prevents an unlocked-path
symlink from exposing a stopped receipt. The check is read-only. Regressions
prove direct, symlinked and hardlinked records are rejected, with the direct-
path test also checking no output or file changes. The same unmarked receipt
remains scoreable. SPEC82 instructions now document this boundary. The scorer
suite passed 35/35 and `git diff --check` passed. No target batch or service
was accessed or changed for this fix.

The nine SPEC82 Python test files were also rerun on Windows. Combined results
were 172 tests, 154 passed, 18 existing skips, and 0 failures. The subscription
probe's first invocation lacked OpenSSL on PATH and failed its required TLS
fixture check. It was rerun successfully with the already-installed Git for
Windows `usr/bin` added to that process's PATH only. No system PATH or service
configuration was changed.

### Read-only target recheck — 2026-12-27

After the owner-authorized restart request, a read-only systemd check found the
WAG gateway, SearXNG, Crawl4AI, Playwright and egress proxy active. The
healthcheck timer is waiting and its oneshot service is failed. The current
release state record is `committed` with `public_readiness=degraded`; its recovery
fields are null. The bound manifest is
`/data/searxng/config/protection-artifact.json`, SHA-256
`0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`, and it
binds artifact `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`.
The documented read-only native `check-admission` command returned
`{"error":true,"reason":"lock_busy"}`. Per the stop condition, no retry,
recovery, release resume or live sample followed. An unprivileged coordinator
status invocation also returned a generic prerequisite/filesystem refusal, so
that output is not used to infer a different release state. No service, ledger,
manifest or configuration was changed during this recheck.

### RSSHub 离线镜像与浏览器验收 — 2026-12-27

对固定官方镜像 `sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa` 完成一次 Linux amd64 离线 smoke。Compose 配置验证通过；容器以 `network_mode: none`、零端口、零挂载启动并达到健康状态。合成路由夹具匹配通过，Chromium `156.0.8078.4` 与 Node `v26.14.0` 检查通过。脚本退出后确认临时容器和网络已移除。

本次没有访问真实 feed、publisher route 或外部来源，也没有启动 reviewed/admitted profile。91 条来源仍为 disabled/pending individual terms admission。该回执补充离线部署和浏览器运行证据，不满足来源条款审查、逐源准入、首个真实样本或日期质量验收。现场只读 `check-admission` 的 `lock_busy` 停止条件仍有效，没有重试现场操作。

### Exact-HEAD CI for RSSHub offline receipt — 2026-12-27

On exact WAG HEAD `a36726cd724b0cf3129875929cad6ba6ff182708`, both required workflows completed successfully:

- WAG reliability gate: [run 52078454722](https://github.com/williamxhero/WAG/actions/runs/52078454722) — all jobs passed, including deterministic gateway/provider/release/crawler coverage, SPEC103 read-only claim candidate, and installed native acceptance with disposable migration/cross-UID checks.
- RSSHub offline deployment: [run 52078454701](https://github.com/williamxhero/WAG/actions/runs/52078454701) — passed.

This is offline engineering and fixture evidence. It does not satisfy protected production migration/recovery, live provider or RSSHub sampling, source-term admission, strict-day quality, or owner acceptance. PR #385 remains draft/open. The target `check-admission` stop condition remains unchanged.

### Lock-owner investigation and audited terminated-sender recovery — 2026-12-27

The owner explicitly lifted the prior stop-on-`lock_busy` boundary and authorized the next audited remediation. A fresh SSH read identified SearXNG uWSGI PID `4058752` as the exclusive FLOCK holder for `/var/lib/wag-route-probe/lock` (device `103:02`, inode `5794439`). The manifest SHA-256 remained `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`, binding artifact `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`.

All WAG/SearXNG sender units and both WAG timers were stopped through systemd. The full sender inventory was inactive, no service process remained, and the lock had no holder. With the exact manifest and `/usr/bin/python3.12`, read-only `check-admission` and `snapshot` both returned `unfinished_attempt`. The approved `terminated-sender` maintenance command was then executed once with authorization reference `wag-lock-contention-recovery-2026-12-27-01`. It returned recovery ID `8`, `terminated_count=1`, and `senders=hold`.

Post-recovery read-only snapshot returned the matching v2 artifact/config/registry descriptor; `check-admission` returned `available`, and no lock holder remained. Snapshot contained no `public_snapshot`. The current release transaction `/data/web-access-gateway/releases/runtime-uy8w6ndi` is committed as release ID `a34d9d189f0c4dfcbc3671739d36b0eb`, with no pending marker and `public_readiness=degraded`. No SQLite row was edited, and recovery ID 8 did not authorize a new search.

The previously authorized runtime restart was completed in the committed service order. An immediate first core-only healthcheck hit a Crawl4AI listener startup race (connection refused before the local port bound); no public request occurred. After confirming all local listeners, the bounded core-only check passed process, gateway HTTP 200, Crawl4AI HTTP 200, and the expected Playwright HTTP 400 MCP handshake. `/readyz` returned HTTP 503 with `core_ok=true`; public connectivity remained false and both SearXNG search and egress were `not_checked`/`public_unknown`. The healthcheck and artifact-cleanup timers were then started. All seven runtime/timer units are active. No public/provider/feed query, retry, release resume, config change, or ledger edit followed. Live supply, date-quality and source-admission gates remain open.

### Exact-head reliability completion after audited recovery — 2026-12-27

WAG PR #385 exact-head reliability run [52083957476](https://github.com/williamxhero/WAG/actions/runs/52083957476) completed successfully. The `test`, `SPEC103 installed native acceptance`, and `SPEC103 read-only claim candidate` jobs all passed. The run covers deterministic gateway/evaluator/UI/health/shared-proxy, provider/P1 offline gates, release and overlay acceptance, crawler lifecycle, installed native parser/proxy/ledger/MCP release, disposable migration and cross-UID checks, and retained offline evidence.

This is exact-head engineering and offline acceptance evidence. It does not close live provider supply, 150-query P0 baseline, strict-day live quality, 91-source admission, or final public readiness. The target remains `public_readiness=degraded`; no public/provider/feed request or ledger/config change followed recovery ID 8.
