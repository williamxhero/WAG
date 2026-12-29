# Tencent SearchPro response schema comparison — 2026-12-29

This review compares the retained sanitized q026 observation with Tencent's public generated SDK model at pinned commit [`f74b6cd4eb3a53ada277919722be8928ffd3142d`](https://github.com/TencentCloud/tencentcloud-sdk-go/blob/f74b6cd4eb3a53ada277919722be8928ffd3142d/tencentcloud/wsa/v20250508/models.go). No Tencent request was made for this review.

The SDK's `SearchProResponseParams` contains `Query`, `Pages`, `Version`, `Msg`, and `RequestId`. It types `Pages` as a slice of JSON strings with `omitempty`. Its comments describe `Version` as `general/flagship` and say a service-generated `RequestId` is present when the request reaches the service.

The retained live diagnostic reported only response keys `RequestId`, `Query`, and `Version`. This is consistent with a response that reached the service and omitted the result field. It does not reveal the field values, any result content, or why `Pages` was absent.

The SDK declaration alone does not specify whether omitted `Pages` means an empty result or an invalid response. It also does not explain a successful empty-result shape. Keep the failed row and do not retry. Do not change the classification or attribute a cause to credentials, account tier, query scope, Tencent service behavior, or SDK drift until an owner or provider-supported interpretation resolves that ambiguity.

The pinned source hash and machine-readable comparison are in [`spec138-tencent-searchpro-response-review-20261229.json`](spec138-tencent-searchpro-response-review-20261229.json).
