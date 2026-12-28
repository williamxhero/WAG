# State Council document route handler-policy review — 2026-12-29

## Scope

This review covers /gov/zhengce/wenjian at pinned RSSHub commit acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6. It checks the pinned handler, an HTTP robots request to its actual upstream host and the existing publisher-statement record. No list, search result, article, route or feed was requested.

## Handler behavior

The pinned lib/routes/gov/zhengce/wenjian.ts is 2,251 bytes with SHA-256 726bad18ce0b57f72541607b24113c909da4d8ac4d1589eaab00c48cd382aa20. It calls http://sousuo.gov.cn/list.htm with a default n value of 20 and optional document-type filtering. It maps list titles, links and publication dates, fetches every selected detail concurrently and embeds #UCAP-CONTENT HTML. Relevant source lines are 35–68.

## Robots and terms

The prior robots inventory recorded a transport error for sousuo.gov.cn. One bounded HTTP GET to its robots.txt again ended in RemoteDisconnected without a response. No route-path policy can be established from that result.

The reviewed www.gov.cn statement restricts verbatim republication and says internet sites need authorization to repost content or services supplied by other units. The candidate's request host is the separate sousuo.gov.cn subdomain. The statement does not establish permission for this handler's collection or full-detail HTML redistribution.

## Decision

Keep disabled. No list/detail or feed sample was made, and source permission remains unestablished.
