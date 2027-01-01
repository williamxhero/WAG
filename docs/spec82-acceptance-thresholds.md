# SPEC82 search acceptance thresholds

The owner [confirmed the original targets](https://github.com/williamxhero/WAG/issues/82#issuecomment-8293389229) on January 2, 2027. Use these frozen thresholds for comparisons against the [January 1 baseline](../reports/spec132-golden-20270101.md). The baseline fell short of the recall target by 29 queries.

| Measure | Threshold | Evidence |
| --- | --- | --- |
| Gateway successful responses | ≥99% | Live requests |
| General and strict P95 | ≤8 s general, ≤15 s strict | Live latency by class |
| Chinese empty rate | ≤10% general, ≤15% news | Successful responses in each Chinese slice |
| At least two independent publishers | ≥60% (90/150) | Original publisher review |
| Expected URL in the first ten | ≥70% (105/150) | [Frozen queries](../eval/spec82-golden-v2.json) |
| Relevant first result | ≥80% (120/150) | Human relevance review |
| Strict day with a verified result | ≥80% (24/30) | At least one verified result per qualifying query |
| Unverified strict results | 0 | All returned strict rows |
| Date extraction accuracy | ≥95% | Separate 200-page labeled set |
| WeChat official account hit rate | ≥60% | WeChat subset with sample size reported |
| Reprints from one cluster | ≤2 per top ten | Reviewed story clusters |
| Paid API monthly cap | ≤¥10 | Enforced by WAG |

## Applying the thresholds

Keep the 120 live requests and 30 historical strict-day replays identifiable in every combined report. Report live strict-day latency separately. Count confirmed empty responses separately from failed requests. Preserve the frozen input and rank order. Follow-up searches and page reads cannot add hits to the original response.

Report unmeasured criteria explicitly. A matching first URL establishes URL agreement only. Publisher independence requires attribution even when hostnames differ. Engine timestamps alone cannot verify a publisher date.

See the [parent specification](https://github.com/williamxhero/WAG/issues/82) for scope and the [earlier calibration record](spec82-p0-threshold-calibration.md) for historical measurements.
