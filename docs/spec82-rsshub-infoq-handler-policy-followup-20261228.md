# InfoQ handler and route-policy review — 2026-12-28

## Scope

Review of the pinned RSSHub candidate `/infoq/recommend` at commit
`acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6`. The route handler is
`lib/routes/infoq/recommend.ts`, SHA-256
`ba7265598a1b86d6b8241d723a8ab76536b4b0f26287bf29384e24c94239d754`.
Its helper `lib/routes/infoq/utils.ts` at the same commit has SHA-256
`05a15d7a9567fb98b7889d1cd5ee50871e3e8dad295f6bfa56acce1faba69e20`.
This supplements the 91-route inventory and does not change the candidate
catalog or admit a source.

## Handler behavior

The handler POSTs to `https://www.infoq.cn/public/v1/my/recommond` with a
default list size of 30. The helper processes all returned list entries with
`Promise.all`. For each entry it POSTs to
`https://www.infoq.cn/public/v1/article/getDetail`, then may GET a
`content_url` from that response. The helper includes parsed article content
in the resulting feed description. For N returned entries the helper can launch N parallel
detail loads on cache misses and fetch up to N additional content URLs.
The requested size of 30 does not cap the returned array locally. The
`content_url` hosts and paths cannot be determined without invoking the
publisher API, which was not done.

## Read-only publisher policy observations

On 2026-12-28 UTC, `https://www.infoq.cn/robots.txt` returned HTTP 200,
206 UTF-8 bytes, SHA-256
`1e4c6eb0a4aaf3610cfe4185584578c15cfa7cdb4bceb4568b1ed3fafe37c30e`.
Two read-only GETs were made to inspect and hash this policy resource, both
with `WAG-Source-Review/0.1`. One homepage GET identified the About link.
The applicable wildcard group disallows `/data/`, `/plus/`, `/content/`,
`/*.php$`, `/*.asp$` and `/feed/`. The two literal API paths in the pinned
handler do not match those disallow rules. This does not decide the unknown
dynamic `content_url` path, and robots is not a content-use license.

The official `https://www.infoq.cn/about` page returned HTTP 200 and 7,572
bytes, SHA-256
`6e5917bde2a56ae4e846ec4d3e32982b46d77cd8731a26d27d53dc650c3bbc45`.
Four read-only GETs were made to inspect and hash the same policy page.
Its visible title and metadata describe the company and services. The
retrieved page did not expose a copyright grant, user agreement or content
aggregation permission. No terms or license was inferred from that page.

## Decision

Keep `/infoq/recommend` disabled. Permission for automated API access and
redistribution or display of article content is not established. The
unresolved dynamic content URL may also enter a path disallowed by robots.
Do not invoke the RSSHub route, publisher API, article endpoint or content
URL until source-specific rights and every dynamic host/path are reviewed.
Static review fetched the handler once and its helper twice. This review
made no feed, article, detail API or RSSHub route requests and does not
complete #141.

The machine-readable observation is in
[`spec82-rsshub-infoq-handler-policy-followup-20261228.json`](spec82-rsshub-infoq-handler-policy-followup-20261228.json).
