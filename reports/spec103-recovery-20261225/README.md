# Protected sender recovery and follow-up sample

- Date: 2026-12-25 UTC
- Approved native artifact: `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`
- Native manifest SHA-256: `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`
- Recovery: `terminated_sender`, recovery ID `6`, one terminated unfinished dispatch
- Post-recovery admission: `available`
- Sender state: WAG, SearXNG, Crawl4AI, Playwright, egress proxy and WAG health/cleanup timers restarted after recovery
- Post-restart readiness: `core_ok=true`, public connectivity `degraded`; SearXNG search and egress evidence remain `not_checked`

The first active gateway capture (`general-zh-01`) returned a typed protection refusal with `blocked_reason=unfinished_attempt`. Its receipt remained in the private server directory. No query was retried. The authorized native terminated-sender maintenance command recorded the interrupted dispatch as unknown and returned recovery ID 6.

A separate capture using the next frozen non-historical query (`general-zh-02`) returned a typed partial refusal. Bing was refused with `cooldown` and reserved zero requests. Yandex recorded one connection attempt, one HTTP attempt, two ledger reservations, and `runtime_error`. The capture wrote `pending-or-stopped.json` and was not retried.

These results are active WAG gateway evidence. They do not establish successful search supply, strict-day compliance, publisher-page verification, or SPEC82 P0 quality. The protected engine cooldown remains in force. No ledger file or row was edited directly.
