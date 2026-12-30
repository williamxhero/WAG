# Controlled parser route probes

- Date: 2026-12-25 UTC
- Active native artifact: `ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c`
- Native manifest SHA-256: `0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65`
- Corpus: frozen SPEC82 50-query corpus
- Scope: one direct/proxy pair for each currently enabled engine, three query pairs total
- Results: ChinaSo News q026 and Yandex q001 returned 10 parsed results on both arms. Bing q001 returned `redirect_refused` on both arms.
- Accounting: 6 network connection attempts and 9 protected ledger reservations across the three pairs, with 0 unknown outcomes
- Parser provenance and per-arm results: see the three JSON receipts in this directory

The installed route probe loaded the approved parser artifact and used the shared protected ledger. It did not submit queries through the running SearXNG service or WAG gateway. The settings input for each run was a temporary explicit single-engine parser fixture because the protected production file uses `use_default_settings`; the live `/config` endpoint separately confirmed that ChinaSo News, Bing, and Yandex were enabled. These receipts are parser route evidence only and are excluded from active-service supply and P0 quality scoring.

No strict-day query or publisher-page verification was performed. Quark was not probed because its approved native profile keeps it disabled. No production configuration or ledger rows were edited directly. Reports contain bounded outcomes and counts without result URLs or bodies.
