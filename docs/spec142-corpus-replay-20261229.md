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

## Single-layout bulletin diagnostic

Eight more snapshots from the December 5 candidate archive had distinct
URLs and HTML digests outside both the 232-page corpus and the 78-article
study. The original and zoned-review calibration manifests have the same
200 URL and digest pairs in the same order. Each additional HTML file
matched the digest in its capture manifest. No publisher was contacted.

The two label files were frozen before scoring. Each evaluation clock was
the original capture time. Six Foreign Ministry organization directory
entries supplied a matching page URL and a January 13 civil date. One
Xinhua story supplied December 3 and a visible time without a zone. These
seven pages remain outside the calendar day and unknown in the rolling
window. Directory entries cannot establish coverage of news articles.

The eighth page was a Jiemian bulletin. Its sole publication field
contained Unix seconds `1796450961`, or `2026-12-05T06:09:21.000Z`,
earlier than capture at 09:21:08 UTC. The opt-in rule requires the HTTPS
article URL, a single visible heading matching the bulletin page title,
one contiguous header, byline and article body, and two action controls
whose IDs match the URL. The empty date span must precede the hit counter.
The existing two-layout story rule still checks the displayed local minute.
Future dates and contradictory page evidence cannot verify an article.

| Per window | Dates and precision | Status | Nonempty published_at | Unexpected verified |
| --- | ---: | ---: | ---: | ---: |
| a0f5c4a0d | 7/8 | 7/8 | 0/8 | 0 |
| With the bulletin rule | 8/8 | 8/8 | 1/8 | 0 |

Only the bulletin changed, from missing and unknown to a verified E2
instant in each window. Replaying all 232 earlier pages in both windows
and both label sets for the 78 articles reproduced all six original
report objects, including the three original unexpected verified results.
This targeted diagnostic adds no independent
holdout credit. The original corpus, the 78-article study and the query
benchmark keep their own denominators. There are no WeChat pages here.

To reproduce, run the page benchmark above with each extra label file
and the same 50-host array. Compare the original and updated private
reports by sample ID, including status, publication and accuracy fields.

| Private input or report | SHA-256 |
| --- | --- |
| Candidate manifest, round 2 | `f6b768e853639298eada7058a069e8f09561acea42fd77100500cba29739a34c` |
| Candidate manifest, round 4 | `afe7a69e304601597d7f33fb127ccada4f23ad1abeb2bc77558e01a674c84f3e` |
| Candidate manifest, round 7 | `ea3b59e58c86c7b3f0bb4a6548dc0ab71a00d340dbda94593b21a715c49abc21` |
| Calendar labels | `92602a33669657cf56b97234ac97a7db2d2843f3c44d86f668b8b31dd7f9be1f` |
| Rolling labels | `7c9f9d23c3be7a08a75f20e2c326ac5f0c289ac8f9dc4b670b9a5d1629790dbe` |
| Calendar before | `b697a21b10014b5f356d63bc9086fc2f579f7303221c0d46c399395371c0b339` |
| Rolling before | `df3d97e09d07d10012ddaf49c3f4af7785891abe973a778997d418110b185719` |
| Calendar after | `ebb47d85d4b85ea7d4c874e1fe2b8e590233c32f7fcd6fb85a8bfab8084d242e` |
| Rolling after | `1dcc379575f657e570b37e00343d391a0c61da4f06babb32d823b7eab7f8e6b6` |
