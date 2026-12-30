# Tencent SearchPro scope comparison

SearchPro returned ten web results for `OpenAI` on December 30. Adding
`Site=mp.weixin.qq.com` reproduced the missing `Pages` response. Use an
unrestricted request for an explicit general Tencent search. Keep the site
filter and exact URL host check for WeChat intent. Automatic routing still
calls Tencent only for WeChat intent.

## What the comparison establishes

The [two observations](spec138-tencent-scope-20261230.json) used the same
account, query, endpoint and shared budget 14 seconds apart. Both returned
HTTP 200, version `lite`, a matching query echo and no error or message.
The first returned ten parseable pages, none on the WeChat host. The second
omitted the array before local filtering. This reproduces the
[earlier scoped failures](spec138-tencent-searchpro-response-review-20261229.md).
General access worked during the test. The response gives no account quota
balance or explanation for the missing scoped pages. Keep this case as
`invalid_response` and do not cache it as an empty success.

## Test boundary

The operator approved two requests. A temporary checkout on the target
host used Node 22.23.2 and the deployed dependencies. Only the first arm
changed the adapter's fixed site to null. The second used the original
router. These observations precede the routing fix. No production settings
changed. The shared monthly reservation moved from 46 to 52 cents.
No response content, credentials or request identifiers were retained.
