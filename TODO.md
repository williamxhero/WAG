# WAG issue delivery TODO

Last verified 2026-12-28. GitHub is the source of truth for issue and PR state. This file tracks the open delivery scope and the evidence still needed to close it.

Issue count: #129 is closed; 11 related issues remain open (1 of 12 closed).

Latest provider budget snapshot: after the 2026-12-28 three-provider one-shot canaries, the target ledger reported 31 cents reserved for December against the 1000-cent cap. Breakdown: Baidu 6 calls / 0 cents, Aliyun 7 calls / 7 cents, Tencent 8 calls / 24 cents. The observations added 4 cents. These are WAG reservation totals, not provider billing settlement or P1 quality acceptance.

## Completed work

- [x] #129 ChinaSo route split and offline Docker acceptance. Issue closed.
- [x] WAG `e956ebb55f38cafce751e7cef064bbcad1a7d368` passed reliability run [52280304332](https://github.com/williamxhero/WAG/actions/runs/52280304332), including deterministic tests and both SPEC103 native jobs.
- [x] SearXNG PR #32 exact head `024923981a6bc561fa84aed7d0653eea14e3e4e7` has green checks. WAG native CI built and exercised its pinned wheel.
- [x] One protected release check was executed and retained. It returned partial results, Bing cooldown, and date coverage 0/6. Egress HEAD was not sent under the quality-failure rule. This is a recorded attempt, not a passing release gate.
- [x] Reconciled RSSHub review coverage against the pinned source map: 63 publisher hosts and 91 routes, with 15 hosts reviewed across 17 terms pages. The remaining 48 hosts and 70 routes lack a terms-page decision. All routes remain disabled.
- [x] RSSHub source evidence integrity tests passed 13/13.
- [x] #141 exact-route robots review now binds 13 routes to pinned RSSHub handler hashes. The Bilibili hot-search/popular, Xueqiu hot, and PBC contact route paths are covered by saved wildcard-denial responses. All four routes remain disabled. RSSHub evidence suite passes 13/13.
- [x] #132 capture tooling now continues only when Bing is the sole refused engine and its reason is `cooldown`, with all other engines successful or skipped. These replies remain partial and do not earn strict-day verified credit. Local capture, evidence, fusion, RRF, gateway-benchmark, and date-benchmark tests pass (80 Node tests and 60 Python tests).
- [x] #60 diagnostic fields are already forwarded and covered by code tests. Live supply and publication-date measurements remain outstanding.
- [x] #60 read-only readiness window: 31 authenticated `/readyz` GETs over 60.003 seconds against target release `runtime-nn8hxiti` / release ID `9ce9277567dd47ad9d9d3d8f24c48d21`, reviewed WAG revision `10a7fe2f1063b1d496dc8d5bdb0aa4b4c8aed319`. All 31 returned HTTP 503 with `core_ok=true`, `public_connectivity_ok=false`, `status=degraded`; zero transport errors. The exact target readiness/server files match the tested `e956ebb` files. This was stable degraded readiness, not public readiness. No search or egress request was sent. Sanitized row digest `86598f834a0c302dde16df31ef4ca6f14c37f4136c20967b7513ad866f6ff646`.

## Open issues

- [ ] [#103 Shared outbound protection and persistent CAPTCHA pause](https://github.com/williamxhero/WAG/issues/103). Exact-head installed-native evidence passes. Production shared-protection and durable CAPTCHA acceptance remain unverified.
- [ ] [#107 Zero-search core readiness and typed protection refusal](https://github.com/williamxhero/WAG/issues/107). CI covers the engineering path. Production lifecycle evidence remains incomplete.
- [ ] [#108 Conservative migration, one-shot release check and compatible rollback](https://github.com/williamxhero/WAG/issues/108). Disposable migration and CI pass. The consumed release attempt must remain unchanged. Existing acceptance notes prohibit issuing a new release ID to replace it.
- [ ] [#132 P0 evaluation and deliverables](https://github.com/williamxhero/WAG/issues/132). Need the full 150-query golden-set report and threshold calibration. Existing route samples are partial and do not include strict-day page evidence.
- [ ] [#138 P1 evaluation and deliverables](https://github.com/williamxhero/WAG/issues/138). Provider contract and offline budget gates pass. Added one bounded live canary per provider on 2026-12-28. Baidu and Aliyun each returned 10 results. Tencent again returned `invalid_response` because `Response.Pages` was absent. Evidence is in `docs/spec138-provider-live-observations-20261228.md/json`. The single samples do not satisfy P1 quality evaluation, and month settlement evidence is incomplete.
- [ ] [#141 RSSHub deployment and first subscriptions](https://github.com/williamxhero/WAG/issues/141). Docker and candidate YAML checks pass. Review the remaining 48 publisher hosts and 70 routes. Exact-route robots evidence now covers 13 routes, including four paths explicitly denied by applicable wildcard groups. Thepaper legal declaration text was retrieved from the correct `api.thepaper.cn` host (HTTP 200, with 11,828 UTF-8 content bytes and stable body SHA-256 `b470df21994d335756fb37e5c616d95bc0c3f752d199bfeabd8f55021a997568` (the response-level `time` field is volatile)). It requires explicit written authorization, which has not been evidenced. Five routes use The Paper hosts and remain disabled. `/thepaper/factpaper` uses `api.factpaper.cn` and `www.factpaper.cn` and needs a separate rights review. The pinned handler scope and corrected statement evidence are covered by the 14-test RSSHub evidence suite. Only sample sources with adequate source-specific permission and route-level policy evidence.
- [ ] [#142 P2 date evaluation and deliverables](https://github.com/williamxhero/WAG/issues/142). Need the real labeled-page corpus and verified strict-day result meeting the issue threshold.
- [ ] [#60 Engine availability, readiness stability and publication dates](https://github.com/williamxhero/WAG/issues/60). The 60-second readiness observation is complete and consistently degraded. Still need current protected multi-engine samples and measured `published_at` coverage.
- [ ] [#74 Engine supply governance and breaker/cooldown](https://github.com/williamxhero/WAG/issues/74). Need the required live paired supply, latency, breaker and recovery evidence.
- [ ] [#82 Chinese-first search supply enhancement](https://github.com/williamxhero/WAG/issues/82). Parent issue remains open until its P0–P3 quality and source gates pass.
- [ ] [#159 End-to-end delivery and mainline integration](https://github.com/williamxhero/WAG/issues/159). Depends on the outstanding SPEC103, search-quality, source-permission and final owner gates.

## Pull requests

- [ ] [WAG PR #385](https://github.com/williamxhero/WAG/pull/385) remains draft and open. The earlier code head `3b802e15f4c660e4cd3cb481d1ac5472d970710a` passed the full [WAG reliability gate](https://github.com/williamxhero/WAG/actions/runs/52298727447), including the test job and both SPEC103 native jobs. The exact current PR head is `03ed9c68985a1b0433da1d297f9a85db7ca1a61b`. RSSHub offline deployment passed on this head. WAG reliability run 52304353856 later completed successfully on parent head `03ed9c68985a1b0433da1d297f9a85db7ca1a61b`. The The Paper statement evidence correction is in `604d3cb4e6c42c489edf3fecf99d5d01652bbb80`; RSSHub offline deployment passed on that head, and WAG reliability run 52306119587 later completed successfully on `604d3cb4e6c42c489edf3fecf99d5d01652bbb80`. The subsequent timestamp correction is in `f86a59e3354f40dadba0eaafae864ebe786c0655`, whose RSSHub offline deployment passed and WAG reliability run 52307567836 passed on `f86a59e3354f40dadba0eaafae864ebe786c0655`. The next exact-head run 52309259079 also passed on `1c94908222afd2c14f27a37e59069dd68bb74a4d`. The follow-up hashes the stable statement body because the full JSON response contains a changing timestamp. A current authenticated target `/readyz` GET returned HTTP 503, `core_ok=true`, `public_connectivity_ok=false`; no search or egress probe was sent. Read-only release status shows committed `runtime-nn8hxiti`, release `9ce9277567dd47ad9d9d3d8f24c48d21`, admission `available`, public readiness `degraded`. Keep draft until the remaining issue acceptance gates are satisfied.
- [ ] [SearXNG PR #32](https://github.com/williamxhero/searxng-ex/pull/32) remains draft and open with clean merge state and green exact-head CI. Production quality evidence is not inferred from CI.

## Operating notes

- Bing cooldown is retained as a non-blocking observation, while quality and supply thresholds remain independently evaluated.
- Do not replay the consumed Release Check or replace it with a new ID.
- Keep RSSHub routes disabled until each source has a reviewed basis for access and use. Robots observations alone do not grant content rights.
- 2026-12-28 current check: this workstation lacks `GATEWAY_TOKEN` and does not resolve the hostname directly, but the configured SSH alias reaches the target. An authenticated read-only readiness request via the target environment returned HTTP 503 with core healthy and public connectivity false. No search, egress probe, service action, release replay, or ledger write was performed. The committed release remains admitted but degraded.
- Preserve existing untracked workspace artifacts. Update this file when issue state or acceptance evidence changes.
