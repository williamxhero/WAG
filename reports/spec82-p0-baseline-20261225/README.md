# Controlled live parser route probe

- Date: 2026-12-25 UTC
- Probe artifact: `138dd978a84776f460cdf83961393082bf2be141b5fa3a19f0e494349544ade8`
- Probe manifest SHA-256: `c00ac3eec1d522f281a8cccc49a7d887735119771019290560701166205209b8`
- Query: Yandex `q001` from the frozen 50-query corpus
- Arms: one direct request and one proxy request
- Result: both parser arms returned `ok` with 10 parsed results; 2 arms attempted, 3 ledger reservations, 0 unknown arms. The direct arm reserved once and the proxy arm reserved twice. The report's top-level `counts.reserved=2` counts arms with a confirmed reservation, while the per-arm wire metrics sum the actual ledger reservations to 3.
- Runtime boundary: the isolated route probe loaded the approved parser artifact and used the shared protected ledger. It did not send searches through the running SearXNG service. The target SearXNG service was running artifact `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c` at the time, so this receipt is excluded from active-service supply and P0 quality scoring.
- Limits: one parser query, no publisher-page verification, no strict-day evidence, and no production processor result.
- Temporary settings derived from the protected production settings were removed after the probe. No production configuration or ledger rows were edited directly.

## Active-artifact parser route probe

- Date: 2026-12-25 UTC
- Probe artifact: `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`
- Query: Yandex `q002` from the frozen 50-query corpus
- Arms: one direct request and one proxy request
- Result: both parser arms returned `ok` with 10 parsed results each. The two reserved arms (`counts.reserved=2`) used three ledger reservations, one direct and two proxy. Neither outcome was unknown.
- Runtime boundary: this probe used the parser artifact matching the active SearXNG artifact at collection time. It loaded the parser in an isolated route-probe process and did not submit searches through SearXNG or the WAG gateway. It is parser route evidence only and is excluded from active-service supply and P0 quality scoring.
- Limits: one parser query, no publisher-page verification, no strict-day evidence, and no production processor result.
- Saved sanitized report: `yandex-q002-live.json`. No raw result URLs or bodies are included.
- Scorer output: `batch-summary.json`, generated from q002 only. It records one covered Yandex general query, leaves strict-day unevaluated, and remains partial as a baseline.
