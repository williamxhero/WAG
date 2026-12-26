# SPEC82 RSSHub offline image acceptance — 2026-12-25

This receipt covers the pinned RSSHub image and isolated browser runtime only. It is not a feed sample or source-admission decision.

## Environment and image

- Compose image: `ghcr.io/diygod/rsshub@sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa`
- Platform: `linux/amd64`
- The exact pinned image was already present in the local Docker image store. The acceptance used `--pull never` and made no registry request.
- The WSL Docker integration is unavailable in this host. The same Compose configuration was rendered and passed `runtime/rsshub/verify.py` with the Windows Docker CLI.

## Isolated runtime result

Only the Compose `offline` service was started. The container used network mode `none`, had no published ports and no mounted volumes. The running image ID matched the pinned image reference and the container reached `healthy`.

Inside the container, `GET http://127.0.0.1:1200/healthz` returned HTTP 200 with body `ok`. The bundled Chromium launched and rendered a local inline HTML heading. The runtime reported Chromium `156.0.8078.4` and Node `v26.14.0`.

The temporary Compose project and its volumes were removed after the check.

## Offline catalog check

After the browser test, `python3 -I -B runtime/rsshub/catalog.py` ran in a
separate read-only container using the same image with networking disabled.
The check uses the bundled RSSHub registry helper and Hono router with all
publisher modules removed. The first middleware returns the ordered matches
without invoking any feed callbacks. The
subscription tests separately compare the JSON catalog with `sources/feeds.yaml`.

All 91 candidate paths matched a pattern. Eleven matched multiple patterns,
including all three `/gov/zhengce` candidates. The report records the first
pattern as `selected` and retains the complete ordered list in `matches`.
For example, `/gov/zhengce/zuixin` precedes the generic category route.
For the New York Times daily briefing, only the lower-priority language
pattern declares a browser requirement.

| Registry flag on the first matching pattern | Candidate paths |
| --- | --- |
| Browser required | `/bilibili/hot-search` |
| Anti-crawler warning | `/gov/ccdi/yaowenn`, `/huxiu/article`, `/zhihu/hot`, `/toutiao/channel/news_hot` |

Route parameters can match a pattern even when a publisher does not support
the requested category. Keep all candidates disabled pending individual review.

## Acceptance boundary

No RSSHub route, publisher page, or provider was contacted. This receipt does not establish route terms, robots permission, source admission, feed availability, publication-date quality, the first approved live sample, or production deployment. Those #141 and downstream #142 gates remain open.
