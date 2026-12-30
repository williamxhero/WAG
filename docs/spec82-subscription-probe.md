# SPEC82 P2 — isolated bounded subscription probe

Engineering: [#99](https://github.com/williamxhero/WAG/issues/99), parent [#82](https://github.com/williamxhero/WAG/issues/82).

This is executable validation tooling, **not a production subscription list**. The read-only
`subscription-validation-20261013.json` contains 91 unique draft routes, all originally
`unknown` / `not_checked`. Tooling and synthetic tests do not change those facts, prove route
availability, demonstrate 95% accuracy, or freeze production v0. No live feed/publisher run or
RSSHub deployment is performed by this engineering task. After independent review and merge,
default may perform the separately authorized live run and retain its evidence outside the checkout.

### Repository candidate configuration

[`sources/feeds.yaml`](../sources/feeds.yaml) projects the 91 original name, tier, group, route, note and line records into the v0 configuration. Every route starts disabled with pending admission. The `proxy` flags preserve the draft's three overseas entries. They do not configure the probe or a shared proxy.

Intervals are candidate minutes. Fast alerts use 10, news, official sources and hot lists use 30, and the explicitly identified long reads use 120. The daily briefing has no interval yet. Confirm the interval and egress for each admitted source against its terms and operator limits before scheduling. Candidate YAML stays outside the release inventory and Task Center inputs until admission. The probe continues to use its reviewed JSON catalog and the explicit snapshot policy for an admitted batch.

## Operator prerequisite: isolated official RSSHub

- Official project: <https://github.com/DIYgod/RSSHub>; deployment reference:
  <https://docs.rsshub.app/deploy/>. Official image repositories are
  `docker.io/diygod/rsshub` and `ghcr.io/diygod/rsshub`.
- Browser-dependent routes require the official **`chromium-bundled`** image variant;
  do not silently call the plain image browser-complete. For this mixed draft catalog,
  use that variant, then resolve and record its actual platform manifest digest and run
  `ghcr.io/diygod/rsshub@sha256:<verified-manifest-digest>`, not a moving tag. Record platform,
  release/tag, digest, effective nonsecret configuration and Chromium availability with the run.
  The [Compose configuration](../runtime/rsshub/compose.yaml) pins the Linux amd64
  Chromium build from [v2026.12.4-8820.gacc16e0](https://github.com/DIYgod/RSSHub/releases/tag/v2026.12.4-8820.gacc16e0).
  The [original isolated run](https://github.com/williamxhero/WAG/issues/141#issuecomment-7430747631)
  records the platform digest. When upgrading, review the platform manifest and image
  configuration digests together and rerun the offline acceptance.
- Bind the dedicated container's port 1200 only to `127.0.0.1:18081` (or another explicit
  unused 1024–65535 port other than 8000, 8080, 8317). Never expose it on `0.0.0.0`.
  Use independent disposable state, not a shared WAG/RSSHub/proxy instance or production volumes.
- No cookies, user credentials, secret environment files, authenticated routes, custom/shared
  proxy, or alternative egress. Do not mount secrets or inject provider tokens. There is no
  authenticated-route fallback. The overseas three sources remain honestly failed/blocked when
  unavailable; do not modify the shared proxy to make them pass.
- **Before starting networked RSSHub or invoking `run`, the operator must verify ownership, route terms,
  robots rules and permission for feed and publisher retrieval.** The flag is an attestation,
  not a robots parser. Do not pass it without that review. Rejected query/fragment/userinfo URLs
  (including signed URLs) cannot be enabled by a flag.

For the standard networked service the probe's socket/rate/request caps apply to **probe → RSSHub and
probe → publisher**, including redirects. RSSHub's upstream fan-out/cache/browser traffic is
not observable or bounded by this client. The operator must separately isolate/control that
service's upstream traffic and check its route-level terms before a live run.
The [isolated government transport](#one-isolated-government-policy-check)
can start one networkless container and never pulls an image.

### Docker deployment

On a dedicated Linux amd64 Docker host with modern Compose and Python 3, run from the checkout
root. Use a clean Docker client configuration without proxy injection. The first command only
renders and checks both service definitions. The second pulls the pinned image, starts only
`offline` with no network or published ports, checks the container identity, health response
and bundled browser against inline HTML, then removes its unique Compose project.

```sh
bash runtime/rsshub/smoke.sh --config-only
bash runtime/rsshub/smoke.sh
```

For an approved, supervised batch only, first verify the upstream rules above, provision
separate egress controls and ensure the loopback port is unused. Docker
must enforce loopback-only publishing. Use a host without other untrusted local clients.
The `reviewed` profile or directly targeting `admitted` selects a networked service.
Neither enforces route admission.
The container listens on its own bridge interface. Only the host loopback address is
published. This service has no persistent cache, automatic restart or scheduled fetches.

```sh
(
  set -eu
  project="wag141-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
  dc() { docker compose --env-file /dev/null -p "$project" -f runtime/rsshub/compose.yaml --profile reviewed "$@"; }
  trap 'dc down --volumes' EXIT
  dc up -d --wait --wait-timeout 90 admitted
  curl --noproxy '*' --fail --max-time 3 http://127.0.0.1:18081/healthz
  # Insert the separately reviewed probe batch here before automatic teardown.
)
```

Keep the deployment separate from the WAG release and shared proxy. A healthy container
provides no evidence of upstream availability, admission or publication-date accuracy.

## Invocation and durable resume

### Check the complete catalog offline

```sh
python3 -B scripts/spec82-subscription-probe.py preflight
```

This reads the catalog and pinned registry only. The optional `--catalog`
argument selects a local copy. A route mismatch fails the check. Output
includes the registry pattern, catalog line, handler warnings and the
first known reason a direct RSSHub request would be refused. Each of the
91 routes keeps three sample slots. The command takes no origin, policy,
clock, journal or approval flag and produces no selection digest.

A null `refusal` counts as `review_required`. Check the publisher, path,
rate, operating terms, earlier attempts and dependencies before preparing
a selection. A historical run does not show up in this offline report.
Keep its journal and check the existing health state separately.

The same decision function runs before dispatch and before resuming
article reads. A policy cannot override `robots_review_hold`,
`publisher_terms_hold` or a publisher host stop. The terms decisions cover
[five initial candidates](spec82-rsshub-terms-review-20261228.md) and
[Xinhua news](spec141-tech-news-review-20261229.md). The same follow-up
records three stopped entry hosts plus a fourth stopped homepage on a
different host from the handler API. Direct discovery and article reads
check the host before DNS, including across separate review journals.
Reassess the relevant decision when publisher terms, authorization or the
pinned handler changes. [The December 29 review](spec141-publisher-review-20261229.md)
separates these decisions from copyright restrictions on redistribution.

The [InfoQ handler](spec82-rsshub-infoq-handler-policy-followup-20261228.md)
can fetch content URLs supplied by a detail API in parallel. Its
`dynamic_content_url_hold` blocks sampling until the destination hosts,
paths and content permissions are reviewed. The 36Kr hot list remains
under `waf_challenge_hold`. Both checks apply on resume as well.

### Review a subset before contacting RSSHub

Run the following from the repository root with a private [source policy](#private-snapshot-handoff-to-the-index). The preview reads local files only. It creates no journal, sends no requests and grants no approval.

```sh
python3 -B scripts/spec82-subscription-probe.py preview \
  --origin http://127.0.0.1:18081 --coverage-policy "$PRIVATE/approved.json"
```

Review the selected routes, publisher hosts, source identities and any difference between catalog and publisher tiers. Use `--snapshot-policy` instead if HTML retention is part of the review. Each feed has three sample slots. The request cap covers probe traffic only. The preview leaves RSSHub upstream traffic unknown. Keep this output private.

The preview's `offline_registry` shows the reference image, first matching
pattern, alternative patterns and first-match feature warnings for each
selected route. Check the actual deployment digest independently. An empty
warnings list gives no assurance about access restrictions or browser use.
The `handler_notes` describe additional checks for selected handlers in the
pinned image, including government feeds and the iFanr digest. An empty
list means that no additional check is recorded.

The selection digest includes this information. Generate a fresh preview
before a new collection. Preserve existing journals with the version that
created them. The offline RSSHub workflow checks all 91 paths against
`scripts/spec82-rsshub-registry.json`. To review an image change, run
`python3 -I -B runtime/rsshub/catalog.py --preview-registry` with the pinned
image already present, compare the output with the tracked file, and rerun
the handler checks before adopting any changes.

To bind a later authorized run to the review, pass the returned `selection_sha256` as `--selection-sha256` alongside the same policy option and origin. The probe checks this value before opening the journal. The digest covers catalog and policy bytes, origin, retention choice, selected sources and probe limits. It does not replace `--operator-approved`. The same check is available on `aggregate`. A policy may pin `catalog_sha256` and `origin` directly. Duplicate JSON fields, conflicting pins or an explicit denial of route terms stop processing.

### Limit one-shot coverage for reviewed routes

After reviewing each source, set `"rsshub_article_limit": 3` on its individual
entry in a private coverage policy. The preview binds each selected option
to a fixed query in `rsshub_queries`.

| Route | Fixed query | Effect in the pinned handler |
| --- | --- | --- |
| `/gov/zhengce/zuixin` | `sorted=false&limit=3` | Select three links in source order before loading article bodies. |
| `/ifanr/digest` | `limit=3` | Request three entries from the API and truncate oversized responses locally. |

Review the new selection digest before collection. Keep catalog routes
unchanged. The journal records each loopback request including its query.
All other routes, alternative limits, snapshot policies and scheduled runs
reject this option. Omitting it preserves the original RSSHub behavior.

#### iFanr digest

The [offline test](../runtime/rsshub/policy-route.test.mjs) returns 24 synthetic
API entries. The handler emits 20 by default and three with the limit. In
both cases it reads the buzz API on `sso.ifanr.com` followed by the digest
index on `www.ifanr.com`. The fixture observes no requests to external original
article URLs. The handler uses `created_at` for publication and `updated_at`
for modification. It includes full descriptions. Review API access, site
terms, attribution, permitted use and the publisher page checks before
admission. The limit leaves retries and upstream request counts unbounded
by the probe. These fixtures grant no permission to collect or republish.

#### Latest government policy feed

The pinned handler fetches article bodies before it returns a feed. With
eight synthetic links and a cold cache, the isolated handler test observes
one index read and eight article reads both by default and with `limit=3`
alone. The combined option selects the first three links in source order
before fetching bodies. These three reads may run concurrently. With a
same-origin script redirect followed by a relative JSON listing, the fixture
observes 11, 11 and 6 requests respectively. These counts describe the
fixtures only. The handler applies an eight-hour offset to the unzoned
`firstpublishedtime` field. On HTTPS www.gov.cn policy content pages WAG
keeps that field unzoned and checks it against other page declarations.
The feed conversion cannot establish a rolling-window publication instant.
Redirects,
index JSON discovery, transport retries and WAG's separate publisher page
checks can add requests. Keep `upstream_requests` unknown and verify rate
limits, terms and upstream controls independently before admission.

Do not extend this option to the other two government policy routes.
Both handlers start with an HTTP index in the pinned image.

| Route | Observed behavior in the isolated handler test |
| --- | --- |
| `/gov/zhengce/wenjian` | Requests 20 rows by default. With `limit=3`, it asks the index for three rows but reads every article returned. Three and eight returned rows produced four and nine requests respectively. |
| `/gov/zhengce/zhengceku/bmwj` | Reads the index once for UTF-8 and twice for GBK. With `limit=3` the handler still returns all eight fixture links without fetching article bodies. |

### One isolated government policy check

The opt-in transport `isolated_gov_v1` runs one cold HTTP request in the
[pinned RSSHub app](../runtime/rsshub/government-bridge.mjs). Use the
checkout on a dedicated Linux Docker host with the pinned image already
present. This mode uses an empty Docker client configuration, no published
ports or mounts, a read-only filesystem, UID 65534, no capabilities and
`--network none`. It requires no networked Compose service. Its loopback
address is inside the disposable container.

After a source and purpose review, use a private coverage policy with
exactly one route, `/gov/zhengce/zuixin`. Its entry has seven fields.
Use the registered `source_id` and `publisher`, `tier` of `T1`, `host` of
`www.gov.cn`, `rsshub_article_limit` of 3 and `rsshub_transport` of
`isolated_gov_v1`. Set `robots_terms_approved` to true only for an
approved use. Set the origin to `http://127.0.0.1:18081`. Run `preview`
first and preserve its digest for `run`, `aggregate` and `first-pass`.
The digest covers the pinned image, both bridge programs, the publisher
policy digests, the query and the budgets. The probe refuses snapshots,
scheduling, additional routes and missing or changed selections.

The [reader](../scripts/spec82_rsshub_government.py) replaces two HTTP
imports only within the pinned policy handler. The application still
routes the request, interprets the index and articles, applies limits and
serializes RSS. The container has no publisher network route. Requests
cross a bounded, serial pipe to the existing direct HTTPS client, which
checks the exact host, public address, TLS and publisher path. Only these
requests can leave the host, with no HTTP redirects or retries.

| Stage | Maximum reads | Allowed resource |
| --- | ---: | --- |
| Review | 2 | Byte-for-byte checks of `/robots.txt` and the reviewed site statement |
| Discovery | 3 | `/zhengce/zuixin/`, one optional child directory, one optional JSON file in the selected directory |
| Articles | 3 | Three distinct numbered HTML policy documents under `/zhengce/[content/]YYYYMM/` |

Eight is an upper bound on publisher reads, including the review. One
loopback request brings the journal cap to nine. Each body is limited to
1 MiB. The six-per-minute publisher budget includes review requests.
A changed review, unapproved destination, challenge, HTTP error or
broken pipe stops the run. No failed request is retried. The page evaluator
uses the same article bytes in memory. Feed links must match the ordered
article reads. The journal binds each successful page and feed to its URL,
response hash and retrieval time. An interruption can leave a missing
sample. Resume records the missing bytes and sends no replacement request.

The [Docker fixture](../runtime/rsshub/government-smoke.py) supplies
synthetic bytes only. Its two cases check HTTP 200, the first three links
and their feed dates with six and eight fixture reads respectively.
Keep real coverage receipts separate from fixture results and from
publication rights or scheduled access decisions.

### Additional government routes

The pinned image's [offline handler test](../runtime/rsshub/policy-route.test.mjs)
also runs four news routes with synthetic responses and a cold cache. In each
case the default request and `limit=3` produce the same reads. The preview
includes these warnings in `offline_registry.routes[route].handler_notes`
and binds them to the selection digest.

| Route | Fixture | Reads and peak concurrent article loads |
| --- | --- | --- |
| `/gov/cn/news/yw` and `/gov/cn/news/bm` | 24 JSON entries each | Each reads one index and the first 20 articles, with three article loads in flight. |
| `/gov/npc/c12435` | Eight HTML articles and one PDF | One HTTP index and eight articles, with three in flight. The PDF is an enclosure only. |
| `/gov/moe/newest_file` | Eight documents and one live event | One index and eight documents, all eight in flight together. The handler uses the listing for the live event and has no article concurrency cap of its own. |

These are handler calls with stubbed transports. Network retries, concurrent
subscriptions on a shared host and separate WAG page checks require their own
rate review. Keep a route disabled when upstream rate limits cannot be met.

### Isolated government news checks

Use the pinned Docker host and coverage-only workflow from
[the policy check](#one-isolated-government-policy-check). Review
[the purpose and publisher paths](spec141-government-news-20261229.md)
for each check. Select exactly one of `/gov/cn/news/bm` and
`/gov/cn/news/yw`. Use `rsshub_transport` of `isolated_gov_news_v1`,
omit `rsshub_article_limit`, and give each route a distinct `source_id`.
Both routes belong to the same publisher and tier. The policy approval,
origin, host and selection digest checks are unchanged. No scheduled
poll or snapshot export may use this transport.

The pinned news handler always chooses up to 20 entries. The query
`sorted=false` preserves its order. The preview reserves 23 serial
publisher reads, two for rules and terms, one JSON index and up to 20
articles. The single loopback request brings the cap to 24. The reader
checks the entire selected URL prefix before the first article request.
It rejects repeated or off-scope URLs, checks the order of requests and
checks the full feed against the actual reads. Only the first three
article bodies remain in memory for date evaluation. A successful journal
replay verifies the review hashes, index, article responses, counts and
three selected links. The Docker fixture exercises both branches with
24 synthetic entries each.

Run approved routes serially. Inspect host stops and wait for the previous
rolling minute to clear. For the second selection, include
`prior_article_sha256` in its private source entry if the other route read
articles. Use the sorted unique list of SHA-256 hex digests of the exact
UTF-8 article URLs previously requested, excluding the review and index
URLs. The preview binds this list. Even an overlap at position 20 stops
the new selection before any article fetch. Keep the failed selection in
the denominator. Never omit conflicting entries or reopen a stopped run.

A `firstpublishedtime` tag on an admitted article is a page declaration
without a time zone. The RSSHub conversion and JSON fallback cannot
supply a missing page offset. Check the extraction and verified counts
separately. Keep run artifacts private and reproduce them with their
original revision.

### Isolated department document library check

The [scope review](spec141-government-library-20261229.md) covers only
`/gov/zhengce/zhengceku/bmwj`. Use the same private spool, publisher,
origin, exact catalog and image as the [policy check](#one-isolated-government-policy-check).
Use a distinct source ID and `rsshub_transport` of `isolated_gov_library_v1`
without `rsshub_article_limit`. Supply `prior_article_sha256` with the
three sorted, distinct SHA-256 digests of the exact UTF-8 article URLs
requested by the earlier policy check. Verify them against the original
journal in trusted storage before approving the preview. The two news
checks had no article requests. This selection allows no other routes,
snapshot retention or scheduling.

The networkless handler requests its original HTTP directory through the
pipe. The reader recognizes that one input and reads the corresponding
HTTPS directory on `www.gov.cn` once. It requires HTML with UTF-8 bytes,
rejects an explicit non-UTF-8 charset and blocks a second read. The
container returns the RSSHub response with `sorted=false`. WAG counts the
entire RSS list and all item publication fields before selecting three.
The first three links must all resolve to reviewed numbered policy pages
on that host. A duplicate, previously requested page, unknown path or
short prefix ends selection before any detail request. No replacement
link is sampled. An interrupted process loses its detail queue. Reopening
the journal cannot recreate the queue or trigger the handler a second time.

Preview and bind the digest as for the policy check. The maximum is two
review reads, one directory, three article pages and one local request.
The reader stops on the first article failure. The remaining slots stay
in the report. Use the original checkout for each earlier journal.

### Isolated CAC release column check

The [individual review](spec141-cac-releases-20261229.md) applies only
to `/gov/cac/wxzw/wxfb`. Bind the same catalog, image, private spool and
loopback origin as the [policy check](#one-isolated-government-policy-check).
Give the route its own `source_id` of `cac-releases`, publisher `cac-gov-cn`,
tier `T1`, host `www.cac.gov.cn` and transport `isolated_cac_releases_v1`
in `rsshub_transport`. The review decision is required before setting
`robots_terms_approved` to true. Omit article limits and prior URL digests.
This selection accepts no other route, HTML retention or schedule.

Use the preview and approval digest below. Check that the preview binds
the reviewed robots digest, homepage and column and lists 33 maximum
publisher requests, 34 including the local feed. RSSHub receives only
`sorted=false`. The reader allows one rules check, two discovery reads
and up to 30 serial article reads. All publisher reads use HTTPS with
zero redirects. Pages must be UTF-8 HTML. A unique 网信发布 destination
must match the pinned index. Every list row must have one link. Repeated,
out-of-scope or invalid dates, including those after the first three rows,
end discovery before any article read. The reader upgrades exact-host
HTTP article links to HTTPS and checks the original feed order before
binding the sampled pages to their actual HTTPS requests.

Report all feed items and publication fields. Reuse only the first three
page responses for independent extraction. Reopen an existing journal with
its original checkout and inputs. Lost article bytes remain missing.

### Isolated QbitAI category check

The [source decision](spec141-qbitai-20261229.md) covers one private
diagnostic of `/qbitai/category/资讯`. Use the same frozen catalog, private
spool, pinned image and loopback origin as the other isolated checks.
Use `qbitai-news` as `source_id`, `qbitai-com` as publisher, `T3` as tier,
`www.qbitai.com` as host and `isolated_qbitai_v1` as `rsshub_transport`.
The policy requires `robots_terms_approved` after review. Do not select
another route, request snapshots, enable scheduling or add a limit.

Check the preview digest against the exact adapter, bridge, shared
reader, native category RSS address and rules digest. The maximum is
one rules read, one native RSS request, 20 serial article reads and one
container-local feed request. Both parsers must agree on every link
in order before any article read. The RSS self link must match the
advertised category. Only unique HTTPS links on the reviewed host
matching `/YYYY/MM/<digits>.html` are eligible. No lower-ranked link can
replace a failure. The first three responses supply the page checks.
Keep the original receipts and use their exact digests for reconciliation.

### Run and resume

Python 3.12+ standard library, Node 22+ and the gateway's existing locked npm dependencies
are required. The evidence bridge never fetches. The default coverage probe discards HTML after evaluation.

**Only use the following full-coverage example after approval of all 91 routes and
publisher retrieval.** The CLI requires exactly 91 unique catalog routes. Passing a
catalog does not select a subset, and the probe does not consult the disabled flags in
`sources/feeds.yaml`. For partial approval use the [source policy format](#private-snapshot-handoff-to-the-index)
with the same full catalog on both `run` and `aggregate`. Select one mode.

- `--coverage-policy FILE` limits collection to the admitted routes and HTTPS publisher hosts.
  It discards HTML after evaluation. The private journal still includes URLs, hashes and date evidence.
- `--snapshot-policy FILE` also retains HTML for private index ingestion. Use only with retention approval.

For either policy, preview and collection reject the entire selection if a selected catalog
route is marked `走代理`. If supplied, `enabled` must be the JSON boolean `true` and `proxy`
must be `false`. Omit disabled or proxy-only routes from a direct sampling policy.
Offline aggregation can still read historical journals with their original policy.
In a full catalog run without a selection policy, the three proxy-only routes remain
in the denominator. The probe records them as blocked with cause `proxy_required`
and makes no feed or article requests for them.

Both modes require a private POSIX journal directory. All modes, including full catalog runs,
reject feed redirects before fetching a second route. The pinned `/nbd/daily` handler redirects
to `/nbd/332`, so the probe reserves its three sample slots without contacting RSSHub.
Publisher page redirects must remain on the admitted HTTPS host when a policy is supplied. The journal binds the mode
and exact policy bytes. Reuse both on resume and aggregation. The operator approval and isolated
upstream controls above still apply. The denominator is three publisher samples per selected route.

Create an evidence directory **outside the checkout**. With a fixed, explicit UTC clock:

```sh
python scripts/spec82-subscription-probe.py run \
  --catalog /outside-checkout/reviewed-catalog.json \
  --artifact /outside-checkout/spec82-run.jsonl \
  --origin http://127.0.0.1:18081 \
  --now 2026-10-13T04:00:00.000Z --window rolling_24h \
  --operator-approved > /outside-checkout/spec82-coverage.json
```

The clock above is an example, not the time to reuse for a new live run. `calendar_today` uses
the accepted Asia/Kuala_Lumpur civil-day policy; `rolling_24h` is UTC and requires instant precision.
The existing resolver/evaluator supplies inclusive boundaries and future-date handling.

Resume with **the same artifact, origin, clock, window, catalog and implementation**. Never
unlink or truncate a failed/interrupted artifact to retry it. The hash-chained JSONL binds
full source identity, catalog bytes, resolved window, origin, immutable policy, implementation
hashes and operator attestation. Every attempt and socket reservation is flushed and fsynced
before connecting; an attempted logical request is never reissued. A reserved request without a
terminal response freezes its hostname on resume, including the entire loopback feed origin.
A truncated/corrupt/mismatched journal or simultaneous writer fails closed. An exclusive `.lock`
file is normal; the OS releases the lock at process exit. The chain detects corruption but is
**not a signature/authentication scheme**: preserve the artifact in trusted operator storage.

Recompute counts offline from that same journal (no operator flag or network needed):

```sh
python scripts/spec82-subscription-probe.py aggregate \
  --catalog /outside-checkout/reviewed-catalog.json \
  --artifact /outside-checkout/spec82-run.jsonl \
  --origin http://127.0.0.1:18081 \
  --now 2026-10-13T04:00:00.000Z --window rolling_24h
```

`aggregate` opens the original journal and its sibling `.lock` file read-only.
Keep both files together. A missing lock fails validation without creating a replacement.
The matching implementation and Node offline window resolver are still required.
Do not point a new binary at an old journal and claim it resumed successfully.
Failures emit fixed stderr tokens, never raw exceptions, response headers, credentials or HTML.

### Reconcile the first sample across separate approvals

Use `first-pass` on POSIX to combine disjoint one-shot selections from
the same catalog, implementation, loopback origin and window type. Each
batch takes its original journal, policy, observation clock and preview
digest. Repeat either batch option as needed. Keep the original lock files
beside the journals. This command reads the journals under their existing
locks, performs no collection and does not open snapshot HTML.

```sh
python3 -B scripts/spec82-subscription-probe.py first-pass \
  --origin http://127.0.0.1:18081 --window rolling_24h \
  --coverage-batch "$PRIVATE/a.jsonl" "$PRIVATE/a-policy.json" "$NOW_A" "$SELECTION_A" \
  --snapshot-batch "$PRIVATE/b.jsonl" "$PRIVATE/b-policy.json" "$NOW_B" "$SELECTION_B" \
  > "$PRIVATE/first-pass.json"
```

The report keeps 91 sources and 273 sample slots. `unchecked_routes` lists
routes with no feed result, including unselected routes. A recorded failure
or block retains its cause. Compare these with the selected routes and
journal chain heads in `batches`. The report rejects overlapping routes,
duplicate source IDs, inconsistent publisher tiers and changed bindings.
It cannot establish that the operator supplied every existing journal.

The overall E1/E2 hit rate counts source slots. Two sources sharing a page
can each earn a hit, while `observed_unique_pages` counts its final URL
once across batches. Accuracy still requires independent labels. Keep the
report private and retain the original evidence for review.

Each source and the first-pass total include `short_sample_causes`. The
counts measure missing slots, so one feed returning HTTP 429 contributes
three `feed_http_429` slots. A blocked article contributes one
`page_http_429` slot for each affected source. `feed_not_checked` means no
feed outcome was recorded. `no_selected_link` counts slots left empty by
link selection, while `sample_not_recorded` counts selected links without
a sample record. `duplicate_final_url` counts repeated destinations within
one source. Together these counts and `observed_source_samples` must cover
all 273 slots. A missing record cannot establish whether a request was sent.

### Reconcile isolated coverage from several code revisions

The [read-only verifier](../scripts/spec82-subscription-reconcile.py)
combines independently sealed, single-route government, CAC and QbitAI coverage
journals across revisions. Preserve each original first-pass report and
Git source tar with its revision comment. Supply the SHA-256 values
recorded at collection time in a separate trusted receipt. Computing
fresh digests from an unreviewed spool would lose that independent check.
Use the original private POSIX directories, policy files, journals and
locks. A public Git source tar may reside outside the private spool.
The verifier reads regular Git tar members in memory. It never imports,
executes or extracts code from an archive.

```sh
python3 -B scripts/spec82-subscription-reconcile.py --window rolling_24h \
  --archive "$TAR_A" "$TAR_A_SHA" "$PRIVATE/a-first-pass.json" "$A_FIRST_SHA" \
  --archive "$TAR_B" "$TAR_B_SHA" "$PRIVATE/b-first-pass.json" "$B_FIRST_SHA" \
  --batch "$PRIVATE/a.jsonl" "$A_SHA" "$PRIVATE/a-policy.json" \
  --batch "$PRIVATE/b.jsonl" "$B_SHA" "$PRIVATE/b-policy.json" \
  > "$PRIVATE/reconciled.json"
```

Pass one archive tuple for each first-pass report and one batch tuple
per referenced journal. A first-pass report can refer to multiple
disjoint batches made with the same revision. The current catalog,
registry, window interpretation, policy and transport limits must still
match. Only the code digests are reconstructed from the original source
tar. Every selection digest, event chain and original first-pass report
must reproduce. A busy lock, changed receipt, unmatched journal or
repeated route ends reconciliation without a report. No publisher,
Docker daemon, health database or HTML snapshot is accessed. The
collection and resume commands still require the original checkout.

The combined report has schema `wag.spec82.subscription-reconciled.v1`.
It records the contributing commits and receipt digests in `provenance`.
Use the same sample accounting as for a single first pass. The result
covers only the supplied receipts and gives no accuracy or access grant.

## Bounds and stop policy

- Serial, concurrency 1. One logical feed attempt per route; no retry or alternate-address retry.
- Feed must have actual RSS channel/items or namespaced Atom entries. HTML 200 is not a feed.
- The one-off probe selects the first **three unique admissible publisher URLs in feed order**, deduplicating
  repeated items. Invalid URLs are counted, not durably retained. Fewer admissible links remain short.
- Global page cache avoids another fetch of a known page/final URL. Redirecting to an already
  requested URL fails closed rather than sending it again; it can leave a conservative short sample.
- Each logical fetch: at most 10 seconds of network time, 1 MiB body, 16 KiB accepted headers,
  two redirects. All hops together: at most **364 socket reservations**; redirects consume the
  same global budget, so 91 + 273 is an upper cap, not a promise of complete coverage.
- Rolling 60 seconds: at most 30 global reservations and 6 per hostname. Rate waiting happens
  before network work; all redirects share the original fetch deadline. Resume retains rate history.
- Publisher URLs: public HTTP(S), default ports only. All DNS answers must be global unicast;
  connect to the checked literal IP, retain original Host/TLS SNI, revalidate each redirect.
  Reject mixed/private/mapped/transition/scoped addresses, credentials, queries, fragments,
  secret-shaped paths and unsafe schemes. No environment proxy, automatic cookies or auth headers.
- TLS certificate and hostname validation are mandatory. Untrusted/wrong-host TLS fails, never
  downgraded. Size, encoding, timeout, redirect and transport failures are retained without retry.
- 403, 429 or CAPTCHA stops the corresponding host. Feed HTML 200 stops the isolated origin.
  Remaining routes are recorded blocked with `host_stopped` and `no_request: true`; this does
  **not** mean the routes do not exist. Page-host stop does not authorize another URL on that host.
- No bypass, alternate egress, infinite redirect, recursive crawl, or automatic new-artifact rerun.

## Evidence and interpretation

JSONL contains exact `name/tier/group/route/source_line/note`, source URL, feed structure/count,
selected item dates, page and final URL, body SHA256, retrieval time, fixed window, sanitized
raw publication fields, classification and evidence provenance. Full XML/HTML, titles, authors,
headers and arbitrary exception text are not retained in the journal. The SHA256 is a commitment, not enough
to reconstruct discarded HTML; independent content reproduction requires separately authorized retrieval.

The offline Node bridge calls the existing
`extractPageEvidence(..., { chinesePublicationDates: true })`, `evaluateSpec82Evidence` and
`resolveNewsWindow`. Canonical/og:url/JSON-LD article identity must match the acquired final URL.
Different-article claims conservatively make the sample unknown. E1/E2 page proof can verify;
RSS/Atom dates are E4 claimed only, never verified. Unknown timezone, Event/other nonarticle
JSON-LD, sidebar noise, invalid civil dates and future dates cannot become verified proof.
Day precision remains day precision, not a fabricated instant.

A cached shared page retains its first acquisition's evidence and E4 diagnostics; each source's
sample event separately retains its own feed dates. Cache reuse never promotes feed dates to
page proof. The bridge accepts no manufactured status/label as proof.

Python computes counts from actual journal events. Every source has a fixed denominator of **3**,
and the catalog denominator is **273**, including blocked, unknown and short samples. Per-source
page counts deduplicate final URLs. Verified counts represent source sample slots, not 273
independent fetches. `raw_event_counts` exposes actual attempts, socket reservations, responses,
feed/page results, sample references and stops. Without independent human labels, `accuracy`
is always `null`. These counts measure coverage only.

Each source reports `format`, `item_count`, `rejected_urls` and `pubdate_items`.
The last field counts RSS entries containing a nonblank `pubDate` before link filtering,
deduplication and sampling. Zero means an observed RSS feed had no such entries.
Unavailable fields are `null`, including `pubdate_items` for Atom and sitemaps.
Field presence does not establish a valid publication date.

`page_date_hits` separates E1 and E2 publisher dates. `page_date_hit_rate` divides
their sum by three. Dates must match the final page, have no conflicts and be no
later than capture or evaluation. Instant dates use UTC and day-only dates use
the Beijing calendar. Out-of-window dates and day-only dates may count as hits
even when they cannot establish freshness. `verified_coverage` still requires
the selected window to pass. Neither metric grants source admission.

## Private snapshot handoff to the index

`run --snapshot-policy /outside/approved.json` enables a separate snapshot handoff for approved routes. Keep the journal and generated files together in a private POSIX directory owned by the job account with mode `0700`. The existing `--operator-approved` attestation and isolated RSSHub and upstream controls still apply. In the deployed directory pass `--catalog /outside/catalog.json` with the reviewed catalog corresponding to the policy.

The policy is JSON with `version` set to `1` and a `routes` object keyed by catalog route. Each entry has a stable `source_id`, `publisher`, publisher `tier` (`T1`–`T5`) and an exact HTTPS publisher `host`. It may also supply `body_selector` for the article region and `title_selector` for the article heading or title metadata. A page with a missing configured heading stays out of the batch. For example:

```json
{
  "version": 1,
  "routes": {
    "/gov/zhengce/zuixin": {
      "source_id": "gov-policy",
      "publisher": "gov-cn",
      "tier": "T1",
      "host": "www.gov.cn",
      "body_selector": "article, main"
    }
  }
}
```

The example illustrates the schema. A run uses only the explicitly admitted routes and checks each publisher request and redirect against its approved host. Snapshots are saved by content hash. Canonical-identity mismatches do not enter the batch. The HTML stays out of the coverage journal. The report names a manifest and publisher registry in the private spool, and records the manifest SHA-256. A resume binds the same source policy and can build the batch again from the journal and saved bytes without repeating completed requests. A missing or altered snapshot fails the export.

Without a configured title selector, site roots prefer the document title. Article pages use a visible heading, then the publisher's `ArticleTitle` metadata or the document title. The exporter removes scripts and hidden elements from heading text without executing page scripts.

Use the optional `cluster_title_selector` for a publisher's alternate heading, such as a newspaper lead headline. It adds an alternate title comparison to reprint matching. The body match is still required, and the article title remains the title used for search indexing. An absent or empty alternate heading uses the article title alone.

The Kubernetes Simplified Chinese blog can use the contributor-site URL for its original article as the canonical link. The exporter admits a translation only when the localized page, its own Open Graph URL, the English alternate and the article's link to the contributor site agree on the same dated article path. This permits text indexing. Publication verification still requires evidence bound to the exact page.

Export to the approved private inbox. For a gateway index, pass the resulting `*.batch.json` to `spec82-index-maintenance.sh --gateway --publish-batch ABSOLUTE_BATCH ABSOLUTE_INBOX ABSOLUTE_DATABASE`. The scheduler uses `--gateway --inbox ABSOLUTE_INBOX ABSOLUTE_DATABASE`. Both steps compare each incoming source, tier and policy-bound `registered_publisher` with the approved `publishers.json` next to `index.sqlite`. That registry must cover all retained sources. Keep the per-run registry as evidence, since it may cover only a subset of the index. Use the same schedule lock when replacing the approved registry.

The producer publishes the original manifest bytes to `current.json` only after the index has acknowledged the previous batch. The importer rechecks snapshot digests and independently evaluates publication evidence before committing the batch acknowledgment. Standalone offline experiments may omit `--gateway` on both commands.

### Task Center polling for approved direct routes

The optional Linux scheduler runs one tick through the same database and inbox locks as manual maintenance. No task is installed or enabled by default. Only use this mode after approving recurring feed and publisher requests, HTML retention, the isolated RSSHub instance, its upstream rate limits and cache settings, and the job account's private storage. Keep one dedicated inbox per job and use the existing `index.sqlite` and `publishers.json` layout. Do not run other collectors against the same sources concurrently.

Start with a private copy of the reviewed snapshot policy above. Add the following fields to its root object.

- Set `scheduled_snapshots_approved` to the JSON boolean `true` only after approval.
- Set `origin` to the exact isolated loopback origin and `catalog_sha256` to the SHA-256 of the approved 91-row catalog bytes.
- Within each approved route set `enabled` to `true`, `proxy` to `false` and `interval_minutes` to 10, 15, 30 or 120. Omit unapproved routes. The job rejects catalogs requiring proxy egress for a selected route.

Configure Task Center to invoke the installed shell file with absolute paths, for example every ten minutes. The command below can make real outbound requests. It does not read the candidate YAML.

```sh
bash "$WAG_ROOT/scripts/spec82-index-maintenance.sh" --gateway --poll-approved \
  "$PRIVATE/catalog.json" "$PRIVATE/scheduled-policy.json" http://127.0.0.1:18081 \
  "$PRIVATE/inbox" "$PRIVATE/index/index.sqlite"
```

### Direct publisher RSS, Atom and sitemap discovery

For approved publisher XML, use a separate private catalog and inbox with the same scheduled command. This mode does not contact RSSHub. Keep the loopback origin argument and policy value identical for the scheduler's configuration check. The one-shot 91-route probe still requires its original catalog. The following synthetic example illustrates the separate scheduled format.

```json
{
  "kind": "publisher_xml",
  "count": 2,
  "rows": [
    {"name":"City news","tier":"T1","group":"feed","route":"https://city.example/rss.xml","source_line":1,"note":""},
    {"name":"City map","tier":"T1","group":"sitemap","route":"https://city.example/news.xml","source_line":2,"note":""}
  ]
}
```

Use 1–300 unique canonical HTTPS addresses with no query, fragment or credentials. Bind `catalog_sha256` to these exact bytes. Each admitted policy route uses the full address as its key. In addition to the scheduled settings above, repeat the address in `discovery_url` and the group in `discovery_format`. Match the registered host and tier. Set `robots_terms_approved` to true only after checking the discovery endpoint and article paths, applicable terms, storage permission and request rates. Give each route a distinct registered source ID. Exclude unapproved routes from the policy. A catalog entry alone never enables collection.

The `feed` group accepts RSS or Atom. The `sitemap` group accepts an uncompressed standard sitemap 0.9 `urlset` within the 1 MiB response limit. Register individual maps explicitly. The collector does not traverse sitemap indexes or follow discovery redirects. It filters duplicate, cross-host and catalog discovery links before page sampling. A change to `lastmod` can trigger another observation. The date is excluded from publication evidence.

### Scheduling and retention

Each route becomes eligible on the first tick at least its interval after the previous batch completed. Ticks less than 60 seconds after completion do no network work. Every run retains the probe's three-link limit per feed, serial request budgets, publisher checks and durable subscription health. The scheduler reserves up to ten requests per route including article redirects. At the current 364-request limit it handles up to 36 routes per tick, prioritizing unpolled routes and then the oldest completion times. The receipt reports selected routes in `due` and the remainder in `deferred_routes`. Monitor deferrals when assessing actual refresh intervals.

A successful tick saves the journal, private snapshots and batch, publishes to the managed inbox and records index acknowledgement. The report distinguishes the offered `handoff` from the current manifest when an earlier empty batch was already acknowledged. Review the journal for individual feed failures.

The 90-day index retention rule does not remove the collector's private copies. For automatic cleanup of scheduled HTML and batch manifests, set the optional root policy field `spool_retention_days` to an integer from 1 through 90. Enable it only for batches approved for deletion after that interval. Each successful batch records its own expiry from completion in the health ledger. Changing the interval affects future batches. Removing the field pauses cleanup. Batches created while the option was off remain outside this mechanism.

After cooldown and handoff checks, each tick checks up to 256 expired batches, even when no feeds are due. The job checks the index acknowledgement, journal lock, manifest and available HTML digests before removing a batch. An expired current handoff is replaced with an acknowledged empty manifest. The receipt reports `expired_batches`. A lock conflict, altered payload, unexpected file or missing health ledger stops the tick before network access. If an unlink was interrupted, the next tick checks remaining files again. Keep manual labels outside snapshot directories. Preserve journals, locks, registry snapshots and the health ledger separately for audit. No cleanup runs while the schedule is stopped or a pending poll requires reconciliation.

Lock contention exits 75. A host stop, interrupted tick or failed handoff leaves `subscription-poll.json` pending. Later ticks refuse to send. Suspend the task and reconcile the private journal, upstream restriction and index acknowledgement before any operator-approved recovery. Preserve the original files. Changing the job directory or removing state to retry can duplicate requests.

Scheduled collection uses up to three page slots per feed. It first revisits pages captured before their declared publication once that time arrives. Next come unseen links in feed order, changed feed dates, then unsuccessful attempts starting with the oldest. Only links still present in the feed are eligible. The health ledger tracks all admitted links for the 30-day inactivity check, including links that did not fit this tick. Discovery alone never marks a page as indexed.

After the index acknowledges the batch, the job skips successfully exported pages with unchanged feed dates for seven days from the start of that poll. A changed policy or route cannot reuse that record. The ledger stores hashes of the route and URL binding and the feed dates. A feed date change can prompt a fresh page read but never establishes a verified date. The receipt counts skipped pages in `cached_pages` and eligible links beyond this tick's limit in `deferred_pages`. If a page changes without a feed date change, it becomes eligible again after expiry. Actual refresh depends on continued feed inclusion and available page slots.

An unambiguous E1 or E2 future publication sets a numeric refresh time in the ledger, overriding the normal cache when due. Day-only declarations use midnight in Beijing. A new capture must supply its own evidence. An earlier capture cannot become verified simply because time has passed.

After cooldown and handoff checks, a tick with no routes due still removes expired documents and their full-text entries from the existing index. The `not_due` receipt reports the count in `expired`. This cleanup makes no network requests.

## Score page dates and strict day queries

Run `python scripts/spec82-date-benchmark.py <page-labels.json>` to compare annotated dates and states against hashed HTML snapshots. Use `--strict-plan <plan.json> --strict-captures <captures.json>` to score strict day separately or in the same invocation.

For an admitted snapshot batch, run the following commands in the private spool with a restrictive umask. Choose a fresh labels filename. Between commands, review each saved page independently and fill in only `expected`. The template uses the capture instant and the UTC+8 calendar day. It leaves the status and publication blank and omits the article body.

```sh
umask 077
python3 -B "$WAG_ROOT/scripts/spec82-date-benchmark.py" --batch run.batch.json > run.labels.json
# Complete the labels before scoring.
python3 -B "$WAG_ROOT/scripts/spec82-date-benchmark.py" --batch run.batch.json run.labels.json --target-hosts common-hosts.json
```

Scoring rechecks the batch digest, page identities, order, timestamps and HTML digests. Keep the original batch beside its labels. Freeze the optional host list independently as a JSON array of 50 distinct common hostnames. The report identifies targets without dated labels and records the list digest. The 200-page shortfall is a planning aid. The 95% indicator applies only to dated labels and cannot establish coverage or independent review.

For a reproducible candidate list, use a closed UTC month that predates the
evaluation. Keep the report private and review the host selection before
collecting labels.

```sh
python3 -B "$WAG_ROOT/scripts/spec82-subscription-candidates.py" \
  --date-targets --month "$CLOSED_MONTH" --audit "$PRIVATE/gateway.jsonl" \
  > "$PRIVATE/common-hosts.json"
```

Pass the frozen report directly to `--target-hosts`. The ranking counts a
verified publisher once per distinct successful SPEC82 search trace, including
subscribed hosts. Ties use hostname order. Fewer than 50 distinct hosts or
conflicting trace records stop generation. The scorer records the source
month, audit digest, search count and frozen report digest.

Verified results favour hosts the extractor already handles. Compare the
ranking with independent usage data before freezing it. Keep an independently
selected array when the audit underrepresents common sites. Sample WeChat
articles separately if they fall outside the top 50.

Cross-check a frozen list offline against the 84 nonhistorical Chinese
queries. The first command uses only the pinned reference answers. They
cover 36 distinct hosts. The second requires captures for all 120 live
queries and adds a separate ranking of returned hosts regardless of date
evidence. Keep both reports private.

```sh
python3 -B "$WAG_ROOT/scripts/spec82-gateway-benchmark.py" --plan \
  --audit-date-targets "$PRIVATE/common-hosts.json" > "$PRIVATE/reference-hosts.json"
python3 -B "$WAG_ROOT/scripts/spec82-gateway-benchmark.py" --captures "$PRIVATE"/live/*.json \
  --audit-date-targets "$PRIVATE/common-hosts.json" > "$PRIVATE/live-hosts.json"
```

Each hostname counts once per query after merging www aliases. Empty
successful responses count toward `usable`. Failed, partial and degraded
responses count toward `excluded`. Review `unseen_targets` and entries
with `in_targets=false` in each ranking. These comparisons describe a fixed
query set and cannot establish monthly popularity. They leave the target
list and subscription registry unchanged.

### Prepare one date review across overlapping batches

When starting a new review, freeze the host list and the full set of original
batches before labelling. Keep snapshots beside their batch files. In a private
directory, generate a single blank template and fill in only `samples[].expected`
after reading each selected snapshot. Match `batch_sha256` to the original batch
to resolve relative snapshot names. Use the same inputs again for scoring.

```sh
umask 077
set -- --pool-batch first/run.batch.json --pool-batch second/run.batch.json \
  --target-hosts common-hosts.json
python3 -B "$WAG_ROOT/scripts/spec82-date-benchmark.py" "$@" > pooled.labels.json
# Complete the independent review before running the following command.
python3 -B "$WAG_ROOT/scripts/spec82-date-benchmark.py" "$@" pooled.labels.json
```

The tool validates all snapshots and selects the earliest capture of each
canonical page before running the extractor. It keeps pages outside the target
list. The template shows `coverage_before_review`, including missing hosts,
distinct HTML digests and WeChat article counts. These are candidate counts.
Use the scored dated-host and article counts for the actual review. Scoring
rebuilds the selection and rejects changes to the target file, batch set,
sample order or metadata. Keep the template private because it includes URLs.

### Combine existing independent reviews

To evaluate several independently reviewed runs together, keep each batch beside its labels and snapshots. Supply one pair per run.

```sh
python3 -B "$WAG_ROOT/scripts/spec82-date-benchmark.py" \
  --reviewed-batch first/run.batch.json first/run.labels.json \
  --reviewed-batch second/run.batch.json second/run.labels.json \
  --target-hosts common-hosts.json
```

Every run is validated before scoring. Each canonical page contributes its earliest reviewed capture once, regardless of input order or extraction success. Repeated batches and conflicting snapshots or reviews at the same instant stop scoring. For identical ties the lowest batch digest wins. The report links each outcome to its batch, records both input digests and reviewed and selected counts per run, and reports the number of repeat captures. Accuracy and coverage use the combined set of selected pages.

For a local index hit, both evidence records must identify the same original URL. The gateway's URL normalizer may remove tracking parameters from that URL to match the local source and result. A refusal, unfinished protection check or error contributes no verified hits. Any rows accompanying such a response count as unverified.

Review `coverage.by_host` alongside the accuracy figure. It separates all pages, pages with an annotated publication date and correct extractions. Hostnames combine the www prefix and bare host. The report counts distinct HTML digests, hosts with dated samples and dated pages from mp.weixin.qq.com. Check repeated snapshots and compare the hosts against the intended 50 common domains before using the roughly 200-page set for acceptance. Host counts alone cannot establish popularity or publisher independence. Keep reports private because they include source hostnames.

With `--target-hosts`, compare the overall accuracy with `coverage.target_sample.date_accuracy`.
The latter uses only pages with reference dates on the frozen hosts. It includes missed extractions in
the denominator. A subdomain counts only if listed, after normalizing www and trailing dots.
`excluded_pages` counts all pages outside the list. With no reference dates in the sample, accuracy
is null and the 95% check is false. Check `missing_dated_target_hosts` separately even when accuracy reaches 95%.

Check `coverage.wechat_dated_articles` and `coverage.wechat_dates_correct` for labelled HTTPS articles at
`mp.weixin.qq.com/s/<id>` and their correct date extractions. Missed dates stay in the article denominator.
The broader `wechat_dated_pages` host count also includes profiles and www aliases.

Use YYYY-MM for month labels and YYYY-MM-DD for other publication dates. Instant labels also require a UTC timestamp with milliseconds, such as `2026-10-13T05:00:00.000Z`. For instants, use the UTC date of that timestamp in `published_on`. The UTC+8 boundary applies when deciding calendar window membership. An invalid label stops scoring the manifest.

Before scoring, the evaluator checks that a manually assigned `verified` or `out_of_window` verdict agrees with both the observation time and the evaluation window. A rolling 24-hour verdict requires an instant. Day precision works only for the UTC+8 calendar window. A publication later than capture cannot support either verdict.

Review `coverage.duplicate_snapshots` for sample IDs sharing byte-identical HTML. The report flags different publication labels, including a missing date on only some copies. Different observation windows may legitimately change a verdict. The evaluator keeps the original page denominator and reports `unique_dated_snapshots` separately so repeated content is visible.

A page label may include `expected.reason` to check that the verdict has the specified reason. Use `conflicting_evidence` or `mismatched_evidence_url` with expected status `unknown`. Set the field to `null` to require an ordinary verdict without a fail-closed reason. The report gives reason matches their own denominator.

Freeze the query plan before collecting responses. The plan contains a `queries` array. Each entry has a distinct `id` and the exact `web_search` `arguments`, including `query`, `time_range` set to `day`, `time_window_strict` set to `true`, `news_mode` set to `verified`, and an explicit `news_window`. Capture JSON supplies the SHA-256 of the plan bytes as `plan_sha256` and an `attempts` array. Each attempt repeats the query `id` and `arguments` and includes the returned MCP envelope in `response` or one transport `failure` code (`connection`, `timeout`, `refused`, `upstream_error`, `invalid_response`).

Set `mode` to `live` on the capture file for a live strict-day run. The scorer checks the native protection summary against engine outcomes and binds the artifact, registry and configuration digests in `protection_identity`. Mixing identities stops scoring. A successful envelope with missing or inconsistent protection evidence earns no credit and all its rows count as unverified. Transport failures remain in the denominator without establishing an identity.

The report preserves the capture mode. Older captures without a mode are labelled `unspecified`. Keep those scores, synthetic tests and replays separate from live measurements. The mode alone cannot attest how a run was conducted.

The report counts every planned query, including refusals, empty results and missing captures. Coverage requires at least one returned publisher-verified result per qualifying query. The numerical gate requires a complete capture, at least 80% coverage, and zero non-verified results. The report contains counts and query IDs. Keep captures and independent annotations as evidence of how the queries were selected and run.

Save the original result URL, publication fields, and both evidence records in each strict capture. The scorer requires those records to agree with the returned publisher URL and publication date. It checks that date against the response's recorded evaluation time and requested window. Result rows inside a tool error count as non-verified.

### Replay the 30 historical days offline

Use an isolated archival copy of the pretokenized index (`index.sqlite` and `publishers.json`). Choose a new directory in a private workspace outside the checkout. The receipts contain article excerpts. Run from the repository root with Python 3.11+ and the gateway's Node dependencies installed.

```sh
python3 -B scripts/spec82-strict-replay.py --index "$ARCHIVE" --output "$PRIVATE/replay"
python3 -B scripts/spec82-date-benchmark.py --strict-plan "$PRIVATE/replay/plan.json" \
  --strict-captures "$PRIVATE/replay/captures.json" --strict-golden eval/spec82-golden-v2.json
```

The first command snapshots SQLite read-only and records digests of the snapshot and publisher registry. It invokes the local index module directly at each golden v2 reference clock. The separate local plan omits the provider language filter. No MCP traffic, external fallback, provider calls or publisher reads are involved. An index failure aborts the run. An empty search stays in the denominator. The second command independently recomputes the metrics saved in `score.json`.

Replay ignores ambient gateway expansion settings. For a second run in a separate output directory, pass `--expansion-sha256` with the approved digest of the archive's `expansion.json` and/or `--convert-chinese` for OpenCC. The replay snapshots the pinned vocabulary privately for all 30 questions. Captures and scores record the vocabulary digest and conversion switch.

Keep `local_index_replay` separate from the 150-query gateway benchmark. The elapsed times cover only local lookup. Archived pages can have been collected after the reference day, so replay does not establish historical live availability. `queries_with_verified_expected` counts queries matching an annotated publisher URL and publication day. `queries_with_verified` measures publisher date coverage for the 80% gate. Inspect the archive's provenance before using either measure for acceptance.

## Monthly discovery from verified results

For successful SPEC82 page-only searches the gateway adds `verified_sources`
to its existing audit event. It records the UTC completion month and distinct
hosts of verified E1/E2 publisher pages. Release probes are excluded. The
field contains no query, article path, title or response body. Keep these
logs and the resulting candidate list private.

Export the gateway's message text as one JSON event per line for a closed
UTC month. Include all rotated segments. Supply the active subscriptions
in the version 1 routes format above, including any other admitted feeds.
An empty registry must be explicit (`{"version":1,"routes":{}}`). Do not
substitute the disabled candidate catalog for the active registry.

```sh
python3 scripts/spec82-subscription-candidates.py --month 2026-11 \
  --audit /private/gateway.jsonl --subscriptions /private/active.json \
  --minimum-searches 5
```

Five searches is an example. Select the minimum frequency for the review
before ranking. Each trace contributes at most one hit per host, merging
the www prefix with the bare host. The report excludes active hosts, ranks
by descending search count then hostname, and limits suggestions to the
remaining slots below 300 routes. The script never edits the registry.
Obtain user confirmation and complete normal admission before adding a feed.
Missing monthly audit events prevent scoring. Partial logs only describe
observed activity and cannot establish complete monthly coverage.

## Automatic suspension of admitted feeds

Keep all journals for the same subscriptions in one persistent private POSIX
directory. Policy-bound coverage and snapshot runs share the mode-0600
`subscription-health.sqlite` there. Moving to a fresh directory loses the
history. Preserve this file across deployments and journal rotation. The
isolated catalog experiment without a policy does not manage subscriptions.

Each admitted route is checked before any feed or page request. The ledger
binds the source ID to its route, publisher and approved host. An identity
change under the same ID fails closed. A new item means a previously unseen
permitted publisher URL anywhere in the parsed feed, including entries beyond
the three-page validation sample. Only hashes of those links are retained in
the ledger. Reordering and date changes alone do not indicate new items.
This measure describes feed discovery, independently of page verification.

Thirty consecutive completed UTC days with actual fetches and no new item
disable a subscription on its next check. A day without an observation breaks
an incomplete streak. A later failure cannot cancel a new item seen earlier
the same day. Suspensions survive restarts. The journal records
`subscription_disabled` with zero requests. No timer re-enables the source.
The catalog and publisher registry stay unchanged.

For a closed UTC month, include `--health-directory /private/spool` with
the monthly candidate command, or list suspensions independently of search logs:

```sh
python3 -B scripts/spec82-subscription-candidates.py --month 2024-02 --health-directory /private/spool
```

The read-only report lists the source ID, effective suspension date and
`fetch_failed` or `no_new_content` in `auto_disabled`. A missing ledger fails
the report. Neither monthly reporting nor journal aggregation makes a request.

## Offline acceptance / handoff

```sh
python scripts/spec82-subscription-probe.test.py
```

All embedded fixtures are explicitly **synthetic/offline**, using ephemeral local HTTP/TLS,
trusted test-only DNS/socket mapping, temporary certificates and the actual HTML evidence bridge.
These mappings are not CLI options and do not weaken live DNS/TLS gates. OpenSSL is required for
the real TLS fixture (failure is not silently skipped). Test temporary files stay outside the repo.

Behavioral RED/GREEN receipts and broader verification results belong in #99/#82 and the PR.
The existing CI discovers `scripts/*.test.py`; no CI file, package, lock, catalog, production
reader/server/search/evaluator or #96-owned file changes are required. Complete exact-head Linux
CI and independent default review remain necessary. No merge/close or production rollout is done
by this writer; the live 91-route/max-three-pages validation is default's post-review handoff.
