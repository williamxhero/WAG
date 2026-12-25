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

## Restart and read-only admission follow-up

After the owner authorized a restart, the target's WAG and SearXNG units were active while the egress proxy, Crawl4AI, Playwright, and WAG healthcheck timer were inactive. The committed startup order was applied to SearXNG, egress proxy, Crawl4AI, Playwright, and WAG. The WAG healthcheck and artifact-cleanup timers were started. All seven units reported active afterward.

The installed `healthcheck.sh --core-only` exited successfully. Process, gateway, Crawl4AI, and Playwright checks passed, and the readiness response reported `core_ok=true`. It reported public connectivity as degraded and kept SearXNG search and egress evidence `not_checked`.

A single read-only native `check-admission` initially returned `provenance_error` because the command paired `/data/web-access-gateway/config/searxng/protection-artifact.json` with the SHA-256 belonging to `/data/searxng/config/protection-artifact.json`. The WAG-side file hashes to `fd27c5f779adfa6ff9b0e7ead0d127ab5c32b31e694816c178256b87c0634a79`; the SearXNG-side file hashes to `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`.

The command was rerun read-only with the SearXNG-side path and matching digest. It returned `admission=available` with artifact `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`, config `a3c74f673a20630d1ab7ea1f62ff82d22fc20eef8f9259620fdb3d2ddf1f0cc1`, and registry `70cee163a44e8605db16e1fc1c7b7fb7fe7fdbd675100e27f58abdf2d3fef03d`. A subsequent read-only `snapshot` validated the same descriptor but returned no `public_snapshot`, leaving public evidence unknown. No sender query, retry, ledger mutation, or settings change followed. Live sampling remains stopped while public evidence is unknown.
