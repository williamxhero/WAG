# MIIT route handler and policy follow-up — 2026-12-29

## Scope

This review covers `/gov/miit/zcwj` at RSSHub commit `acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6`. It reads pinned handler source, makes one HTTPS robots request, and checks the existing homepage-link inventory. No MIIT search API, policy article, RSSHub route, or feed was requested.

## Handler behavior

The pinned [`lib/routes/gov/miit/zcwj.ts`](https://raw.githubusercontent.com/DIYgod/RSSHub/acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6/lib/routes/gov/miit/zcwj.ts) is 2,286 bytes with SHA-256 `7fc96b2c3c3ed97fb9896d823905ff958997025551d2e01f762edf02c764a47d`. It requests `/search-front-server/api/search/info` over HTTPS with `cateid=196`, `p=1` and `pg=10`, then emits titles, links, publication times and the first available `infoContent` field as descriptions. Relevant source lines are 23–43 and 45–68.

## Robots and homepage candidate

`https://www.miit.gov.cn/robots.txt` returned HTTP 404, 146 bytes, with SHA-256 `55f7d9e99b8e2d4e0e193b2f0275501e6d9c1ebd29cadbea6a0da48a8587e3e0`. A missing robots file does not grant permission.

The existing homepage-link inventory contains one broad keyword candidate. Its label and URL identify a motor-vehicle and new-energy vehicle catalogue notice, not site terms or a copyright statement. The candidate page was not requested. No terms or written permission were established.

## Decision

Keep the route disabled. Do not infer permission from a robots 404 or an unrelated policy-document link.
