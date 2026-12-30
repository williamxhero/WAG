# Historical search coverage for #142

The [aggregate receipt](spec142-date-source-audit-20261229.json) covers five legacy reports read on the target on 2026-12-28 UTC. No search or page request ran. To reproduce, run the following from the target project root with the audit script from this revision.

```sh
python3 -B scripts/spec82-date-source-audit.py --golden eval/spec82-golden-v2.json \
  reports/pr68-search-production.json reports/pr66-search-quality-probe-20261009T042833Z.json \
  reports/integration-search-20261009T1540Z.json reports/release31/production-probe-html.json \
  reports/release31/production-probe.json
```

The script accepts zh-CN rows with a positive success flag or a matching, validated query echo according to the report format. It counts empty searches and groups repeated queries after case folding and whitespace normalization. Hostnames lose a trailing dot and leading www. Each host counts once per distinct query. Input hashes allow a private replay without publishing search text, result URLs or a host list.

Ten qualifying searches included two empty responses. The 116 result rows covered only two distinct queries. Each of 44 hosts appeared for just one query. None was the WeChat article host. The pinned reference set had 36 hosts across 84 Chinese queries outside strict-day, with only one host in common.

This sample cannot establish a frequency ranking of 50 common publishers. Adding six reference hosts would still leave the selection biased. Keep the target list unfrozen pending independent usage evidence. The reports provide no independently labeled page snapshots or strict-day measurements. Follow the [date benchmark procedure](spec82-subscription-probe.md) for those separate checks.
