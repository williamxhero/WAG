# WAG issue delivery TODO

Last verified 2026-12-29. GitHub is authoritative for issue and PR state. Keep this file current after each verifiable milestone.

Latest pushed revision is `9c634b2e54264049d5af30240c85ce2391cb7ffd` on `codex/continue-all-specs`. Offline Linux release unit run passed 9 tests with one optional browser skip. Exact-head WAG and RSSHub workflows passed at 92d80dabe771169c34137bc186314364fe8576a5. Test, installed-native and claim-candidate jobs all passed. Current follow-up commit CI remains in progress. Prior exact-head `a79a767bf1a4ed8f5032dc3d4cc769769d978956` passed all checks. CI is offline engineering evidence.

## Completed

- [x] #108 Added [inspect-current-claim](docs/spec103-operations.md) to bind read-only inspection to the committed release. Offline Linux release tests passed 8 with one optional browser skip. Exact-head native and claim-candidate CI passed at 92d80dabe. The new coordinator command has not been deployed. A lock-free read-only snapshot lacks public evidence.
- [x] #108 Reconciled committed release `9ce9277567dd47ad9d9d3d8f24c48d21` using its pinned review.json SHA-256 `d68a869c89225fc49c7f02ad846a69fc8a6b1ea7d8ca738429e51474d6379085`. The installed SearXNG revision matches PR #32. Native claim complete, ingress consumed, boot matches, evidence stale. Original search recorded one backend transaction, six results and partial protection. Bing cooldown contributed zero reservations and does not block. Yandex succeeded with six results. All six lacked publication dates. No replay. Corrected 11 comments in place.

- [x] #138 Saved the refused q008 canary row and [reproducible offline classification](docs/spec138-provider-observation-refusal-20261229.md). Aggregation records one not-attempted decision with no success or latency denominator. Sampling stopped without changing flags. Published to [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8162730258), [#74](https://github.com/williamxhero/WAG/issues/74#issuecomment-8162730924), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8162731514) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162732744).

- [x] #108 Historical manifest only. The older registry failed contract_meta validation at ledger.py:536. The committed release uses a different registry and passed read-only inspection. Published to [#108](https://github.com/williamxhero/WAG/issues/108#issuecomment-8162542208), [#107](https://github.com/williamxhero/WAG/issues/107#issuecomment-8162542963), [#103](https://github.com/williamxhero/WAG/issues/103#issuecomment-8162543688), [#60](https://github.com/williamxhero/WAG/issues/60#issuecomment-8162544468), [#159](https://github.com/williamxhero/WAG/issues/159#issuecomment-8162545339) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162546257).

- [x] #108 Inspected the historical release ID `a34d9d189f0c4dfcbc3671739d36b0eb` through the documented read-only adapter. It returned `schema_error` and established no claim state. No direct ledger access, mutation or replacement ID was used. Published to [#108](https://github.com/williamxhero/WAG/issues/108#issuecomment-8162255734), [#107](https://github.com/williamxhero/WAG/issues/107#issuecomment-8162256309), [#103](https://github.com/williamxhero/WAG/issues/103#issuecomment-8162256953), [#159](https://github.com/williamxhero/WAG/issues/159#issuecomment-8162257614) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162258242).

- [x] #60/#103/#107/#159 Read-only target healthcheck on 2026-12-28 19:39 UTC. Core checks passed. SearXNG search and egress remained not_checked/evidence_unknown, so readiness returned 503. No search or release check was sent. Published to [#60](https://github.com/williamxhero/WAG/issues/60#issuecomment-8162118565), [#107](https://github.com/williamxhero/WAG/issues/107#issuecomment-8162119416), [#103](https://github.com/williamxhero/WAG/issues/103#issuecomment-8162120127), [#159](https://github.com/williamxhero/WAG/issues/159#issuecomment-8162121010) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162121772).

- [x] Exact-head checks passed at `b64a4cc215a319eefada80866a23c292b82f5fb6`: full WAG CI [52368077599](https://github.com/williamxhero/WAG/actions/runs/52368077599) and RSSHub offline [52368077590](https://github.com/williamxhero/WAG/actions/runs/52368077590). Results are recorded on [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8162052844), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8162053368) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162054414).

- [x] #138 Updated the [Tencent response diagnostic contract](docs/spec82-tencent-response-diagnostics.md) to match the closed response-field allowlist and query-echo boolean. Missing `Pages` remains fail-closed. The live Tencent root cause is still unknown.

- [x] Exact-head WAG reliability run [52364286879](https://github.com/williamxhero/WAG/actions/runs/52364286879) and RSSHub offline run [52364286944](https://github.com/williamxhero/WAG/actions/runs/52364286944) passed at `4023bc003fd18c25f72e204b3427be9a53ef7e5c`. Recorded to [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8161519557), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8161520172) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8161520874). Provider production quality and settlement remain open.

- [x] Published the Tencent diagnostic guard and focused 33/33 contract, adapter and canary regression result to [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8161088482), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8161089337) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8161090141). New-head CI is pending.

- [x] Published the date source audit and 25/25 benchmark regression result to [#142](https://github.com/williamxhero/WAG/issues/142#issuecomment-8160963385), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8160964177) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8160964989). Verified the draft PR head at `29163583fe3d7d8b3893f90947d13d421c172cc5`.

- [x] #142/#82 Audited [five historical reports](docs/spec142-date-source-audit-20261229.md) on the target without sending searches. The 116 results covered two distinct queries and 44 hosts. No host occurred across both queries. Four offline audit tests passed.

- [x] #141 Completed the [static entry review for all 91 candidates](docs/spec82-rsshub-handler-entry-review-20261229.md). Checked nine additional robots origins. The pinned networkless Docker image reproduced an invalid NetEase category and an NBD redirect. The probe now reports those outcomes and eight robots holds without dispatch in policy-bound runs. Evidence tests passed 27/27. Probe tests passed 34 with 13 platform skips.

- [x] Published the protected observations and route reviews to [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8160299464), [#141](https://github.com/williamxhero/WAG/issues/141#issuecomment-8160300952), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8160302875) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8160304259).

- [x] #141 Traced [four CCTV handlers](docs/spec82-rsshub-cctv-handler-review-20261229.json) to two additional CNTV detail hosts. Both robots requests returned 404. All four routes remain disabled. RSSHub evidence tests passed 26/26.
- [x] #138 Offline replay now checks all three recorded batches and the latest daily and monthly ledger deltas. Provider canary and quality tests passed 27/27.

- [x] #138 At 18 UTC on 2026-12-28, four protected Baidu and Aliyun requests returned 40 results. Of these, 38 had an E4 date claim and two had no date. No page verification was performed. The ledger increased from 40 to 42 cents reserved against a 1,000-cent cap. Across all batches there were 15 sends, including three earlier Tencent failures. [Receipts](docs/spec138-provider-e4-live-20261229.json) and [hourly counts](docs/spec138-provider-e4-hourly-20261229.json) preserve missing historical data.
- [x] #141 Reviewed [nine further government routes](docs/spec82-rsshub-gov-handler-review-20261229.json) at the pinned commit. All remain disabled. The evidence suite passed 25/25.

- [x] #138 Fixed observations now retain aggregate E4 claimed and unknown date counts on nonempty HTTP success. Hourly reports distinguish missing legacy counts and reject inconsistent totals. Provider canary and news quality tests passed 26/26. No new live calls or verified dates.
- [x] #141 Corrected InfoQ request accounting and added a source-binding regression. RSSHub evidence tests passed 24/24.

- [x] #141 NDRC, State Council-document and two government-news handler branches reviewed against pinned sources. NDRC robots remains unresolved 403 HTML; State Council search robots returned no HTTP response. Government-news list paths have no matching saved robots denial, while the publisher statement still requires authorization. All four routes remain disabled. RSSHub source-binding suite passes 23/23.
- [x] #141 InfoQ `/infoq/recommend` handler and helper reviewed at the pinned RSSHub commit. The default requested size is 30. The helper processes all returned entries concurrently without a local cap. The literal API paths are not disallowed by robots, while `/content/` is disallowed and dynamic content paths are unknown. No content aggregation permission was found. Route remains disabled, and no publisher API or feed was requested.
- [x] #60/#107 target-local core-only healthcheck exited 0 with gateway and crawler HTTP 200, SearXNG config 3 categories/3 engines, and core_ok=true. Full readiness correctly remains degraded because public search and egress are not_checked/evidence_unknown. Proxy restart count is 0. No search, provider call or egress probe was made. Receipt in docs/spec103-target-readiness-observation-20261229.md/json.
- [x] #138 Five further target-host one-shot observations recorded without retry. Four returned 10 results and Tencent failed response parsing. Cross-hour aggregation keeps both observed hours explicit and excludes three legacy rows missing schema/time fields.
- [x] #141 handler-source limit corrected. The pinned China Tax route selects up to 10 rows; offline source-map and inventory binding tests pass 19/19.
- [x] #141 Windows subscription-probe portability regression covers per-user Git, absent and relative roots. Full suite passed 46 tests with 13 designed skips. A CI-only self-redirect fixture deadline failure was fixed in e49375804, the focused case passed, and the complete suite passed locally again.
- [x] #129 ChinaSo route split and offline Docker acceptance. Issue closed.
- [x] #130 SPEC103-A outbound protection and CAPTCHA circuit-breaker scope. Issue closed; offline/native engineering acceptance is tracked by subsequent reliability receipts.
- [x] #131 SearXNG latest-stable source upgrade and Chinese-engine assessment. Issue closed for source-upgrade/assessment AC; production deployment and live search quality remain tracked by #108, #82, and #159.
- [x] #60 31 authenticated readiness checks over 60.003 seconds. Stable degraded state recorded, with core healthy and public connectivity false.
- [x] #132 capture tooling treats a sole Bing cooldown as non-blocking for batch continuation. Cooldown remains a partial result and earns no strict-day credit.
- [x] #132 offline benchmark verifier passed 35/35; regenerated plan is 24,207 bytes and matches the pinned SHA-256 745d0edf2659980caca68dd92a045d35574dc56cf7440c29485d3f2e1b28c9ed. This does not replace live or historical replay coverage.
- [x] #142 offline date benchmark suite passed 25/25 on 2026-12-29. This verifies local scoring and evidence-boundary behavior only. The labeled-page corpus and strict-day thresholds remain open.
- [x] #60/#74/#138 focused health, quality and server tests passed 44 tests with 2 existing skips. No offline implementation gap was found; production supply and provider settlement gates remain open.
- [x] #138 earlier bounded live provider observations recorded 11 sends in total across Baidu, Aliyun and Tencent. Eight Baidu/Aliyun calls returned 10 results each. All three Tencent calls returned invalid responses because Response.Pages was absent. One Baidu preflight did not send. Read-only ledger total is ¥0.40 reserved of ¥10.00. Five new one-shot observations and an hourly aggregate are in docs/spec138-provider-live-followup-20261229.md/json and docs/spec138-provider-supply-summary-20261229.json. Result relevance, date quality and settlement remain unproven.
- [x] Posted the bounded P1 provider evidence to parent #82, child #138, and PR #385. All remain open for quality, supply-duration and settlement evidence.
- [x] #141 pinned RSSHub source and exact-route robots evidence. 63 publisher hosts and 91 routes inventoried. 17 terms/policy pages reviewed. The 13-route handler follow-up plus NBS, NPC, CSRC, MIIT and China Tax handler/policy reviews are recorded. All seven exact-handler supplements keep their candidate routes disabled because evidence does not establish aggregation permission. All candidate routes remain disabled.
- [x] #141 offline subscription probe suite ran 44 tests with 31 passes and 13 designed skips after adding Git for Windows OpenSSL discovery and a regression test. This earlier result is superseded by the 46-test expanded suite above. This is local tooling acceptance only and does not authorize or sample any feed.
- [x] WAG PR #385 exact head `e202754be7dc5ebdc16fa65a7f46d8aae1b0866` passed reliability run [52315801083](https://github.com/williamxhero/WAG/actions/runs/52315801083), including SPEC103 installed-native acceptance.
- [x] Exact head `1d49a565d98508b94b1da22ea7427bb8c1d97906` passed `SPEC103 installed native acceptance` and `SPEC103 read-only claim candidate` in [run 52352005093](https://github.com/williamxhero/WAG/actions/runs/52352005093). Offline CI only, with no new production recovery or release check.
- [x] The same run passed `Deterministic gateway, evaluator, UI, health and shared-proxy acceptance`, plus `Provider contract, P1 quality and monthly cost release gate`. These are offline engineering checks and do not establish target readiness, live search quality or month-end settlement.
- [x] WAG reliability run [52352005093](https://github.com/williamxhero/WAG/actions/runs/52352005093) completed successfully at exact head `1d49a565d98508b94b1da22ea7427bb8c1d97906`. The full deterministic test, installed-native acceptance and read-only claim candidate jobs all passed.
- [x] Target read-only release status verified: `runtime-nn8hxiti`, release `9ce9277567dd47ad9d9d3d8f24c48d21`, committed, admission available, public readiness degraded. No new release check was sent.
- [x] Backfilled exact-head reliability run 52315801083 to WAG issues #103, #107, #108, and PR #385; all three jobs passed. The comments state the production gates that remain.
- [x] Posted the exact-head SPEC103 job results from run 52352005093 to issues #103, #107, #108 and PR #385. Comments explicitly retain the distinction between offline CI and production acceptance.
- [x] Posted the exact-head provider contract/P1 offline gate result from run 52352005093 to issues #82, #138 and PR #385. The comments state that live provider quality and monthly settlement remain open.
- [x] Posted the exact-head deterministic gateway/health/shared-proxy acceptance result from run 52352005093 to issues #60, #74 and PR #385. Comments preserve the production-readiness boundary.
- [x] Posted final exact-head WAG reliability and RSSHub offline deployment receipts to the relevant open issues #60, #74, #82, #103, #107, #108, #132, #138, #141, #142, #159 and PR #385. Each comment states the still-open production or quality gates.

## Acceptance remaining by issue

- [ ] #103 Production shared-protection needs authenticated live MCP/parser, native positive/refused dispatches and durable CAPTCHA pause/resume across gateway and probe. Current positive evidence is disposable CI.
- [ ] #107 Accept zero-search readiness across cold, repeated, multiworker and restart observations. Target is 503 degraded with evidence_unknown and no fresh matching public receipt.
- [ ] #108 Positive deployed release lifecycle, migration and compatible rollback rehearsal remain. The one authorized release check is consumed.
- [ ] #132 Full 150-query golden evaluation, threshold report and calibrated P0 baseline remain. Two quarantined batches stay excluded.
- [ ] #138 P1 release-bound provider verification, relevance/date metrics, complete hourly observations and authentic monthly settlement under the ¥10 cap remain. Baidu refusal is not attempted evidence.
- [ ] #141 RSSHub deployment and a source-reviewed sources/feeds.yaml remain. All 91 candidates are not yet eligible. No first-subscription evidence.
- [ ] #142 Independently select 50 hosts and cover WeChat, label pages, measure extraction accuracy ≥95% and strict-day verified coverage ≥80%, with zero unverified strict results.
- [ ] #60 Verify two independent engines on ≥80% of ≥20 protected queries, p95 ≤4s, and publication-date coverage improvement.
- [ ] #74 Provider-specific live paired supply, latency, breaker and recovery evidence remain. Cooldowns do not count as quality passes.
- [ ] #82 Parent SPEC thresholds remain: gateway success ≥99%, two independent sources ≥60% of queries, recall@10 ≥70%, first-result relevance ≥80%, strict-day ≥80% verified coverage, date-label accuracy ≥95%, and public-account query hits ≥60%.
- [ ] #159 Reconcile constituent evidence, owner decisions, exact-head jobs, mainline merge and release gates before closure.

## Open issues

- [ ] [#103 Shared outbound protection and persistent CAPTCHA pause](https://github.com/williamxhero/WAG/issues/103). Exact-head installed-native evidence passes. Production shared-protection and durable CAPTCHA acceptance remain.
- [ ] [#107 Zero-search core readiness and typed protection refusal](https://github.com/williamxhero/WAG/issues/107). Latest target check confirms core healthy while public evidence remains not_checked/evidence_unknown and readiness 503. No new release check was sent.
- [ ] [#108 Conservative migration, one-shot release check and compatible rollback](https://github.com/williamxhero/WAG/issues/108). CI and disposable migration pass. Current claim reconciled. Original result partial and stale. Positive lifecycle and compatible production rollback evidence remain. Preserve the consumed ID.
- [ ] [#132 P0 evaluation and deliverables](https://github.com/williamxhero/WAG/issues/132). Full 150-query golden-set and threshold evidence remain. Two previous capture batches remain stopped and quarantined. Do not retry or score them as ordinary captures.
- [ ] [#138 P1 evaluation and deliverables](https://github.com/williamxhero/WAG/issues/138). Relevance and date quality remain unmeasured. Offline diagnostics cannot explain Tencent's live missing-Pages responses. Baidu's fixed canary was refused as unconfigured before dispatch. Time-series hours are incomplete, and monthly settlement awaits authentic statements.
- [ ] [#141 RSSHub deployment and first subscriptions](https://github.com/williamxhero/WAG/issues/141). All 91 entry points reviewed. Resolve source rights, downstream hosts, rate controls and date evidence. NetEase category and NBD redirect require candidate review before sampling. No live subscription accepted.
- [ ] [#142 P2 date evaluation and deliverables](https://github.com/williamxhero/WAG/issues/142). Select 50 common hosts using independent usage data and cover WeChat separately. Collect independent page labels and measure extraction accuracy and strict-day verification.
- [ ] [#60 Engine availability, readiness stability and publication dates](https://github.com/williamxhero/WAG/issues/60). Stable degraded readiness is recorded. Current protected multi-engine supply and measured publication-date coverage remain.
- [ ] [#74 Engine supply governance and breaker/cooldown](https://github.com/williamxhero/WAG/issues/74). Required live paired supply, latency, breaker and recovery evidence remain.
- [ ] [#82 Chinese-first search supply enhancement](https://github.com/williamxhero/WAG/issues/82). Parent remains open until P0–P3 quality and source gates pass.
- [ ] [#159 End-to-end delivery and mainline integration](https://github.com/williamxhero/WAG/issues/159). Depends on SPEC103, search-quality, source-permission and final owner gates.

## Pull requests

- [ ] [WAG PR #385](https://github.com/williamxhero/WAG/pull/385) remains draft/open. Tencent diagnostics and full deterministic checks passed at `b64a4cc215a319eefada80866a23c292b82f5fb6`. The subsequent read-only target observation found public evidence unknown. Outstanding production, quality, source-permission and owner gates remain, so keep draft.
- [ ] [SearXNG PR #32](https://github.com/williamxhero/searxng-ex/pull/32) remains draft/open at verified head `024923981a6bc561fa84aed7d0653eea14e3e4e7`, with its exact-head CI green. Production quality is not inferred from CI.

## Guardrails

- Bing cooldown does not block development or unrelated engine evaluation. Keep it as a partial observation and do not count it as quality success.
- Preserve stopped-batch markers and consumed release records. No retry, replacement identity, ledger edit or protection bypass.
- Do not enable RSSHub routes without source-specific permission and exact route policy review.
- Preserve existing untracked workspace artifacts. Update this file after every evidence or issue-state change.
