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
