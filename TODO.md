# WAG issue delivery TODO

Last verified 2026-12-30. GitHub is authoritative for issue and PR state. Keep this file current after each verifiable milestone.

- [x] #60 #74 #103 #108 Production recovery on `yosef-server` on 2026-12-30. The SearXNG uWSGI worker holding `/var/lib/wag-route-probe/lock` was identified from `/proc/locks`, the service was restarted, and the installed `terminated-sender` maintenance flow reconciled one interrupted native Bing attempt (`recovery_id=10`, `terminated_count=1`). All five core services returned active and the protection descriptor snapshot succeeded. Core readiness passed. Public readiness remains degraded with no current release-bound public evidence. A live smoke run passed 10/12 cases, with only protected-supply completeness and public readiness failing, so no production-quality gate is claimed.

[PR #385 checks](https://github.com/williamxhero/WAG/pull/385/checks) include exact-head verification of product-code candidate `3671a11f7`: all WAG jobs passed in [run 52656329104](https://github.com/williamxhero/WAG/actions/runs/52656329104), and RSSHub offline passed in [run 52656329192](https://github.com/williamxhero/WAG/actions/runs/52656329192). Production gates remain open.

## Completed

- [x] #141 Static source review of the pinned 36Kr handlers found that `/36kr/hot-list` invokes the WAF challenge-handling path. Recorded a manual stop in [#141](https://github.com/williamxhero/WAG/issues/141#issuecomment-8207193135). A follow-up [corrects the boundary](https://github.com/williamxhero/WAG/issues/141#issuecomment-8207240720): offline preflight still reports `review_required`, so this hold is not enforced by the tool. No publisher request or sample occurred. The separate `/36kr/newsflashes` route remains review-required and disabled.

- [x] #60 #159 SearXNG PR #32 was moved from draft to ready for code review at `dac58e082e7294979a4a6e23b9249b53fadd41ca` after all seven fork checks passed. Published the review-status receipts to [#60](https://github.com/williamxhero/WAG/issues/60#issuecomment-8206151106) and [#159](https://github.com/williamxhero/WAG/issues/159#issuecomment-8206151567). No merge or deployment occurred.

- [x] #60 #74 On 2026-12-30, `node --test gateway/engine-health.test.mjs gateway/search.test.mjs` passed 70/70. Published the focused regression receipt to [#60](https://github.com/williamxhero/WAG/issues/60#issuecomment-8206331240) and [#74](https://github.com/williamxhero/WAG/issues/74#issuecomment-8206331762). This is deterministic coverage only. The earlier full gateway run remains inconclusive on this Windows host because fixed-port tests returned `EADDRINUSE` and two installer tests failed. Live supply and recovery evidence remain open.

- [x] Published and verified the exact-head #132 CI receipt [comment](https://github.com/williamxhero/WAG/issues/132#issuecomment-8189751122).

- [x] Published and verified the #132 ranking receipt [comment](https://github.com/williamxhero/WAG/issues/132#issuecomment-8188699074).

- [x] #132 Final local and isolated Linux verification passed. WAG CI `52537726096` and RSSHub CI `52537725903` passed at `a3196b258`.

- [x] #132 The three original 150-query profiles each gained two first-position matches. Windows and Linux passed all 30 search tests, with 12 Linux fusion checks. Additional regressions cover Chinese day and range qualifiers. Exact-head CI passed at `edf9b99b6`.

- [x] #132 Reproduced a reporting-period ranking error, then verified a synthetic SQLite-to-fusion case and ambiguity checks. The December 16 supplement changed only two news results at rank one, from 129 to 131 of 150. All 30 historical strict results and all top-ten URL sets were unchanged.

- [x] #141 Both workflows passed on `6cd1141ba`, which records the QbitAI limit and the six-journal result.

- [x] Published the six-selection comparison and verified the full [#141 receipt](https://github.com/williamxhero/WAG/issues/141#issuecomment-8184207261) against the posted text.

- [x] #141 [QbitAI first pass](docs/spec141-qbitai-20261229.md#target-observation) stopped at the fourth detail's 1 MiB limit. No retries or partial credit. The original aggregate matched. Six journals across five revisions reconciled twice with identical bytes and unchanged spool hashes.

- [x] #141 At `c26ef96f1`, full deterministic CI, both installed SPEC103 profiles and the RSSHub offline deployment passed before any live QbitAI request.

- [x] #141 Verified the 27-file QbitAI package on the target, ten isolated image fixtures, three reconciliation checks, the frozen selection and five previous journal replays. The original health database, 26 link digests and PingWest CAPTCHA stop were preserved.

- [x] Published and verified the latest receipts on [#141](https://github.com/williamxhero/WAG/issues/141#issuecomment-8183615451), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8183616537), [#159](https://github.com/williamxhero/WAG/issues/159#issuecomment-8183617762) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8183618825).

- [x] #141 At `57dafc40a` the new publisher stops and rights checks passed the full WAG run, both installed profiles and RSSHub offline deployment.

- [x] #141 [QbitAI category transport](docs/spec141-qbitai-20261229.md) passed ten networkless image tests, 71 Linux probe and three reconciliation tests, three focused Windows checks and the 32 source and candidate tests. A malformed final item or parser disagreement blocks all article reads.

- [x] #141 Bound the [three stopped handler hosts and one additional terms decision](docs/spec141-tech-news-review-20261229.md) to preflight and dispatch. All 68 Linux probe and three reconciliation tests passed. Four Windows checks verified refusal before DNS or feed work. The catalog still has 273 slots.

- [x] #141 [Checked four hosts](docs/spec141-tech-news-review-20261229.json) using ten policy and discovery reads. PingWest returned a CAPTCHA and stopped. The Xinhua statement restricts use. QbitAI explicitly publishes the category RSS link. IT Home lists a separate RSS service. None of these reads counts as a feed observation.

- [x] #141 The cross-revision verifier passed all three WAG jobs and RSSHub offline CI at `7441a64ce`, plus three offline tests and two identical reconciliations on the deployment host.

- [x] #141 [One CAC check](docs/spec141-cac-releases-20261229.md#target-observation) at `ca21e284b` returned 20/20 RSS dates and three distinct articles. All 24 requests returned 200. Three visible E2 minutes had no timezone and yielded zero qualifying hits. Production hashes and six service statuses were unchanged.

- [x] #141 [Combined four revisions](docs/spec141-cac-releases-20261229.md#reconciliation-across-four-revisions) on the target at `7441a64ce`. All five journals reproduced the original first passes. Two disconnected runs gave identical output without changing any spool file. There were 47 requests and nine distinct sampled pages.

- [x] #141 Built the [read-only reconciliation tool](docs/spec82-subscription-probe.md#reconcile-isolated-coverage-from-several-code-revisions). All three Linux archive tests and 67 probe tests passed offline. Wrong revisions, inconsistent results, repeated routes, busy logs and changed inputs fail without replacement or writes.

- [x] #141 WAG at `ca21e284b` passed the full deterministic suite, both installed acceptance jobs and RSSHub offline deployment. The same committed files passed all eight offline fixtures on the target.

- [x] #103 #108 Published and read back [the second pause test](https://github.com/williamxhero/WAG/issues/103#issuecomment-8182332543) and [installed restoration](https://github.com/williamxhero/WAG/issues/108#issuecomment-8182331800) with the production limitations.

- [x] #141 At `ca21e284b` [offline CI](https://github.com/williamxhero/WAG/actions/runs/52500297891) passed. Eight target fixtures passed with no residual containers. Verified all four previous journals, the separate CAC review and six shared health entries. The one-route preview binds a maximum of 33 HTTPS requests. No CAC feed was requested by the preview.

- [x] #141 [CAC column](docs/spec141-cac-releases-20261229.md) now checks the unique reviewed homepage destination and HTML type, charset and bytes. Passed all eight networkless image fixtures, 67 Linux probe tests, three focused Windows tests, 28 source evidence tests and four candidate tests. The ambiguous homepage caused zero column requests.

- [x] #142 #60 Updated [date accuracy](https://github.com/williamxhero/WAG/issues/142#issuecomment-8182277135) and [engine availability](https://github.com/williamxhero/WAG/issues/60#issuecomment-8182277862) with the one additional timestamp and unchanged historical reports. Verified both comments on GitHub.

- [x] #103 #108 #142 #60 Passed the full deterministic run, both installed profiles and RSSHub offline CI at `e6caf1538`. The previous `39c8c2e54` deterministic job passed but its native first-strike check failed. Both runs are preserved.

- [x] #103 [WSL diagnostic run](docs/spec103-staging-20261229.md#wsl-observation-with-clock-diagnostics) observed a 1.186181-second clock difference. Both fresh UIDs were refused during the pause. One loopback request succeeded after 3602.045 seconds. The long verifier passed and the short verifier refused the receipt. The earlier clock refusal is preserved.

- [x] #103 #108 Downloaded and checked [both installed CI artifacts](docs/spec103-staging-20261229.md#ci-receipt-and-first-strike-arithmetic) at `e6caf1538`. Both passed first-strike accounting, stopped-sender recovery and compatible restore with no additional search.

- [x] #141 Reviewed the CAC homepage and current rules. The pinned handler now submits the whole column for checking before reading articles. The eight-item offline fixture passed. An invalid final URL produced zero article reads. All 67 Linux probe tests and three focused Windows tests passed.

- [x] #103 #108 Verified [the candidate CI ZIP and four receipts](docs/spec103-staging-20261229.md#ci-receipt-and-first-strike-arithmetic) at `39c8c2e54`. The other installation failed first-strike accounting. Reproduced subtraction rounding in SQLite and checked the exact stored deadline instead. Both adjacent floats still fail. Linux passed all 13 tests and installed accounting, Windows passed 12 with one platform skip.

- [x] #108 The [second installed run](docs/spec103-staging-20261229.md#installed-coordinator-rollback) restored two distinct runtime and overlay snapshots. Both before and after restore the same ID was refused, with one search total. Core passed and public readiness stayed degraded.

- [x] #141 A 250 ms delay on the synthetic 429 reproduced the earlier fixture failure. On the same Linux loopback setup the updated test passed without changing real request deadlines.

- [x] #141 Restricted the short synthetic timeout to the slow-response case. Linux passed all 64 probe tests in a loopback-only namespace and Windows passed the focused terminal-response test. No production timeout or backoff changed.

- [x] #108 The installed candidate produced two confirmed stopped-sender cases and the expected empty-ledger refusal. Checked 627 wheel files. Linux passed 12 receipt tests and three focused deployment tests. Windows passed 11 receipt tests and skipped one Linux-only link test.

- [x] #108 The installed claim candidate passed the first full loopback run with two disposable deployments. A mismatched digest was refused. Compatible restore read the actual native config twice and a repeat read it zero times. Evidence and ledger bytes stayed fixed. Service management was simulated.

- [x] Diagnosed [ca28ea8d0 WAG CI](https://github.com/williamxhero/WAG/actions/runs/52492125848) failure. A synthetic 429 test hit the 150 ms deadline. Both installed jobs and [RSSHub offline](https://github.com/williamxhero/WAG/actions/runs/52492125831) passed. Keep the last complete CI baseline until the corrected fixture passes.

- [x] #142 Replayed the original 200 and independent 32 pages in both windows and the 78 articles against both annotations. All six report objects matched their earlier reports, including the original three unexpected verified results.

- [x] #142 #60 [Eight additional archived pages](docs/spec142-corpus-replay-20261229.md#single-layout-bulletin-diagnostic) improved from 7/8 to 8/8 for dates and status in both windows. Only one Jiemian bulletin changed. No unexpected verified results in this set. On each of Windows and Linux, 80 gateway and 27 benchmark tests passed.

- [x] Rechecked the published target receipts on [#103](https://github.com/williamxhero/WAG/issues/103#issuecomment-8180913366), [#108](https://github.com/williamxhero/WAG/issues/108#issuecomment-8180914434), [#141](https://github.com/williamxhero/WAG/issues/141#issuecomment-8180915285) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8180916049).

- [x] #103 #108 #141 `a0f5c4a0d` passed WAG deterministic, installed native, read-only candidate and RSSHub offline CI with the target expiry and library reports.

- [x] #141 Reconciled four hash-chained journals and three first-pass reports against the original 91 rows and 273 slots. Six pages were distinct. Overall E1 was zero, E2 was one, and no page verified in the rolling day.

- [x] #141 `ab1f94fd7` passed both CI workflows. The target checked the department library once at 09:09:04 UTC. All 20 RSS items had `pubDate`. Three distinct pages returned only feed claims, with zero E1, E2 or verified results. The private daemon stopped. Production state and ledger bytes were unchanged.

- [x] #103 #108 [Target natural-expiry rehearsal](docs/spec103-staging-20261229.md#deployment-host-expiry) passed after 3601.065 seconds on loopback. Both fresh UIDs were refused during cooldown with zero connections. One request succeeded after expiry. Verified the private short and long receipts in both modes. Production state and ledger hashes and six unit statuses matched before and after.

- [x] #103 Traced the [WSL expiry refusal](docs/spec103-staging-20261229.md#wsl-clock-refusal). The last worker returned `clock_error` with zero connections. A separate 120-event series measured 2.585947 seconds of drift. Added read-only expiry diagnostics. All 12 Linux verifier tests and the Windows diagnostic test passed. This is a failed expiry case.

- [x] #141 Target `ab1f94fd7` verified the archive and all 24 source files, ran all five synthetic fixtures on the pinned image and stopped the private daemon. The one-route preview is bound to three previous article digests matched to the original journals and shared health database.

- [x] #141 Added the [department library coverage check](docs/spec141-government-library-20261229.md) with a fixed HTTPS directory, an ordered three-page sample and prior URL checks. All 64 Linux subscription tests, three focused Windows tests and five pinned, networkless RSSHub fixtures passed. No live library observation yet.

- [x] #132 #138 `09700c12e` passed all three [WAG jobs](https://github.com/williamxhero/WAG/actions/runs/52482440872) and the [offline RSSHub suite](https://github.com/williamxhero/WAG/actions/runs/52482440888). The publisher audit and Tencent contract review add no live observations.

- [x] #132 [Audited all 80 publisher shortfalls](docs/spec132-archive-20261229.md#where-the-second-publisher-is-lost) on the original December 16 supplement. The 150 baseline outcomes were unchanged. Only nine queries gained a second publisher in the diagnostic union, including irrelevant hits. Linux passed 28 search, 13 ingest and 48 provider tests.

- [x] #138 [Checked Tencent's API, billing reference and SDK](docs/spec138-tencent-searchpro-response-review-20261229.md) against three stored q008/q026 diagnostics. The missing result field has no documented zero-result or billing interpretation. All 48 adapter, contract, diagnostic and HTTP transport tests passed with Git's OpenSSL on the process PATH. No new provider call.

- [x] #103 #108 Downloaded both [CI artifacts](https://github.com/williamxhero/WAG/actions/runs/52477073258) for `c76b63f69`. Verified the archive digests, installed wheel pins, two receipt files per profile and both outcome checks. The claim profile covered 627 files and native covered 614.

- [x] #103 #108 At `c76b63f69`, both installed fork profiles and the deterministic [WAG jobs](https://github.com/williamxhero/WAG/actions/runs/52477073258) passed the short cross-UID gate. [RSSHub CI](https://github.com/williamxhero/WAG/actions/runs/52477073354) also passed.

- [x] #103 #108 At 08:04 UTC the target's staged wheel passed all 11 receipt tests and the isolated short migration and pause fixture at `c76b63f69`. Verified 627 wheel files. Both fresh workers refused without sending. The service states, release state and production ledger hashes matched before and after the test.

- [x] #103 The installed candidate on Linux returned one control result, then charged one loopback CAPTCHA. Fresh UID 1000 probe and UID 999 native processes both saw the full 3,600-second pause with zero new connections or ledger changes. All 11 Linux receipt tests passed. Windows passed 10 with one POSIX-only skip.

- [x] Posted the target counter readback and unresolved Tencent narrative on [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8178370512) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8178371222) and verified both links.

- [x] #138 The live-month view and offline receipt verifier passed [WAG CI](https://github.com/williamxhero/WAG/actions/runs/52472003783) and [RSSHub CI](https://github.com/williamxhero/WAG/actions/runs/52472003778) at `2aede655f`.

- [x] #138 [Reconciled five archives and ten GitHub comments](docs/spec138-reservations-20261229.md) against every retained December day and provider. Verified all eleven comment hashes including one unallocated narrative. Linux Node 22.24.0 passed 53 tests and the offline release gate. Windows passed 34 budget/month tests and eight replay tests.

- [x] #138 At 07:12 UTC the new read-only view on the target host reported 36 December reservations across five UTC days. The private ledger hash was unchanged before and after the read. November had zero retained reservations. No statement was found in the checked billing directories.

- [x] Published and read back the review and CI results on [#141](https://github.com/williamxhero/WAG/issues/141#issuecomment-8177822431) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8177823379).

- [x] #141 At `6dc8a54fe`, [WAG reliability](https://github.com/williamxhero/WAG/actions/runs/52468775073) and [RSSHub offline deployment](https://github.com/williamxhero/WAG/actions/runs/52468775078) passed for the catalog preflight, five publisher holds and the [individual review](docs/spec141-publisher-review-20261229.md).

- [x] #141 The [offline preflight](docs/spec82-subscription-probe.md#check-the-complete-catalog-offline) identifies 18 static refusals and 73 routes requiring review, including the three prior selections. Linux passed 28 evidence, 61 probe and four candidate tests with Node 22.24.0.

- [x] #141 Added an offline 91-route preflight and the five missing publisher sampling holds. Four targeted tests passed for denial before dispatch, resume, the original denominator and consistency with the dated review.

- [x] Posted the same-archive ranking comparison on [#132](https://github.com/williamxhero/WAG/issues/132#issuecomment-8177255746) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8177256331) and read back both comments.

- [x] #132 Cross-script ranking at `e32ad2ea3` passed [all three WAG jobs](https://github.com/williamxhero/WAG/actions/runs/52465475545) and [RSSHub offline CI](https://github.com/williamxhero/WAG/actions/runs/52465475410).

- [x] #141 Checked seven exact HTTPS publishing hosts for policy links and read three policy or about pages. Two copyright statements cover four routes, PingWest supplied no usable grant, and GeekPark returned HTTP 403. No feed or article was requested. [Review](docs/spec141-publisher-review-20261229.md).

- [x] Published and read back the additional diagnostic evidence on [#141](https://github.com/williamxhero/WAG/issues/141#issuecomment-8176832590), [#142](https://github.com/williamxhero/WAG/issues/142#issuecomment-8176833272), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8176837637) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8176838474).

- [x] #141 The [three-route evidence](docs/spec141-government-news-20261229.md#live-selections) at `ee5ede1b3` passed [all three WAG jobs](https://github.com/williamxhero/WAG/actions/runs/52462907339) and [RSSHub offline CI](https://github.com/williamxhero/WAG/actions/runs/52462907419).

- [x] #132 Both 150-query archive rescoring runs completed. Control was byte-identical. With the supplementary page the only change moved the Observatory from rank 2 to rank 1, raising first-position matches from 128 to 129. Recall stayed at 135, two-publisher queries at 70 and historical strict at 30/30 with no unverified result.

- [x] #132 Linux passed 27 search, 13 ingest and 12 reprint-fusion tests under Node 22.24.0 with the cross-script preference. Strict search keeps its existing candidate and date checks.

- [x] #132 Added two targeted tests for title and body support across simplified and traditional spellings. Both passed on Windows, including a real SQLite shortlist and the Node rank fusion step. Competing title matches, alias expansions, overlapping spans, mixed scripts and strict mode cannot use the preference.

- [x] #141 [Reconciled the three selections](docs/spec141-government-news-20261229.md#reconciliation-with-the-policy-route) using the original code for each journal. The 273 slots comprise 3 observed pages, 6 missing after local admission failures and 264 unchecked. E1/E2 counts remain 0/1 and rolling-day verified stays at zero. Confirmed the isolated daemon stopped.

- [x] #141 The independent `bm` diagnostic at 06:11:04 UTC used the same ledger. Both policy digests matched and its index returned HTTP 200. Local admission stopped all detail reads (`publisher_not_admitted`). Three missing slots, no host stop and no retry. Read-only replay matched `7a5d36fa1a7e1682eb7e0edf594b67d36eee2c324fc8ae0b73d1867e528dcd08`.

- [x] #141 The `yw` diagnostic at 06:08:56 UTC read both reviewed policies and its index, all HTTP 200. Local admission stopped before any detail request (`publisher_not_admitted`). Recorded 3 missing slots, no host stop and no retry. Read-only replay matched report `ac0d7e4f2889056283490faeb541dd6e193fad16b1ace40798b47925d81c615d`.

- [x] #141 Target staging of `48d55cd61` preserved the original evidence and health ledger. Docker 29.1.3 verified the pinned Linux amd64 image. All four networkless HTTP fixtures returned 200 with 6, 8, 23 and 23 simulated reads. Fixture log SHA-256 `41351901749b9928b55eefe56d370c087a9b92cc3bedda06c261b792ee55e933`.

- [x] #141 #142 At `48d55cd61` [WAG CI](https://github.com/williamxhero/WAG/actions/runs/52459503105) passed the deterministic suite and both installed SPEC103 profiles. [RSSHub offline CI](https://github.com/williamxhero/WAG/actions/runs/52459503176) passed on the same commit.

- [x] #142 At `48d55cd61` all four [original 232-page replays](docs/spec142-corpus-replay-20261229.json) matched the previous report digests exactly. Both windows retain 215/218 dates, 229/232 statuses and the same three false-verified labels. Both independent sets remain 32/32.

- [x] #141 #142 Added [individual government news reviews](docs/spec141-government-news-20261229.md) and the [bounded operator procedure](docs/spec82-subscription-probe.md#isolated-government-news-checks). Prior article digests stop overlaps before detail reads. Head clocks remain unzoned. Linux passed 59 probe, 27 RSSHub evidence, 27 date benchmark and 66 gateway evidence tests. All four pinned Docker cases passed.

- [x] #141 Linux with Node 22.24.0 passed 59 probe tests and 27 evidence tests. Windows passed the same suites with 13 POSIX-only skips. The four networkless Docker fixtures returned 200 and read 6, 8, 23 and 23 synthetic documents.

- [x] #141 Nine targeted probe tests passed on Windows. They cover the two news routes, the existing policy route, ordered TLS reads and a normal release import without the operator-only module.

- [x] #141 The pinned networkless RSSHub app returned 200 for both synthetic government news feeds. A separate paced `/gov/cn/news/yw` run took 181.88 s for 23 synthetic reads, with every seventh read separated by at least 60 s from the first in its window. No publisher traffic.

- [x] The paired #132 archive analysis at `9f9426446` passed [all three WAG jobs](https://github.com/williamxhero/WAG/actions/runs/52453103537) and the [RSSHub offline workflow](https://github.com/williamxhero/WAG/actions/runs/52453103463).

- [x] Published the paired retrieval, live feed and historical date evidence to [#132](https://github.com/williamxhero/WAG/issues/132#issuecomment-8174908640), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8174918885) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8174920255).

- [x] #132 [December 16 paired replay](docs/spec132-archive-20261229.md#december-16-supplement-at-a-common-clock) with the archived Observatory page raised top-ten hits from 134 to 135 of 150. First-position matches stayed at 128 and two-publisher queries at 70. All 15 missing targets were traced to expiration, identity, body or capture limits. No network requests were made.

- [x] At `b22969b73` both CI workflows passed. [#141](https://github.com/williamxhero/WAG/issues/141#issuecomment-8174652696) and [#142](https://github.com/williamxhero/WAG/issues/142#issuecomment-8174653670) have the new live and historical evidence, respectively.

- [x] #142 [Current gateway replay](docs/spec142-corpus-replay-20261229.md#frozen-mcp-regression) matched the historical query verdicts and result sets. Cold and shared coverage were 24/30 and 25/30 with 0 unverified rows. All 91 rows had complete diagnostics. The 78-page study overlaps the calibration set by 67 pages and contributes no new independent scores.

- [x] #141 [First live RSSHub check](docs/spec141-government-coverage-20261229.md#first-live-observation) on the target yielded 3/3 items with pubDate, 1/3 E2 publication dates and 0/3 verified in the rolling day. Seven publisher reads and one isolated feed call returned HTTP 200. Journal replay reproduced the report byte for byte. No subscription was enabled.

- [x] #142 Recovered the original 200 calibration and 32 holdout pages. All 232 HTML hashes matched. Each window scored 215/218 exact dates, 229/232 statuses and three unexpected verified results against the original labels. The 32 independent pages all passed. Frozen strict-day MCP captures at `14401f6` rescored at 24/30 cold and 25/30 shared, with zero unverified rows in both.

- [x] #141 [Single-route isolation and access review](docs/spec141-government-coverage-20261229.md) completed. The networkless pinned app returned HTTP 200 for HTML and JSON fixtures, with three articles from each. Linux passed 55/55 probe tests. Windows passed 42 and skipped 13 POSIX cases. All 27 RSSHub evidence tests passed. The private check requires an exact selection digest and rechecks site rules before discovery.

- [x] #103 #141 At `82d335ccd`, the WAG test suite, both installed SPEC103 profiles and the pinned RSSHub offline workflow passed. The protected production release is unchanged.

- [x] #141 Both workflows passed at `4f0598d6a`. Published the offline handler and route-specific coverage results on [#141](https://github.com/williamxhero/WAG/issues/141#issuecomment-8172907178) and reported the isolated native startup on [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8172907921).

- [x] #103 #108 [Isolated target-host startup](docs/spec103-staging-20261229.md#isolated-native-startup) passed both native UID checks and reversible settings and uWSGI projections. Startup refused a masked ledger. With the original lock and read-only canonical state, native admission was available and the candidate returned HTTP 200 on loopback. The release state remained unchanged.

- [x] #141 [One-shot coverage limits](docs/spec82-subscription-probe.md#limit-one-shot-coverage-for-reviewed-routes) now bind the iFanr digest and latest government policy feed to separate queries. All 50 Linux tests passed with Node 22.24.0. The pinned RSSHub container produced 21 offline observations. From 24 simulated digest entries it emitted 20 by default and three with the limit. Scheduled collection and snapshots reject the option. No route was enabled.

- [x] #103 #108 Published the target staging and rollback results on [#103](https://github.com/williamxhero/WAG/issues/103#issuecomment-8172570698), [#108](https://github.com/williamxhero/WAG/issues/108#issuecomment-8172569631) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8172571408) after all checks passed at `58ceaec5b`.

- [x] #108 [Target-host offline rollback rehearsal](docs/spec103-staging-20261229.md#rollback-rehearsal) passed 12 deployment cases and one CLI diagnostic test after isolating uWSGI settings. Both an inaccessible fixture and a path-only CLI remain fatal. The host used synthetic services and empty mount points for the production artifact store and ledger. The live rollback gate stays open.

- [x] #103 #108 [Target-host staging](docs/spec103-staging-20261229.md) reproduced the approved wheel in a network namespace. Both entry points produced identical projected manifests, all 5,116 installed files and modes matched, and both staged validator and parser checks passed. The compatibility entry now delegates to the offline builder. All 13 staging tests passed on Windows and Linux. No production activation or search occurred.

- [x] #132 [Replayed 150 queries after publication-based expiration](https://github.com/williamxhero/WAG/issues/132#issuecomment-8171675293) using a private copy of the candidate index. Three old Jiemian pages expired. Thirteen top-ten sequences changed, with 138 top-ten hits, 132 first hits, 70 two-publisher queries and 30 verified historical queries unchanged. No unverified strict results appeared.

- [x] #60 [All seven fork checks](https://github.com/williamxhero/searxng-ex/actions/runs/52430824352) and both WAG installed profiles passed for the new [candidate](https://github.com/williamxhero/WAG/actions/runs/52431275686/job/162191105741). Updated [#60](https://github.com/williamxhero/WAG/issues/60#issuecomment-8171512488), [WAG #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8171513043) and [SearXNG #32](https://github.com/williamxhero/searxng-ex/pull/32#issuecomment-8171511766).

- [x] #60 [SearXNG config probe](https://github.com/williamxhero/searxng-ex/commit/dac58e082e7294979a4a6e23b9249b53fadd41ca) validates the installed files once per successful read. The synthetic descriptor median fell from 28.63 to 17.76 ms over ten reads per build after one warmup. All 46 transport tests and [offline protection](https://github.com/williamxhero/searxng-ex/actions/runs/52430824352/job/162189577280) passed. Two depth-one builds produced the same wheel hash, all four engine source hashes matched, and 11 Linux wheel tests passed. Production latency remains unmeasured for this change.
- [x] Published the archive comparison on [#60](https://github.com/williamxhero/WAG/issues/60#issuecomment-8171400707), [#142](https://github.com/williamxhero/WAG/issues/142#issuecomment-8171401282), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8171401746) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8171402293).

- [x] #60 #82 #142 [Archived article diagnostics](docs/spec142-visible-20261229.md) found 8/78 publication instants, up from 5/78, with three corroborated Jiemian timestamps. All 65 local evidence tests passed. Independent evaluation and live search coverage remain open.

- [x] #142 Fixed the [ade28e22e CI failure](https://github.com/williamxhero/WAG/actions/runs/52425640451/job/162172319296) in the subscription inventory caller. Coverage-only inputs omit the accuracy summary. All 4 candidate and 27 date tests passed locally.
- [x] #60 [Target readiness observations](docs/spec60-readiness-20261229.json) over 60 seconds showed 13 HTTP 503 responses with healthy core and public status unchecked, across five distinct checks. Two additional uncached observations found configuration reads of 1693–1739 ms and cumulative snapshot times of 2581–2628 ms. No new search was requested.
- [x] #108 [Published C3, C4 and C6 evidence](https://github.com/williamxhero/WAG/issues/108#issuecomment-8170654611). Full tests passed for [rollback](https://github.com/williamxhero/WAG/actions/runs/52424632994) and [receipt verification](https://github.com/williamxhero/WAG/actions/runs/52425264238).

- [x] #142 Added frozen-host date accuracy and excluded-page counts alongside overall and WeChat statistics. All 27 offline date tests passed, including the exact 95% threshold, a below-threshold case, absent labels and off-list publishers. [Scoring notes](docs/spec82-subscription-probe.md). Real independent labels and strict-day coverage remain outstanding.

- [x] #108 AC-C3/C4 The installed receipt verifier now checks the two-process claim race, interrupted claims, preflight refusal and four timeout stages, including retained charges and zero repeats. All 11 Linux verifier tests passed. Rechecked both downloaded wheel profiles from [05c625c65](https://github.com/williamxhero/WAG/actions/runs/52422635912) and [19dd640e9](https://github.com/williamxhero/WAG/actions/runs/52424632994) with the stricter verifier.

- [x] [#107 closed](https://github.com/williamxhero/WAG/issues/107#issuecomment-8170329431) after B1 through B9 verification at `05c625c65`. All 34 suite receipts match the candidate tree. Both installed wheel profiles passed. [#103](https://github.com/williamxhero/WAG/issues/103#issuecomment-8170340597), [#159](https://github.com/williamxhero/WAG/issues/159#issuecomment-8170341201) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8170341893) updated.

- [x] #108 AC-C6 Five Linux CLI rollback tests passed locally on Node 22.24.0. Repeating a compatible restore preserved both the current release and a later pending transaction byte for byte. Repeating a held restore preserved the holds and journals before reconciliation of the simulated unknown claim. Neither repeat added service or health commands. Production rehearsal remains open.

- [x] #107 B5 Added authenticated MCP checks for an unknown ID and a naturally expired, unused synthetic ingress. Both require a typed refusal with zero new searches, connections and charges. The receipt verifier rejects missing evidence and five incorrect fields. Local wheel tests passed 10 with one Linux-only skip. Installed verification is tracked by [PR checks](https://github.com/williamxhero/WAG/pull/385/checks).

- [x] #132 [Reviewed both publisher-count regressions](https://github.com/williamxhero/WAG/issues/132#issuecomment-8169704331) across 328 archived pages. Each project and qualifier combination matched one page. Rust subtyping coverage remains unconfirmed. [Method and input hashes](docs/spec132-archive-20261229.md#review-of-the-two-publisher-count-losses).

- [x] #141 [Target-host offline Docker deployment](https://github.com/williamxhero/WAG/issues/141#issuecomment-8169607198) passed at `31a12b3b9`. The isolated container returned HTTP 200 and rendered the Chromium fixture. All 91 route patterns matched, including 11 with multiple matches. The temporary daemon stopped and its image cache was removed. No subscription was enabled.
- [x] #138 Corrected the canary accounting in the original GitHub receipts on #138, #74, #82, #159 and PR #385.

- [x] #138 Reconciled all five reports with `node scripts/spec138-replay.mjs`. The 16 hourly groups contain 15 dispatches and three unsent observations. Three legacy IDs remain separate. The replay checks provider daily/monthly calls, reservations, dates and unique IDs. All 33 local replay, quality and HTTP transport tests passed.
- [x] #103 Downloaded and checked both installed profiles at `4b19b5c95`. [Cross-repository evidence](https://github.com/williamxhero/WAG/issues/103#issuecomment-8169493609).

- [x] #141 The RSSHub offline Docker deployment workflow passed at exact head `f924b8ed5` in [run 52407558697](https://github.com/williamxhero/WAG/actions/runs/52407558697). It verified the pinned image, no-network/no-port/no-mount isolation, health endpoint and bundled Chromium while preserving disabled routes. [Issue evidence](https://github.com/williamxhero/WAG/issues/141#issuecomment-8168276215). Persistent deployment, route permission and first live subscription remain open.

- [x] #138 Recorded four canary invocations and one dispatch per provider on the target host using the shared budget ledger. Baidu and Aliyun each returned 10 results. Tencent returned invalid response without `Response.Pages`. The ¥10 cap ledger rose from ¥0.42 to ¥0.46 in reservations. Baidu was invoked again after resolving a preflight dependency failure. Tencent sampling stopped again after this independent request. Canary flags were process-local. Tariffs remain unverified. [Receipt](docs/spec138-provider-single-call-20261229.json), [summary](docs/spec138-provider-single-call-20261229.md), [issue evidence](https://github.com/williamxhero/WAG/issues/138#issuecomment-8168051585), [#74](https://github.com/williamxhero/WAG/issues/74#issuecomment-8168113327), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8168113831). Release-bound P1 evaluation, relevance/date quality, hourly coverage and settlement remain open.

- [x] #138/#74 Tencent diagnostics now preserve typed transport failures through the provider adapter. Added assertions for missing `Pages`, missing response version and rate limiting, including redaction and exactly one send. The focused Tencent test passed, and the 87 provider routing, budget and diagnostic tests passed locally.

- [x] Tencent typed failure propagation fix `2c68dac6a` is pushed to PR #385. Local provider tests passed. The original TLS assertion failed in CI and was corrected in the next revision. [#138 evidence](https://github.com/williamxhero/WAG/issues/138#issuecomment-8168610732), [#74 evidence](https://github.com/williamxhero/WAG/issues/74#issuecomment-8168611466).

- [x] Updated the existing TLS integration expectation to require `provider_version_mismatch` after typed transport failures began propagating through the adapter. All 87 provider routing, budget and contract tests plus the focused transport test passed locally. Follow-up `f1aba672f` passed CI.

- [x] Exact-head WAG deterministic tests and both installed SPEC103 profiles passed at `f1aba672f` in [run 52415030694](https://github.com/williamxhero/WAG/actions/runs/52415030694). The RSSHub offline workflow passed at the same head in [run 52415030685](https://github.com/williamxhero/WAG/actions/runs/52415030685). [Published provider evidence](https://github.com/williamxhero/WAG/issues/138#issuecomment-8169205711).

- [x] #138 Compared the stopped Tencent response with the pinned public SDK model without another provider request. `Pages` is an optional slice in the generated model, but the SDK does not define whether absence means empty results or invalid response. Recorded the unresolved distinction in [the review](docs/spec138-tencent-searchpro-response-review-20261229.md) and published it to [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8169307423) and [#74](https://github.com/williamxhero/WAG/issues/74#issuecomment-8169307930). Keep the failed observation and classification unchanged until owner/provider-supported semantics are available.

- [x] #107 Exact-head offline acceptance at `f924b8ed5` passed the full deterministic job, both installed SPEC103 profiles and the read-only claim-candidate profile in [run 52407558647](https://github.com/williamxhero/WAG/actions/runs/52407558647). Both receipts verified against their pinned wheels and fork commits. B8 unauthenticated calls returned 401 before ingress consumption. [Issue evidence](https://github.com/williamxhero/WAG/issues/107#issuecomment-8168046349). Production lifecycle and live-quality requirements remain open.

- [x] #107 Added an unauthenticated MCP call while a synthetic claim is committed and unused. The fixture requires HTTP 401, unused ingress, no backend transaction and no repeat search. Both installed profiles passed the B8 assertion at f924b8ed5.

- [x] #107 B4 refusal matrix now checks MCP plus evaluator retries and an active provider/GDELT fallback path. Windows focused run passed 71 with two platform skips. Linux also requires the missing descriptor refusal. Moved the #60 publication-date regression out of the six-case challenge loop.

- [x] #107 Implemented installed-wheel checks for the Quark 900-second challenge, persistent pause floor, multi-address dispatch, CONNECT timeout charging and shared category rate limit. Receipt validation rejects six corrupted fields. Local isolated Linux tests passed. Downloaded and verified both [installed CI receipts](https://github.com/williamxhero/WAG/actions/runs/52406883128) at 7538eb277. Each showed six connections and six charges, 1800 seconds of suspension and a refusal on the seventh cross-category request. Both CONNECT timeouts and the candidate TLS timeout preserved their single charge.
- [x] #107 Both previous wheels stalled on silent TLS handshake cleanup in run 52404561993. Reproduced locally with Python 3.12. Fixed in SearXNG b1ab61229. All 46 local transport tests passed. The installed candidate completed both stalled TLS and CONNECT within the deadline tolerance. Each retained one unfinished charge and denied admission. The previous native baseline remains pinned and only exercises the CONNECT timeout.

- [x] #107 [Native and claim receipts](https://github.com/williamxhero/WAG/issues/107#issuecomment-8167095589) at 0765e3026 verified against both pinned wheel hashes and fork commits. During parse after supervisor exit both returned lock_busy. After worker exit both retained one unfinished row and refused native admission with unfinished_attempt. [PR update](https://github.com/williamxhero/WAG/pull/385#issuecomment-8167096450) includes [#138 offline replay](https://github.com/williamxhero/WAG/issues/138#issuecomment-8166927454).

- [x] #107 Added synthetic crash checks in ee6db5138 for lock ownership during parse and unfinished reservations after worker exit. Receipt validation rejects swapped refusals or an incorrect row count. Local wheel tests passed 10 with one skip. Both Linux profiles passed the crash assertions but failed the subsequent positive probe in run 52402903861. A second run reproduced the failure in isolation. Restored the UTF-8 query and redaction assertion damaged by a Windows encoding conversion. Both Linux profiles passed after the fix at 0765e3026.

- [x] #138 Reproduced both published hourly summaries with LF-normalized source hashes. For the first four reports, the 13 buckets include 12 dispatches and two unsent refusals. Three legacy IDs without schema/start time are listed separately. No new calls or billing evidence.

- [x] #60 Preserved search-layer failure diagnostics across the real MCP tool boundary. A focused fixture forced an empty first pass and a filtered fallback with an unresponsive engine. The caller received the filtered count/reason, dropped time-range warning and engine timeout classification. Passed all 19 runnable tests in `gateway/server-search.test.mjs`, with two release cases skipped on Windows.

- [x] #107 [Both installed profiles](https://github.com/williamxhero/WAG/actions/runs/52395040030) at 6b809f1d1 rejected three duplicate MCP calls across two live gateways during one admitted synthetic release. Only one backend search occurred. Both profiles also passed native initialization and network helper counts.

- [x] #107 [Installed native job](https://github.com/williamxhero/WAG/actions/runs/52394512721/job/162067198526) passed the call counters at c708bcc02. The release search exercised the network observer. Each readiness phase ran one native config handler and zero monitored engine initialization or network helper calls.
- [x] #107 Extended the in-flight duplicate MCP check to two live gateway processes and three clients. Both installed profiles reject all three duplicate calls. The shared-limit checks, baseline replay and full deterministic test job passed in [run 52396680735](https://github.com/williamxhero/WAG/actions/runs/52396680735).

- [x] #107 [Both installed profiles](https://github.com/williamxhero/WAG/actions/runs/52393681379) passed the overlapping worker check at 5631de42b. Each phase recorded one config read, one crawler readiness request, three Playwright requests including two shell checks, and zero new searches or public connections. Both fresh workers reported HTTP 200. After natural expiry the remaining worker reported 503, core-only exit 0 and full exit 1. Isolated loopback only.

- [x] #107 Added an installed readiness check for two simultaneously running gateway processes sharing one native ledger. Each worker runs core-only and full checks against its own cache. The receipt verifier requires positive config, Crawl4AI and Playwright counts alongside zero public traffic. All 11 Linux receipt tests passed. Installed execution is tracked separately in PR CI.

- [x] #142 Added [date mismatch diagnostics](docs/spec132-archive-20261229.md#publication-metadata-diagnostic-for-142) and verified identical existing scores on 150 archived pages. All 48 mismatches concerned precision. Passed 26/26 benchmark tests. No independent labels added.

- [x] #132/#82 Diagnosed all eight retained misses in the [paired retrieval experiment](docs/spec132-archive-20261229.md#paired-retrieval-experiment). Rebuilt all 328 archived pages, ran both 150-query arms and verified 30/30 historical dates with the candidate. Search tests passed 25/25 and evidence tests 37/37. Vocabulary remains opt-in.

- [x] #132/#142 Recovered the 328-document archive, verified both historical MCP capture hashes and completed the [golden v2 replay](docs/spec132-archive-20261229.md). Local top ten 130/150, first 124/150. All 30 historical queries matched the expected URL and date with zero unverified results. Only three had two publishers. Scored 30 distinct historical HTML labels separately. Live coverage and independent date evaluation remain open.

- [x] #141 Full catalog and policy-bound probes now reject RSSHub feed redirects. The known daily redirect consumes no requests. A loopback test confirms another handler receives no request on initial collection or resume, with six sample slots retained for two routes. All 48 Linux probe tests and 27 source evidence tests passed. No live feed was requested.

- [x] #142 Confirmed the [National Bureau of Statistics terms page](https://www.stats.gov.cn/wzgl/202302/t20230217_1912857.html) shows 2022-09-02 despite a 2023 URL. The same page SHA-256 `fcb330d080046d9700e53c9a6416b3a97ca52a5cea770e7d467c2ea98589b5fe` produced unknown before the fix and out_of_window afterward for calendar_today. Rolling 24h remains unknown without a timezone. Passed 36 extraction and 25 benchmark tests. This diagnostic contributes no formal labels or RSSHub permissions.

- [x] #142 Generated the private [50-domain evaluation cohort](docs/spec142-ranked-host-audit-20261229.md) from 56 ranked matches across 62 candidate domains. The benchmark accepted the frozen array. Four domains overlap the 84 Chinese reference queries. Keep WeChat separate.
- [x] #108 Verified actual substitution of a historical manifest is refused before execution. The Linux release suite passed nine tests with one optional skip.

- [x] #108 Added [inspect-current-claim](docs/spec103-operations.md) to bind read-only inspection to the committed release. Offline Linux release tests passed 8 with one optional browser skip. Exact-head native and claim-candidate CI passed at 92d80dabe. The new coordinator command has not been deployed. A read-only snapshot lacks public evidence.
- [x] #108 Reconciled committed release `9ce9277567dd47ad9d9d3d8f24c48d21` using its pinned review.json SHA-256 `d68a869c89225fc49c7f02ad846a69fc8a6b1ea7d8ca738429e51474d6379085`. The installed SearXNG revision matches PR #32. Native claim complete, ingress consumed, boot matches, evidence stale. Original search recorded one backend transaction, six results and partial protection. Bing cooldown contributed zero reservations and does not block. Yandex succeeded with six results. All six lacked publication dates. No replay. Corrected 11 comments in place.

- [x] #138 Saved the refused q008 canary row and [reproducible offline classification](docs/spec138-provider-observation-refusal-20261229.md). Aggregation records one not-attempted decision with no success or latency denominator. Sampling stopped without changing flags. Published to [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8162730258), [#74](https://github.com/williamxhero/WAG/issues/74#issuecomment-8162730924), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8162731514) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162732744).

- [x] #108 Historical manifest only. The older registry failed contract_meta validation at ledger.py:536. The committed release uses a different registry and passed read-only inspection. Published to [#108](https://github.com/williamxhero/WAG/issues/108#issuecomment-8162542208), [#107](https://github.com/williamxhero/WAG/issues/107#issuecomment-8162542963), [#103](https://github.com/williamxhero/WAG/issues/103#issuecomment-8162543688), [#60](https://github.com/williamxhero/WAG/issues/60#issuecomment-8162544468), [#159](https://github.com/williamxhero/WAG/issues/159#issuecomment-8162545339) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162546257).

- [x] #108 Inspected the historical release ID `a34d9d189f0c4dfcbc3671739d36b0eb` through the documented read-only adapter. It returned `schema_error` and established no claim state. No direct ledger access, mutation or replacement ID was used. Published to [#108](https://github.com/williamxhero/WAG/issues/108#issuecomment-8162255734), [#107](https://github.com/williamxhero/WAG/issues/107#issuecomment-8162256309), [#103](https://github.com/williamxhero/WAG/issues/103#issuecomment-8162256953), [#159](https://github.com/williamxhero/WAG/issues/159#issuecomment-8162257614) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162258242).

- [x] #60/#103/#107/#159 Read-only target healthcheck on 2026-12-28 19:39 UTC. Core checks passed. SearXNG search and egress remained not_checked/evidence_unknown, so readiness returned 503. No search or release check was sent. Published to [#60](https://github.com/williamxhero/WAG/issues/60#issuecomment-8162118565), [#107](https://github.com/williamxhero/WAG/issues/107#issuecomment-8162119416), [#103](https://github.com/williamxhero/WAG/issues/103#issuecomment-8162120127), [#159](https://github.com/williamxhero/WAG/issues/159#issuecomment-8162121010) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162121772).

- [x] Exact-head checks passed at `b64a4cc215a319eefada80866a23c292b82f5fb6`: full WAG CI [52368077599](https://github.com/williamxhero/WAG/actions/runs/52368077599) and RSSHub offline [52368077590](https://github.com/williamxhero/WAG/actions/runs/52368077590). Results are recorded on [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8162052844), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8162053368) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8162054414).

- [x] #138 Updated the [Tencent response diagnostic contract](docs/spec82-tencent-response-diagnostics.md) to match the closed response-field allowlist and query-echo boolean. Missing `Pages` remains fail-closed. The live Tencent root cause is still unknown.

- [x] Exact-head WAG reliability run [52364286879](https://github.com/williamxhero/WAG/actions/runs/52364286879) and RSSHub offline run [52364286944](https://github.com/williamxhero/WAG/actions/runs/52364286944) passed at `4023bc003fd18c25f72e204b3427be9a53ef7e5c`. Recorded to [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8161519557), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8161520172) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8161520874). Provider production quality and settlement remain open.

- [x] Published the Tencent diagnostic guard and focused 33/33 contract, adapter and canary regression result to [#138](https://github.com/williamxhero/WAG/issues/138#issuecomment-8161088482), [#82](https://github.com/williamxhero/WAG/issues/82#issuecomment-8161089337) and [PR #385](https://github.com/williamxhero/WAG/pull/385#issuecomment-8161090141).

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
- [x] #60/#74 Bounded production sampling on `yosef-server` ran 20 authenticated protected searches. p50 was 1.751s and p95 was 2.446s. Five calls returned partial results from Yandex only, then Yandex entered `engine_rate`; Bing remained in cooldown for all 20 calls. Zero queries had two responsive engines, so the quality gate correctly failed. Receipt: `docs/spec60-production-sampling-20261230.json`.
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

## Open issues

- [ ] [#103 Shared outbound protection and persistent CAPTCHA pause](https://github.com/williamxhero/WAG/issues/103) — The [deployment host](docs/spec103-staging-20261229.md#deployment-host-expiry) and [second WSL run](docs/spec103-staging-20261229.md#wsl-observation-with-clock-diagnostics) passed cross-UID persistence and natural expiry in isolation. The first WSL clock refusal remains recorded. Authenticated public MCP, live parser behavior and production persistence remain open.
- [ ] [#108 Conservative migration, one-shot release check and compatible rollback](https://github.com/williamxhero/WAG/issues/108) — [Installed rollback](docs/spec103-staging-20261229.md#installed-coordinator-rollback) restored both changed snapshots and preserved the consumed release through two CLI restores. The systemd boundary was simulated. Production migration, compatible restart and positive release gates remain. The one authorized Release Check is consumed.
- [x] #108 Fixed a recovery-wrapper gap at `14f3f96bc`: terminated-sender now binds the validated `unfinished_attempt` poison selection and clears it atomically with the terminated attempts. The Linux maintenance suite passed 34 tests with 3 designed skips. The installed production release still needs normal release lifecycle adoption before this fix is active.
- [ ] [#132 P0 evaluation and deliverables](https://github.com/williamxhero/WAG/issues/132) — The [December 16 archive](docs/spec132-archive-20261229.md#reporting-periods-in-news-titles) now scores 135/150 top-ten and 131/150 first-position label matches. Two representative publishers are present for 70/150. The separate recall diagnostic still leaves at least eleven short of 90 even if every prospective gain were relevant. Add independent, relevant sources and combine the 30-query historical replay with 120 protected live queries and human review. Preserve quarantined batches.
- [ ] [#138 P1 evaluation and deliverables](https://github.com/williamxhero/WAG/issues/138) — [December counter review](docs/spec138-reservations-20261229.md) accounts for 36 reservations and ¥0.46 through 07:12 UTC. One narrative lacks a distinct ledger movement. The five archived reports contain 18 sends, including three without start times. [Latest sample](docs/spec138-provider-single-call-20261229.json) returned 10 results each for Baidu and Aliyun and another Tencent invalid response. [Response.Pages](docs/spec138-tencent-searchpro-response-review-20261229.md) is unresolved. Release-bound supply, quality, complete hourly observations, Tencent success and authentic monthly settlement within ¥10 remain open.
- [ ] [#141 RSSHub deployment and first subscriptions](https://github.com/williamxhero/WAG/issues/141) — [Target deployment](https://github.com/williamxhero/WAG/issues/141#issuecomment-8169607198), candidate YAML and [six one-time selections](docs/spec141-qbitai-20261229.md#reconciliation-across-five-revisions) are recorded. Three feeds supplied nine distinct pages. Two news routes failed admission and QbitAI hit the byte limit. The 85 unchecked routes include [22 enforced static refusals](docs/spec141-tech-news-review-20261229.md#host-scope) and 63 requiring individual review. The 36Kr hot-list WAF challenge hold is now encoded as `waf_challenge_hold` in preflight at `c6b2929b8` ([receipt](https://github.com/williamxhero/WAG/issues/141#issuecomment-8208673860)). Preflight reports 23 refusals and 68 review-required routes across 273 sample slots. All remaining unchecked slots stay in the denominator. No scheduled subscription is active.
- [ ] [#142 P2 date evaluation and deliverables](https://github.com/williamxhero/WAG/issues/142) — [Original-label replay](docs/spec142-corpus-replay-20261229.md) covers 15/50 frozen hosts with dated pages, 77/80 correct, including only nine independent target pages. Three extra verified outcomes stem from corroborated publisher timestamps. Retain the original scores. Independent host and WeChat coverage and a current protected strict-day result ≥80% with zero unverified rows remain open.
- [ ] [#60 Engine availability, readiness stability and publication dates](https://github.com/williamxhero/WAG/issues/60) — MCP surfaces filtered results, fallback time-range status and engine failure classes. [One additional archived bulletin](https://github.com/williamxhero/WAG/issues/60#issuecomment-8182277862) now has a verified instant. SearXNG PR #32 is ready for code review ([receipt](https://github.com/williamxhero/WAG/issues/60#issuecomment-8206151106)); the local search and pool regression passed 70/70 ([receipt](https://github.com/williamxhero/WAG/issues/60#issuecomment-8206331240)). Verify two independent engines on ≥80% of ≥20 protected queries, p95 ≤4s, production readiness and publication-date coverage.
- [ ] [#74 Engine supply governance and breaker/cooldown](https://github.com/williamxhero/WAG/issues/74) — Three provider dispatches are summarized [here](docs/spec138-provider-single-call-20261229.md). Typed Tencent transport failure propagation passed full exact-head CI ([receipt](https://github.com/williamxhero/WAG/issues/74#issuecomment-8169206507)). Local engine-health and search tests passed 70/70 ([receipt](https://github.com/williamxhero/WAG/issues/74#issuecomment-8206331762)). Provider-specific live paired supply, latency, breaker and recovery evidence remain. Cooldowns do not count as quality passes.
- [ ] [#82 Chinese-first search supply enhancement](https://github.com/williamxhero/WAG/issues/82) — Three q026 provider dispatches are [recorded here](docs/spec138-provider-single-call-20261229.json), including a Tencent failure after an earlier sampling stop. Parent SPEC thresholds remain: gateway success ≥99%, two independent sources ≥60% of queries, recall@10 ≥70%, first-result relevance ≥80%, strict-day ≥80% verified coverage, date-label accuracy ≥95%, and public-account query hits ≥60%.
- [ ] [#159 End-to-end delivery and mainline integration](https://github.com/williamxhero/WAG/issues/159) — WAG head `8ee38a702` passed the full test and both installed-profile jobs, plus the RSSHub offline job ([receipt](https://github.com/williamxhero/WAG/issues/159#issuecomment-8206151567)). SearXNG PR #32 is ready for code review. Production lifecycle, provider quality, source permission, mainline merge and release gates remain before closure.

## Pull requests

- [ ] [WAG PR #385](https://github.com/williamxhero/WAG/pull/385) remains draft/open. At `6cd1141ba`, full deterministic WAG, both installed SPEC103 profiles and RSSHub offline all passed. [B closed](https://github.com/williamxhero/WAG/issues/107#issuecomment-8170329431). Three provider canaries are recorded. Production, quality, source-permission and owner gates remain.
- [ ] [SearXNG PR #32](https://github.com/williamxhero/searxng-ex/pull/32) is open and ready for code review at `dac58e082`. [All seven fork checks](https://github.com/williamxhero/searxng-ex/actions/runs/52430824352) and WAG candidate installation passed. It is not merged or deployed. Production quality remains open.

## Guardrails

- Bing cooldown does not block development or unrelated engine evaluation. Keep it as a partial observation and do not count it as quality success.
- Preserve stopped-batch markers and consumed release records. No retry, replacement identity, ledger edit or protection bypass.
- Do not enable RSSHub routes without source-specific permission and exact route policy review.
- Preserve existing untracked workspace artifacts. Update this file after every evidence or issue-state change.
