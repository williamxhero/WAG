# CAC release column review, 2026-12-29

## Access and impact

The project owner approved individually reviewed sampling. This decision
covers a single private availability and date diagnostic for 网信发布 on
`www.cac.gov.cn`. No other CAC column, schedule, storage of HTML, index
ingestion, public feed or republication is approved.

The review used the same target and private spool as the four earlier
government checks. SafeHTTP made two serial HTTPS requests with no
redirects, retries or stop events. The exact [wildcard rules](spec82-rsshub-robots-review-20261228.json)
exclude `/zfz/`, `/wxb_zfz/`, `/wxzf/` and `/vmsfile/newVideo.html?vid=*`.
They do not exclude the homepage, the reviewed `/wxzw/` column or the
dated article paths below.

The [homepage](https://www.cac.gov.cn/index.htm) linked 网信发布 to one
distinct path, `/wxzw/wxfb/A093702index_1.htm`. Its visible text and
reviewed navigation contained a copyright notice and a contact link.
The review found no express permission or prohibition of automated access
in those elements. The review did not follow the contact link, fetch the
column or read articles. Copyright remains with the rights holders.

| UTC | Path | HTTP | Body bytes | SHA-256 |
| --- | --- | ---: | ---: | --- |
| 09:59:46.026 | `/robots.txt` | 200 | 106 | `e59e36f55fdc744014ac903ba4ef473b69dd0864f0ba0cc9f1613ab445602a40` |
| 09:59:46.208 | `/index.htm` | 200 | 71879 | `08d76980a54d29a74fd4aa51de8fc1a16f41e8f5a48f4aeb195fa07e28cda13f` |

The seven-record private review log has SHA-256
`a45d22e0bc2c75b542a518b5687dbba4e93f8c5ec088dbd1634f88f4ec071921`.
It contributes no subscription samples.

The [public disclosure and impact review](spec141-government-coverage-20261229.md#access-and-impact)
explains the general rules on access to public information and
non-interference. The scope here is limited to a public release column,
reading only the metadata needed to measure publication evidence. Neither
the general rules nor the previous publisher's site statement grant
permission to use all CAC content. No terms from another site are applied
to CAC. The test transmits no credentials, forwards no content and makes
no subresource requests. The largest selection would read 33 MiB of
publisher responses over at least five minutes, with one request in
flight, no more than six a minute and a fixed 1 MiB limit per response.
A refusal or any drift outside the reviewed scope ends the attempt.

## Handler and transport

The pinned [handler](https://github.com/DIYgod/RSSHub/blob/acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6/lib/routes/gov/cac/index.ts)
has SHA-256 `f196efdeeb7a0e78e05cb2277ce9e091dc2b5ea51b51551aee7d4ae1b01ee315`.
In Linux amd64 image `sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa`,
`/app/dist/gov-cac-CUZY1jxm.mjs` has SHA-256
`cf11ce79fcb5fc92197cc73431eb891da9f1456da9d8094f4b8f878eb705d3f8`.
It discovers the column on the homepage, expands all
`div#loadingInfoPage li` entries with `Promise.all` and interprets the
`#pubtime` minute at UTC+8. An RSS publication date is only E4. The
article evaluator independently examines the original response bytes.

The [isolated check](spec82-subscription-probe.md#isolated-cac-release-column-check)
keeps the handler inside a container without external networking. Its
private pipe serializes reads. WAG verifies the reviewed rules, the
unique homepage destination, the column identity and every item before
allowing a detail read. Only distinct dated `/YYYY-MM/DD/c_<digits>.htm`
pages on the exact host are eligible. The entire ordered list must fit
the budget and match the RSS result. No URL substitution, retry of an
interrupted attempt or lower-ranked replacement is permitted.

The pinned offline handler returned all eight synthetic entries in order.
An off-host final entry produced zero detail requests. Ambiguous homepage
links produced zero column or detail requests. The TLS fixture also
checks policy changes, HTML type and encoding, a rate-limit response,
and zero additional requests when reopening a finished journal.

## Target observation

The [reviewed revision](https://github.com/williamxhero/WAG/commit/ca21e284ba5f0acdefaf11c44df4b86dc8184d21)
passed [WAG CI](https://github.com/williamxhero/WAG/actions/runs/52500298082)
and [RSSHub deployment CI](https://github.com/williamxhero/WAG/actions/runs/52500297891).
The target also passed eight disconnected image fixtures before the
live selection. The four earlier journals, the separate homepage review
and six earlier article hashes matched the shared private spool. There
were no outstanding requests or host stops.

The target began the one-shot selection at `2026-12-29T10:39:04.000Z`.
There were 23 distinct publisher reads over 180.802 seconds, including
one matching rules check, the homepage, the column and 20 articles.
The busiest rolling minute had six publisher requests. All 23 and the
local feed request returned 200. The last response was recorded at
10:42:06.938 UTC. There were 24 attempts, 24 requests, 24 responses and
no stops. The networkless container and private daemon were released.
The production release pointer, state file, search ledger digest and
six service statuses matched before and after.

RSSHub returned 20 items with 20 publication dates in the reviewed order.
The shared health database recorded 20 distinct link digests. All
matched the actual HTTPS reads. WAG sampled only the first three
responses. Their visible publication minutes and article directory
dates agreed, but none supplied a zone. The handler constructs the GMT
feed times using its own UTC+8 assumption. That conversion cannot
corroborate the page time independently. All three page proofs contain
an E2 label with `unknown-timezone` precision, no instant and no conflict.
The frozen extraction metric accepts a day or a zoned instant. It counts
zero qualifying hits here. All three rolling-day classifications are
unknown. These results grant no independent label credit. Leave this
route disabled.

| Private input or receipt | SHA-256 |
| --- | --- |
| Source tar | `9f5cee17ec7f36cc862a4ed712ae2c43c19733a17ea3ba374455d6b178d9dd77` |
| 24-file checksum manifest | `4697f5fa02d858ea6f4cfbc4a5fd5b1535fd31b649e10e513c711076f49c5cda` |
| Target fixture log | `738258f1780255bb78969d2d16b1250219539ba122d21e7eb727fa201db000d5` |
| Policy | `b8ef905b80bf22ed87b89adee4f04a20e217b829d9012c46e2951b28eb0b577b` |
| Preview | `e853bdada46e8ebc376e097ef2d2bf22819c63147a95d8e80bc3998e07b2aead` |
| Selection | `af6aec19fe96bfea632bfc81ddbda10c8fcbc721102b601fc2674756fe088ada` |
| Journal, 80 records | `159bdb86d05e54f418c5d0bbcb9113a886de5c322bbf63058ec499d586cfcca2` |
| Final chain head | `ebc9c927442942b2e7e002af0dc68ad04c06e38c460912f16dc2d9166a1a9b15` |
| Run and read-only aggregate | `6f52c2e87de47e98f6a27a61c98b3ceb332e2b9fc3e74e64399b3bce9ac7668d` |
| First-pass report | `f188b1df9ab5151472ba95aec5502a25d17030edf4f1b857dd257b2574318e81` |

## Reconciliation across four revisions

The [read-only verifier](https://github.com/williamxhero/WAG/commit/7441a64cea264111194b4e9cef9b1ded288bf0b3)
ran twice without networking on the target. It reproduced every original
first-pass report from the five journals and four source archives.
The two outputs matched byte for byte. All private spool file hashes
were identical before and after. The [policy](spec141-government-coverage-20261229.md#first-live-observation),
[news](spec141-government-news-20261229.md#live-selections) and
[library](spec141-government-library-20261229.md#target-observation)
records were counted once each.

| First pass | Routes | Article slots |
| --- | ---: | ---: |
| Successful feeds | 3 | 9 |
| Local admission refusal before article reads | 2 | 6 |
| Unchecked, including 18 static refusals | 86 | 258 |
| Frozen catalog | 91 | 273 |

The five diagnostics together made 47 requests and received 47 responses.
The nine distinct sampled pages had five feed-only claims, one E2 civil
day and three E2 minutes without time zones. The original date metric
counts zero E1 and one E2 hit over 273 slots. No page qualified for the
rolling window. Accuracy remains unmeasured. Of the 86 unchecked routes,
68 still need individual review in addition to the static refusals.

| Private input or receipt | SHA-256 |
| --- | --- |
| Verifier source tar | `b5c78d618b56dea8a989443ad11fd67c9bfd1d6598097b602c177f4efa455bde` |
| 26-file checksum manifest | `581ff58c926707ee0caa1bf09c6ddcfaadbb948e1f54111e515a77c62bf543d4` |
| Combined report | `830546956adc6d1a26d1563bcc15e88fa5bbf09b81a16853385a15a7dd4bc072` |
