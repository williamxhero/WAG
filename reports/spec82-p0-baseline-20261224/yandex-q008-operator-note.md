# Yandex q008 follow-up

This note preserves an authorized live probe invocation that failed preflight. It is deliberately excluded from batch-summary.json.

- WAG source was exact-head CI commit 224b987ada5ca1cf3c6decb315f157443f73c85c.
- The probe used the approved A artifact ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c and canonical manifest SHA-256 0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65.
- The frozen plan identifies q008 as an eligible general query. The command selected the Yandex direct/proxy pair and the approved local proxy route.
- The CLI exited with input_or_storage_error and partial=true. It did not create the requested JSON report file because the deployed release intentionally excludes the reports/ directory.
- The probe calls corpus_pair before starting its native worker. Its fixed-corpus path pointed into the absent deployed reports/ directory. This exception occurred before worker creation, native ledger access, reservation, or transport startup, so this invocation sent zero requests and created zero reservations.
- Native read-only admission checked after process exit returned available, with the pinned artifact, config, and registry digests. No route-probe process remained.

The missing frozen query input is now duplicated under eval/ and included as a required release artifact. A focused offline test checks q008 from the installed CLI path. The failed invocation remains excluded from scoring. It was not retried before the fixed corpus artifact passes exact-head CI and a controlled release.
