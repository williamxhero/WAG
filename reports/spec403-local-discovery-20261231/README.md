# Local engine discovery

Use these historical observations to locate untested candidates for #403. They do not determine which engines are enabled in production. Compare the current fork with this snapshot by running the following from the WAG root with PyYAML installed.

```sh
python3 -IB scripts/searxng-inventory.py /path/to/searxng-ex reports/spec403-local-discovery-20261231/*.json
```

The output groups unobserved engine names by category. Suspensions do not establish an upstream request. API key hints reflect declarations only. Inspect the adapter before treating a candidate as free. The report reads literal module defaults and settings without executing provider code or evaluating runtime setup.

## Inputs

Sogou web returned HTTP 302 after 361 ms for 北京大学 on January 1, 2027. The redirect contained a CAPTCHA signal and the response body was empty. Testing stopped without following the redirect. The exact target was not retained. This does not establish the cause of the earlier crash. The [Sogou Images observations](../spec403-sogou-images-20270101.md) cover a different endpoint.

Fireball rejected the settings POST with HTTP 403 on January 1, 2027. The local test used the fork's request builder and stopped before sending the query. The inventory counts this as `setup_only` and reports the denial under `setup_reasons`. This observation provides no web or news results and does not identify the cause of the denial.

SearchRockit returned HTTP 200 in 643 ms for 北京大学 at 22:12:50 UTC. The adapter returned no rows. All six result cards concerned SearchRockit's objection to SearXNG traffic. The receipt classifies this response as access denied. The response SHA-256 was `9993116038e096518f54d52d389d8cee695a091e69088ea3c1cb15283cbe6df4`. No follow-up request was sent.

Use `category_counts` to distinguish missing samples, suspensions and returned results within each category. Each name counts once per category. Categories overlap. A mixed history includes multiple outcomes even if the latest sample returned results.

- `free.json` contains 64 web and news discovery records. One exception was replaced with a generic error label.
- `image.json` contains 50 image discovery records with result attribution.
- `supplement.json` records individual local attempts using the fork's request builders. Yep, PrivacyWall and Fastbot returned HTTP 403. Gabanza failed to connect and Vuhuv timed out connecting. Neither returned an HTTP response. Fynd returned ten matching titles from ten hosts in 2.103 seconds for 北京大学 using the original XPath adapter. No retries were sent.

`outcome_counts` counts each matched engine once. A name with different outcomes across receipts appears only under `mixed`. A single nonempty sample cannot establish consistent availability.

The image CI job also runs `scripts/searxng-candidate-acceptance.py` inside an isolated network namespace. Synthetic responses test request construction and parsing for 26 general search adapters. These fixtures never count toward the live inventory.

Sina returned ten news results for 人工智能 at 21:52 UTC and ten for 新能源汽车 with the day filter at 21:55 UTC. The first request used the generic adapter and the second used [fork PR 45](https://github.com/williamxhero/searxng-ex/pull/45). One day result displayed a relative age. The final parser replayed both responses in UTC, Shanghai and New York and preserved all 20 numeric epochs. Nine unrestricted results and all ten day results were within 24 hours of retrieval. The two queries differ, so these observations cannot isolate the effect of filtering. The epochs are search metadata.

T-Online returned HTTP 201 for 北京大学 at 21:29 UTC. The response contained a CAPTCHA form and no web result container. Testing stopped immediately. The inventory records a challenge for this engine.

Purili web returned ten results from ten hosts for 北京大学 in 1.425 seconds at 21:26 UTC. The first result was a word game and the fifth was unrelated despite an exact title match. The separate Purili Images request for Mount Fuji at 21:27 UTC returned HTTP 200 with an empty image list. Neither source entered the production pool.

Startpagina returned five web results for 北京大学 in 4.22 seconds at 20:40 UTC. Three used opaque Google redirect links. [Fork PR 44](https://github.com/williamxhero/searxng-ex/pull/44) retained two direct links in offline replay. Nine search suggestions were counted separately. The receipt reflects the original adapter and no second request was made.

Findborg returned HTTP 403 for 北京大学 at 20:34 UTC. Testing stopped after one request. The status alone does not establish why the service refused access.

Reloado returned HTTP 200 for 北京大学 at 20:18 UTC. The XPath parser raised `Empty url resultset` before it could return a result count. The supplement classifies this as a parsing failure. [Fork PR 43](https://github.com/williamxhero/searxng-ex/pull/43) reproduced the exception with an unlinked card and fixed that case offline. The original response body was not retained. Live recovery remains unverified.

Each engine's `failure_reasons` and `suspension_reasons` count failures and suspensions separately. A connection failure alone cannot distinguish DNS, TLS and network problems.

The original web and image files had SHA-256 digests `d8c94d55b06c4e2f8d3e95491a691cd63cad23f6b534919a6878c083ed073df7` and `7c7828efa2482d0f005579473641041f4b85407a1a7fe85813b2a81814198b1c`, respectively. Both were reformatted for review. Production ledger observations are separate and may cover names missing here.
