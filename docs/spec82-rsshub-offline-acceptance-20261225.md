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

## Acceptance boundary

No RSSHub route, publisher page, or provider was contacted. This receipt does not establish route terms, robots permission, source admission, feed availability, publication-date quality, the first approved live sample, or production deployment. Those #141 and downstream #142 gates remain open.
