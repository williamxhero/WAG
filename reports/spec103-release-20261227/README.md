# SPEC103 production release check, 2026-12-27

At 11:05:30 UTC the native ledger recorded a degraded search for release
`a601825b45fb4f8c8d8de6fef21cb984`. The single authorized invocation included
`--check-egress` and took 4,064 ms. It dispatched one backend search transaction.
The search gate failed, so the conditional HTTPS HEAD was never sent.

## Deployment

- WAG `ccaac4e2d10aa5616b1be776cc703802337b128d` passed [reliability](https://github.com/williamxhero/WAG/actions/runs/52089945231) and [offline](https://github.com/williamxhero/WAG/actions/runs/52089945284) checks. The deployed inventory matched all 125 reviewed entries.
- SearXNG fork `2cb32065262d6dbbe32ac93ef7195842abcc8bb5`, artifact `34d3d6397b030ce722ed4712f36a260f14ff696213d4ccebfd97b8a30e40dedd`, manifest SHA-256 `a51dcea41dfa78eb234601d0a4f54c1dbd213bd05b95a321acd0ac670cca0a79`.
- Both manifests passed admission with matching configuration and registry digests before rotation. The activated runtime passed core readiness. All five services and both timers were active after the check.
- The coordinator retained `runtime-vgebr66o` as activated and pending. The committed pointer remained `runtime-uy8w6ndi`. No commit, restore, recovery or retry followed the failed gate.

## Observed supply and protection

Yandex returned six results from docs.searxng.org with one connection attempt,
two HTTP attempts and two reservations. Bing refused before reservation with
`cooldown`. The protection summary was partial with one responsive engine.
The release requires complete protection and at least two responsive engines.
The immediate readiness response was HTTP 503 with healthy core, search
`degraded / quality_failed` and egress `not_checked`.

The ledger showed a completed claim with ingress used and zero unfinished
attempts. Read-only inspection linked Bing's sixth strike to recovery 8.
At inspection the monotonic deadline corresponded to approximately
2026-12-28 00:41:55 UTC. Recheck actual protection state before any later
authorized operation. Expiry cannot renew the consumed release claim.
The saved snapshot is historical after its 60-second lifetime.

## Retained evidence

The search payload digest matched the snapshot and the release ID matched
the payload, snapshot and invocation receipt. Original files remain on the
target under the transaction and the private staging directory
`/data/wag-review-ccaac4e2d.aq75UMuK`.

| File | SHA-256 |
| --- | --- |
| provenance.json | 474c12c845d0ae43d336c1329669f516b10e351797030ae6045b7d55eb106fd4 |
| search-evidence.json | 4919e7faaafdf8cf3c31fb6988363fc41abbbd772fffa8c805795f7ba0685652 |
| once.json | 54ee03ef44d337cbbabb723b5c89489a02bf0b3d201e0ce538137c6e72a6b2ac |
| snapshot.json | 2c15bbc688d569307082fad1691e290db01047e592c7b6884173d77a4e168021 |
| readiness.log | 5c7f29e098af005593bfbd0c2226c01de66d7758f936d29054ff4ebc1762962d |
