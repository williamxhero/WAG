# State Council document-library route policy follow-up — 2026-12-29

## Scope

This review covers /gov/zhengce/zhengceku/bmwj at pinned RSSHub commit acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6. It reads handler source and robots/statement evidence. No category listing, article, RSSHub route or feed was requested.

## Handler behavior

The pinned lib/routes/gov/zhengce/zhengceku.ts is 1,388 bytes, SHA-256 ed44ff77385112ad3697db16bcaddec7bdf43b0207d8894ce33bc41ca349a763. It uses http://www.gov.cn/zhengce/zhengceku/bmwj/ as the list page and projects title, link and date metadata from list items. This handler does not fetch article details. Relevant source lines are 23–39.

## Robots and terms

A no-follow HTTP GET to www.gov.cn/robots.txt returned HTTP 301 to HTTPS with an empty body. A separate bounded request observed the HTTPS destination as HTTP 200, 811 bytes, SHA-256 5291b88da747d0481465f4c92e13eb5dbc8dccb981bcb47ab7f2db66275bd375. No saved Disallow rule matches /zhengce/zhengceku/bmwj/. This describes robots behavior only.

The reviewed www.gov.cn statement restricts commercial verbatim republication and says internet sites must obtain authorization before reposting supplied content or services. No authorization for this feed is evidenced.

## Decision

Keep disabled. The route list endpoint was not requested, and robots path treatment alone does not establish source-use permission.
