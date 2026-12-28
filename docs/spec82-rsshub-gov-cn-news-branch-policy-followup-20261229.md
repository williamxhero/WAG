# Government news branch-specific policy follow-up — 2026-12-29

## Scope

This review covers /gov/cn/news/bm and /gov/cn/news/yw at pinned RSSHub commit acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6. It maps only these UID branches in their shared handler. No government news JSON, dynamic article, RSSHub route or feed was requested.

## Exact branch behavior

The pinned handler lib/routes/gov/cn/news/index.ts is 8,099 bytes, SHA-256 ede8f479c43800c50261c1f23ac69275ef906aab77477301ff8a822d9e8f6c45. The bm branch requests https://www.gov.cn/lianbo/YAOWENLIEBIAO.json. The yw branch requests https://www.gov.cn/yaowen/liebiao/YAOWENLIEBIAO.json. Each uses the first 20 entries and fetches the returned article URLs for descriptions. The same file’s separate zhengce branch uses sousuo.www.gov.cn; that host is not used by bm or yw. Relevant source lines are 34–43, 123–140 and 149–160.

## Robots and terms

The saved www.gov.cn robots response is HTTP 200, 811 bytes, SHA-256 5291b88da747d0481465f4c92e13eb5dbc8dccb981bcb47ab7f2db66275bd375. Its wildcard rules contain no matching Disallow for /lianbo/ or /yaowen/liebiao/. This applies to robots path policy only. No JSON list or dynamic detail URL was requested.

The reviewed www.gov.cn statement at /home/2014-02/23/content_5046258.htm restricts commercial verbatim republication and says internet sites must obtain authorization to repost supplied content or services. No authorization for these routes is evidenced.

## Decision

Keep both candidate routes disabled. This corrects the branch-to-host mapping and does not grant source-use permission.
