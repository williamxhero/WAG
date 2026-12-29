# Frozen page and strict-day regression, 2026-12-29

At [ea1438b45](https://github.com/williamxhero/WAG/commit/ea1438b454e95c74bbaae2ceafa83786bac60b79)
the original independent set scored 32/32 for both publication and status
in each window. The [50-host sample](spec142-ranked-host-audit-20261229.md)
has dated examples from only 15 hosts, including nine independent pages
across two hosts. No WeChat article is present. The remaining 35 hosts,
WeChat and a protected current-day run still need evidence.

## Original labels

The [receipt](spec142-corpus-replay-20261229.json) binds the original
calibration and holdout manifests, the [two rolling plans](https://github.com/williamxhero/WAG/issues/140#issuecomment-7773163453)
and four private page reports. All 232 HTML digests matched. All URLs and
body hashes were distinct within this corpus. The two windows used the
same pages, publication labels, capture times and evaluation clocks.
They produced the same counts below, with different expected verdicts.

| Per window | Exact date and precision | Status | Unexpected verified | Dated pages on target hosts |
| --- | ---: | ---: | ---: | ---: |
| Calibration replay | 183/186 | 197/200 | 3 | 68/71 correct |
| Separate publisher templates | 32/32 | 32/32 | 0 | 9/9 correct |
| Combined diagnostic | 215/218 | 229/232 | 3 | 77/80 correct |

Fourteen calibration pages have only status labels. None was verified.
Overall accuracy was 98.62% and target accuracy was 96.25%. These
percentages include calibration data. The 232 pages span 52 hosts, 48
with dates. Of the 85 target pages, five have no date label. A further
147 pages fall outside the frozen host list.

The same three Jiemian pages account for all differences in both windows.
The original reviewer recorded a visible clock without a time zone.
Each archived page also contains one article publication field in Unix
seconds. Both layouts have the same heading, and conversion of the Unix
field to UTC+8 matches the displayed minute. The current rule uses that
instant. The benchmark still charges three `false_verified` against the
original `unknown` labels. No label or score was replaced after inspection.

The [78-article diagnostic](spec142-visible-20261229.md) shares 67 URLs
and 67 HTML digests with the calibration set, including all three differing
pages. It has no overlap with the 32 independent pages. The [30 golden
pages](spec132-archive-20261229.md#historical-date-evidence) share no URL
or digest with the 232 pages. Both earlier studies remain separate.

## Frozen MCP regression

The gateway ran in a Linux network namespace with only loopback. A local
fixture served the historical candidate lists and 125 hash-checked
snapshots. The authenticated MCP client sent the 30 frozen golden v1
queries using each original evaluation clock. The cold profile restarted
the process for each query. The shared profile reused a process for
queries with the same clock, in ten groups.

| Current gateway | Verified query | Expected URL and date | Unverified rows | Complete diagnostics | Page reads |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cold | 24/30 | 22/30 | 0 | 42/42 | 185 |
| Shared | 25/30 | 23/30 | 0 | 49/49 | 175 |

Each query read at most eight pages. Both profiles made zero unexpected
requests. Every per-query verdict and every returned URL, date, precision
and multiplicity matched the corresponding `14401f6` capture. The first
two shared results for `strict_day-zh-04` exchanged positions. All other
orders matched. The older `377ec53` captures rescored at 21/30 cold and
24/30 shared, with 16/30 expected matches in each profile.

The original capture projection dropped `provider` and
`cluster_representative`. Repeating the offline run with both fields
preserved gave the diagnostic counts above. The legacy capture format
scores as `unspecified`. These runs test historical date filtering and
carry no live protection, latency or production availability credit.

## Reproduction notes

Use the original private inputs named by digest in the receipt. Keep the
HTML, labels, result URLs and host lists outside the checkout. Run
`scripts/spec82-date-benchmark.py` with each original manifest and
`--target-hosts` pointing to the frozen array. For the rolling manifests
first compare the ID, URL, snapshot, SHA-256, capture and evaluation times
and publication label against the corresponding calendar record. Resolve
the snapshot paths from the original manifest directory. Compute each
combined host count by taking a set union. Count the same page once
across windows.

For the query scores, use the frozen v1 golden file and original plan,
with the matching private capture from each profile.

```sh
python3 -B scripts/spec82-date-benchmark.py \
  --strict-plan "$FIXTURE/plan.json" --strict-captures "$PROFILE/captures.json" \
  --strict-golden "$FIXTURE/spec82-golden-v1-frozen.json"
```

Compare score fields rather than expecting identical capture hashes from
fresh processes. The receipt pins the archived inputs and observed outputs.
