# Yandex q008 follow-up

This note preserves an incomplete authorized live probe invocation. It is deliberately excluded from batch-summary.json.

- WAG source was exact-head CI commit 224b987ada5ca1cf3c6decb315f157443f73c85c.
- The probe used the approved A artifact ec7caa060bac66d4fcc14e5d136fd38958b05f65c40376ced60917906119d75c and canonical manifest SHA-256 0888df9b02ce7b6f900bc5862a89503f4b70f8c70c32dfa20354966cf2afef65.
- The frozen plan identifies q008 as an eligible general query. The command selected the Yandex direct/proxy pair and the approved local proxy route.
- The CLI exited with input_or_storage_error and partial=true. It did not create the requested JSON report file.
- Native read-only admission checked after process exit returned available, with the pinned artifact, config, and registry digests. No route-probe process remained.

Because the CLI did not retain its per-arm receipt, the request count, reservation count, route outcomes, and parsed result count are unknown. This pair is not scored, no request was retried, and no result is inferred from the admission check. Further sampling on this path is paused pending an input/error-path fix and a receipt-producing no-send reproduction.
