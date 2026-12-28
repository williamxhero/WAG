# CSRC route handler and policy follow-up — 2026-12-29

## Scope

This review covers `/gov/csrc/news` at RSSHub commit `acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6`. It reads the pinned source and performs one HTTP robots-path check. It does not request a CSRC list or article, an RSSHub route, or a feed.

## Handler behavior

The pinned [`lib/routes/gov/csrc/news.tsx`](https://raw.githubusercontent.com/DIYgod/RSSHub/acc16e001e9c28ce7a5d7eea1cd671b0f3e6adc6/lib/routes/gov/csrc/news.tsx) is 3,814 bytes with SHA-256 `87186adc870416146905a89fe51df893daa60cedfe749e782c855c2584535229`. It uses HTTP and accepts a category suffix. With channel metadata it calls `/searchList/${channelId}` using `_pageSize=18`, then includes `contentHtml` and attachment links. Its fallback fetches all linked articles and embeds their full `.detail-news` HTML using `Promise.all` without an explicit concurrency bound. Relevant source lines are 29–36, 38–71 and 72–95.

## Robots and terms

The HTTP request to `http://www.csrc.gov.cn/robots.txt` returned HTTP 200 with `text/html`, 221,530 bytes, and SHA-256 `d2ecebbf9be0fa91591beb6f6654f89d4aaa9eed80ce1809ee9b1f54b666fb27`. It was an HTML homepage response, not a robots document, so no path decision can be derived. The earlier HTTPS robots observation in the terms report was HTTP 302 and was not followed.

The existing site statement review is bound in `docs/spec82-rsshub-terms-review-20261228.json`. It identifies CSRC as the owner of site information and says information may not be changed, sold or leased without permission. Permission for this route's collection and display remains unestablished.

## Decision

Keep the route disabled. Robots and homepage responses do not grant content reuse permission. No CSRC list or detail request was made.
