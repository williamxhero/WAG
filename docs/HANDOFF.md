# WAG handoff · January 2, 2027

**Development remains paused at the owner's request.** When work resumes, qualify a second general engine under protection. Repository consolidation did not deploy a new runtime.

## Starting points

- [WAG main](https://github.com/williamxhero/WAG/tree/main) contains all WAG branch tips from this consolidation. The tree at `e392dbc74` matched deployed revision `ed4399987` exactly. Earlier experiments and rollback snapshots remain in merge parents.
- [SearXNG wag-production](https://github.com/williamxhero/searxng-ex/commit/bc20ca1aae7438efb8f948ce0300b2f8eecc4549) includes the Sogou redirect fix and Startpagina web candidate `fca1a3a0e`. The branch-only control workflow is archived as text. No recovery from a local bundle is needed.
- Read the current repository instructions and GitHub issues before editing. Fetch both default branches and verify CI. Use Linux for the fork because several template names contain colons.

## Production at handoff

WAG runs `ed4399987d723cd11512e291d1505adbf49aed34` with [fork b809616cf](https://github.com/williamxhero/searxng-ex/commit/b809616cf9b419b126e6d90ef55687fe1fcac1b8), native revision 16. The last [release inspection](https://github.com/williamxhero/WAG/issues/108#issuecomment-8293726942) found admission available, six active services, 141 verified inventory files, 151 rollback entries and no pending transaction. Public readiness remains degraded with one of two required general engines.

| Interface | Behavior |
| --- | --- |
| `web_search` | S1Search by default, Grokipedia by explicit selection. ChinaSo News handles news and strict searches. Confirmed empty long Chinese questions can receive a query hint. |
| Image search | Set `categories=images`. Sogou Images is the default. UXWing, selfhst icons, Frinkiac and FindThatMeme require explicit selection. Source hosts can reject direct downloads. |
| `web_read` | Markdown and image metadata. Set `include_links=true` for up to 100 links with UTF-16 offsets. The [Vue listing check](https://github.com/williamxhero/WAG/issues/82#issuecomment-8293726455) returned 82 links and ten images. |

Only these two MCP tools are exposed. Keep `web_browser` removed. Earlier bounded Baidu, Aliyun and Tencent SearchPro probes returned ten results each. Seven Tencent results lacked confirmed publication times. Official routes remain disabled.

## First work after resumption

1. Rebuild the exact fork revision on Linux with umask 022 during checkout and build. Recompute registry and configuration digests against the deployed settings. Startpagina web uses the general category, shortcut `spnl`, inherited proxy and a 5 s candidate timeout.
2. Follow the reversible installation pattern in [#517](https://github.com/williamxhero/WAG/pull/517). Update the WAG wheel pin, reviewed additions, overlay, forward and prior-supply manifests and release checks. Verify ledger preservation and isolated rollback before activation.
3. Qualify Startpagina separately. A local museum search took 5.687 s and returned three direct links after filtering three opaque redirects. The official museum ranked first. Latency exceeded the 4 s target. Keep this candidate outside defaults pending repeated measurements. Keep YaCy and challenged or cooling sources excluded.
4. Run serial free-engine tests under the owner's existing policy. Stop and report rate limits, CAPTCHA, quota exhaustion or anomalies. Keep stopped batches separate. Leave shared proxy settings unchanged and preserve the CNY 10 monthly paid API cap.

## Open issues

| Issues | Remaining work |
| --- | --- |
| [#403](https://github.com/williamxhero/WAG/issues/403) | Check default and explicit routing after qualification. Ibou missed the expected university domain in ten results. Startpagina News returned ten links from one publisher with no parsed timestamps. |
| [#60](https://github.com/williamxhero/WAG/issues/60) and [#74](https://github.com/williamxhero/WAG/issues/74) | Measure multi-engine coverage, latency, readiness stability and publication timestamps over the required samples. |
| [#103](https://github.com/williamxhero/WAG/issues/103) and [#108](https://github.com/williamxhero/WAG/issues/108) | Complete the positive protected release lifecycle once at least two general defaults qualify. Retain rollback evidence separately. |
| [#132](https://github.com/williamxhero/WAG/issues/132) | Baseline and calibration are published. Reconcile outstanding independent review with the stated deliverables. |
| [#82](https://github.com/williamxhero/WAG/issues/82) and [#159](https://github.com/williamxhero/WAG/issues/159) | Improve news and platform retrieval. Complete publisher, date, feed and live-release evidence. The [date evaluation](spec142-corpus-replay-20261229.md) separates independently labeled examples from archived pages. |

The [baseline](../reports/spec132-golden-20270101.md) combines 120 live searches with 30 historical strict-day replays. Expected URLs appeared in 76 of 150 queries against the [confirmed target](spec82-acceptance-thresholds.md) of 105. News scored 0/30 and platform 3/30. Preserve the frozen labels and original ranks. Follow-up searches and reads cannot add baseline hits. Human relevance and publisher judgments remain pending for 120 nonempty questions and 419 rows.

Keep raw captures, review answers and machine-specific files private. Consult the [previous handoff](https://github.com/williamxhero/WAG/blob/ed4399987/docs/HANDOFF.md) for historical evidence.
