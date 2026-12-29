# Tencent SearchPro response schema comparison — 2026-12-29

The [December 28 observations](spec138-provider-live-observations-20261228.json)
and [latest q026](spec138-provider-single-call-20261229.json) show the same
failure for q008 and q026. The public API reference and SDK were checked
without another SearchPro call.

## What the observations establish

Three diagnostics reached `pages_array` with `pages_type=undefined`,
`auth_success=null` and `invalid_response`. In the [adapter](../gateway/provider-adapters.mjs)
this stage follows the response envelope, error and version checks.
An explicit JSON null would give a different type. The [diagnostic filter](../gateway/provider-contract.mjs)
keeps only five documented field names. It reported `RequestId`, `Query`
and `Version` in these cases. Other, undocumented keys cannot be inferred
from that projection. The latest observation also recorded a matching query
echo. The two earlier observations did not record this comparison.

## What Tencent documents

Checked at 07:52 UTC on December 29. The [SearchPro reference](https://cloud.tencent.com/document/product/1806/121811)
shows an update time of 2026-12-25 03:13:58. Section 2 allows the console
default when `VersionID` is omitted. Section 3 lists `general` and `flagship`,
types `Pages` as an array of strings and gives an example message for
`Msg`. A request ID is useful for tracing. The success example in section 4
contains a nonempty array. The page does not define how a successful
zero-result response represents `Pages`. The [type reference](https://cloud.tencent.com/document/product/1806/121819)
only describes the generic array type. Section 6 and the [common error reference](https://cloud.tencent.com/document/product/1806/121820)
describe error codes and the `Response.Error` shape. No such error code
was observed here.

The [billing reference](https://cloud.tencent.com/document/product/1806/121798)
shows an update time of 2026-12-25 14:28:01. It lists ¥4 and ¥26 per
thousand calls for general and flagship respectively, with daily charges
reported the following day. Failed calls are excluded, but the page does
not say how Tencent bills an envelope without `Pages`. Keep all three
reservations in the [December reconciliation](spec138-reservations-20261229.md)
pending settlement.

## Generated SDK

The [Go SDK model](https://github.com/TencentCloud/tencentcloud-sdk-go/blob/f74b6cd4eb3a53ada277919722be8928ffd3142d/tencentcloud/wsa/v20250508/models.go)
is pinned at `f74b6cd4eb3a53ada277919722be8928ffd3142d`.

The SDK's `SearchProResponseParams` contains `Query`, `Pages`, `Version`, `Msg`, and `RequestId`. It types `Pages` as a slice of JSON strings with `omitempty`. Its comments describe `Version` as `general/flagship` and say a service-generated `RequestId` is present when the request reaches the service.

`omitempty` controls serialization by the Go SDK. It does not define the
server's wire response. Keep the three failures and the sampling stop.
No cause can be assigned to account tier, credentials, site scope, query
content or SDK drift. A provider-supported definition of successful empty
responses is still needed before changing the classification.

The pinned source hash and machine-readable comparison are in [`spec138-tencent-searchpro-response-review-20261229.json`](spec138-tencent-searchpro-response-review-20261229.json).
