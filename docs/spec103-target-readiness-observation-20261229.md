# Target readiness observation — 2026-12-28 UTC

At 2026-12-28T17:46:13Z, the target-local core-only healthcheck exited 0. Gateway and Crawl4AI returned HTTP 200. The Playwright MCP handshake returned HTTP 400 and was classified healthy by its check. Gateway /readyz was HTTP 503 with core_ok=true and public_connectivity_ok=false. SearXNG configuration was HTTP 200 with 3 categories and 3 engines. Crawl4AI was initialized and ready. The public SearXNG and egress dependencies were both public_unknown=true, status=not_checked, lookup_reason=evidence_unknown.

The standard full healthcheck exited 1 with the public_connectivity reason. The egress proxy restart count was 0. These are consistent with a healthy core and unavailable current public-connectivity evidence.

Both commands are read-only health checks. They requested local health/readiness endpoints only. No engine search, provider canary or egress probe was performed. This does not establish live supply or consume a release check. Full machine-readable receipt is in the adjacent JSON file.
