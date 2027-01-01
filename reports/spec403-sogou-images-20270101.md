# Sogou Images qualification

Sogou Images became the WAG default for image searches on January 1, 2027 UTC. The search API returned complete metadata in three protected samples. The only direct original image check failed with HTTP 403. These samples do not establish ongoing availability.

## Observations

| Query | Entry point | Native rows | Returned rows with title, original, thumbnail and page | Elapsed |
| --- | --- | ---: | ---: | ---: |
| 杭州西湖 | Installed WAG, named engine | 48 | 20 | 1662 ms |
| giant panda | Installed WAG, named engine | 47 | 20 | 1616 ms |
| 黄山云海 | Production MCP web_search, default images | 48 | 20 | 1847 ms |

Each request recorded one connection, one HTTP attempt and one reservation. MCP listed only web_search and web_read. All 20 rows in the default sample mentioned 黄山 or 黃山 in the title or description. Ten originals used HTTPS and ten used HTTP across 15 hosts. A separate local request for the second original at q5.itc.cn returned HTTP 403 and HTML. Testing stopped before requesting the thumbnail. The response does not establish why delivery failed. No paid provider was involved.

## Deployment and evidence

[WAG #517](https://github.com/williamxhero/WAG/pull/517) shipped at 26846cecb with [fork #53](https://github.com/williamxhero/searxng-ex/pull/53) at b809616cf. [CI](https://github.com/williamxhero/WAG/actions/runs/53200729898) passed all four jobs. Network-isolated startup with a ledger copy returned HTTP 200 for both configurations. The candidate enabled 31 definitions and rollback enabled 30. Neither enabled YaCy. Production amendment 16 added only Sogou Images. UXWing, selfh.st Icons, Frinkiac and FindThatMeme remained available by name. Native admission was available. Public readiness remained degraded with one default general engine against two required.

| Receipt | SHA-256 |
| --- | --- |
| Native response for 杭州西湖 | 1385f1b2651e1c6093a7fd8fb89c82e0557144c331a5e5594c52674b1015f6fc |
| Native response for giant panda | d0a7c640e5fe382bc8fe8f72fa8fb4144df0a408d8cb1c0a057a526892321731 |
| Serialized MCP structured content for 黄山云海 | 6063e777fb15b1a8d2c0eaec49d6e2b3f4608beb7b368b63604c5737286f0a5a |
