# RSSHub unobserved handler-host queue — 2026-12-28

This report is a static difference between literal URL hosts in the pinned 91 handler inventory and the dated robots observations. It identifies 71 host strings that do not yet have a corresponding robots observation in the retained reports.

The list is a review queue, not a permission decision. It can contain dynamic placeholders, examples, documentation links, CDN hosts or third-party services. Each entry retains the route and handler source that produced the string. No network request occurred while generating the report. Before any source admission, each real upstream path still requires route-level robots review, terms review and owner authorization.

This queue narrows the remaining #141 work and does not authorize feed sampling or complete the issue.

## Review classes

The queue is grouped for bounded follow-up. Counts are derived from the bound JSON report.

- `dynamic_or_placeholder` — 9 strings containing template or placeholder tokens. These are not permission targets until a concrete runtime host is identified.
- `documentation_or_rsshub_service` — 2 RSSHub documentation/service hosts. They are retained for provenance and are not publisher permission targets.
- `publisher_or_upstream_host` — 60 literal publisher or upstream hosts. Each still requires route-level robots and terms review before any admission decision.

The classification is triage metadata, not an admission decision.
