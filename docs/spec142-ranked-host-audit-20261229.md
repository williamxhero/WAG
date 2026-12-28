# SPEC142 independent date sample, 2026-12-29

The [aggregate receipt](spec142-ranked-host-audit-20261229.json) fixes a 50-domain evaluation sample. It measures the intersection of the existing Chinese publisher catalog with global domain popularity. WAG user frequency, article availability, permission to collect pages and date accuracy remain separate questions.

## Sampling method

The [pinned inventory](spec82-rsshub-handler-host-inventory-20261228.json) has 91 routes and 62 distinct publisher hosts after normalizing www and trailing dots. Only publisher fields enter selection. Handler APIs, redirects and parent-domain fallbacks do not count. Of these hosts, 56 appeared directly in [Tranco X8LJN](https://tranco-list.eu/list/X8LJN). We selected the first 50 in ranking order and sorted the resulting array alphabetically. WeChat articles remain a separate sample. Two wildcard placeholders retained their row positions and could not enter the cohort.

[Tranco metadata](https://tranco-list.eu/api/lists/date/2026-12-27) describes a November 28 to December 27 window with Dowdall aggregation and pay-level domain filtering. Tranco by Le Pochat et al. combines Cisco Umbrella, Farsight, Majestic, CrUX and Cloudflare Radar. See [provider attribution and license terms](https://tranco-list.eu/). The ranking and host-level output stay outside the repository.

The [reference comparison](spec82-subscription-probe.md) examined 84 Chinese queries outside strict-day. Their expected URLs represented 36 hosts, four in the sample. The other 46 targets need independent coverage. No new search, feed request or publisher page retrieval took place. The ranking can favor broad platforms and miss subdomains. This selection does not change any route admission.

## Reproduction

Use a private directory with a new output path. The selector verifies both input digests, normalizing only line endings in the inventory. Compare the target digest in both outputs with the receipt.

~~~sh
curl -fL https://tranco-list.eu/download/X8LJN/1000000 -o "$PRIVATE/X8LJN.csv"
python3 -B scripts/spec142-host-sample.py --ranking "$PRIVATE/X8LJN.csv" \
  --private-targets "$PRIVATE/common-hosts.json"
python3 -B scripts/spec82-gateway-benchmark.py --plan \
  --audit-date-targets "$PRIVATE/common-hosts.json" > "$PRIVATE/reference-hosts.json"
~~~

Use the same array for the date benchmark. Independently label approximately 200 permitted pages and compare the extraction result with those labels. Strict-day coverage requires separately observed queries.
