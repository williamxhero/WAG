import assert from 'node:assert/strict';
import test from 'node:test';
import { evaluateCase, searchQualityChecks } from './eval-case.mjs';
import { evaluateGates, summarizeCases } from './eval-core.mjs';

test('zero-result diagnostics explain a failed quality check without passing it or reflecting arbitrary text', () => {
  const checks = (reason, results = []) => searchQualityChecks({ results, zero_result_reason: reason }, 'example.org')[0];
  assert.deepEqual(checks('confirmed_empty'), { name: 'has-results', passed: false, zero_result_reason: 'confirmed_empty' });
  assert.deepEqual(checks('private backend text'), { name: 'has-results', passed: false });
  assert.deepEqual(checks('confirmed_empty', [{}]), { name: 'has-results', passed: true });
});

test('search quality uses DNS labels and validates source and UTC retrieval evidence', () => {
  const at = '2026-12-05T10:00:00Z';
  const row = (url, host, retrieved = at, origin = 'gateway.clock') => ({
    url, source: { url, host }, retrieved_at: retrieved,
    temporal_evidence: [{ kind: 'retrieved_at', value: retrieved, source: origin }],
  });
  const checks = (item, expected = 'publisher.test') => Object.fromEntries(searchQualityChecks({
    results: [item],
  }, expected).map(check => [check.name, check.passed]));
  assert.deepEqual(checks(row('https://www.publisher.test/news', 'www.publisher.test'), 'Publisher.Test.'), {
    'has-results': true, 'expected-domain': true, 'search-provenance': true,
  });
  assert.equal(checks(row('https://新闻.example/news', 'xn--efvy26d.example'), '新闻.example')['expected-domain'], true);
  assert.equal(checks(row('https://another.test/coverage/publisher.test', 'another.test'))['expected-domain'], false);
  assert.equal(checks(row('https://unrelated-publisher.test/news', 'unrelated-publisher.test'))['expected-domain'], false);
  assert.equal(checks(row('https://publisher.test/news', 'publisher.test'), 'publisher.test/news')['expected-domain'], false);
  assert.equal(checks(row('https://publisher.test/news', 'another.test'))['search-provenance'], false);
  assert.equal(checks(row('https://publisher.test/news', 'publisher.test', '2026-02-30T10:00:00Z'))['search-provenance'], false);
  assert.equal(checks(row('https://publisher.test/news', 'publisher.test', at, 'http.header.date'))['search-provenance'], false);
});

test('typed search refusal never retries even with a transient status or message', async () => {
  for (const thrown of [false, true]) {
    let attempts = 0;
    const payload = { error: { kind: 'outbound_protection_refused', message: 'temporarily unavailable 503' },
      blocked_reason: 'clock_error', retryable: false, http_status: 503 };
    const result = await evaluateCase({ retry: true, retryQuality: true, run: async () => {
      attempts++;
      if (thrown) throw Object.assign(new Error('503'), { payload });
      return { payload };
    } });
    assert.equal(attempts, 1);
    assert.equal(result.status, 'failed');
    assert.equal(result.error.kind, 'outbound_protection_refused');
    assert.equal(result.error.retryable, false);
  }
});

test('degraded and partial search markers each suppress quality retries independently', async () => {
  for (const marker of [{ degraded: true }, { outbound_protection: { status: 'partial' } }]) {
    let calls = 0;
    const result = await evaluateCase({ tool: 'web_search', retry: true, retryQuality: true,
      run: async () => { calls++; return { payload: { ...marker, results: [{ title: 'result' }] } }; },
      quality: () => ({ passed: true, checks: [] }),
    });
    assert.equal(calls, 1);
    assert.equal(result.degraded, true);
    assert.equal(result.status, 'failed');
  }
});

test('partial search runs the original quality assertions once and cannot pass supply', async () => {
  let calls = 0;
  let checks = 0;
  const result = await evaluateCase({ retry: true, retryQuality: true,
    run: async () => {
      calls++;
      return { payload: { results: [{ title: 'real result' }], degraded: true,
        outbound_protection: { status: 'partial', retryable: false } } };
    },
    quality: payload => {
      checks++;
      return { passed: payload.results.length === 1, checks: [{ name: 'has-results', passed: true }] };
    },
  });
  assert.equal(result.status, 'failed');
  assert.equal(result.degraded, true);
  assert.equal(calls, 1);
  assert.equal(checks, 1);
  assert.deepEqual(result.quality.checks.map(check => check.name), ['has-results', 'protected-supply-complete']);
});

test('security negatives require the precise reason or HTTP rejection on both error paths', async () => {
  for (const thrown of [false, true]) {
    for (const reason of ['non_public_address', 'unsupported_port']) {
      const record = await evaluateCase({
        id: 'private', expectation: 'expected_security',
        expected_outcome: { kinds: ['ssrf_blocked'], blocked_reason: 'non_public_address' },
        run: async () => {
          if (thrown) throw Object.assign(new Error('blocked'), { kind: 'ssrf_blocked', blockedReason: reason });
          return { payload: { error: { kind: 'ssrf_blocked' }, blocked_reason: reason } };
        },
      });
      assert.equal(record.status, reason === 'non_public_address' ? 'passed' : 'failed');
      assert.equal(record.quality.passed, reason === 'non_public_address');
    }
    const auth = await evaluateCase({
      id: 'auth', expectation: 'expected_security', expected_outcome: { http_status: 401 },
      run: async () => {
        if (thrown) throw Object.assign(new Error('unauthorized'), { httpStatus: 401 });
        return { payload: { status: 401 } };
      },
    });
    assert.equal(auth.status, 'passed');
    for (const status of [200, 403, 500]) {
      const wrongStatus = await evaluateCase({
        expectation: 'expected_security', expected_outcome: { http_status: 401 },
        run: async () => {
          if (thrown) throw Object.assign(new Error('wrong rejection'), { httpStatus: status });
          return { payload: { status } };
        },
      });
      assert.equal(wrongStatus.status, 'failed');
      assert.equal(wrongStatus.quality.passed, false);
    }
  }
});

test('timeout proof rejects success, unrelated errors, and undeclared negatives', async () => {
  for (const payload of [{ ok: true }, { value: { json: true } }, { error: { kind: 'unsupported_content_type' } }, { error: { kind: 'egress_connect' } }, { error: { kind: 'not_a_timeout' } }]) {
    const record = await evaluateCase({ ...timeoutCase, run: async () => ({ payload }) });
    assert.equal(record.status, 'failed');
    assert.equal(record.quality.passed, false);
  }
  for (const kind of ['unsupported_content_type', 'egress_connect', 'dependency_timeout']) {
    const record = await evaluateCase({ ...timeoutCase, run: async () => { throw Object.assign(new Error('timeout words do not prove a deadline'), { kind }); } });
    assert.equal(record.status, 'failed');
  }
  const undeclared = await evaluateCase({ expectation: 'expected_timeout', run: async () => ({ payload: { error: { kind: 'timeout' } } }) });
  assert.equal(undeclared.status, 'failed');
});

test('a wrapped typed deadline remains visible on both error paths', async () => {
  for (const thrown of [false, true]) {
    const cause = Object.assign(new Error('origin deadline'), { kind: 'upstream_timeout' });
    const wrapper = Object.assign(new Error('read failed', { cause }), { kind: 'request' });
    const record = await evaluateCase({ ...timeoutCase, run: async () => {
      if (thrown) throw wrapper;
      return { payload: { error: wrapper } };
    } });
    assert.equal(record.status, 'passed');
    assert.equal(record.error.kind, 'upstream_timeout');
    assert.equal(record.error.message, 'read failed');
  }
});

test('availability retries retain attempt evidence and expected negatives never retry into success', async () => {
  let attempts = 0;
  const recovered = await evaluateCase({ id: 'retry', dimension: 'connectivity', retry: true, run: async () => {
    if (++attempts === 1) throw new Error('read ECONNRESET');
    return { payload: { ok: true }, total_ms: 12, first_valid_result_ms: 10, metrics: { bytes: 4 } };
  } });
  assert.equal(recovered.status, 'passed');
  assert.equal(recovered.attempts, 2);
  assert.equal(recovered.degraded, true);
  assert.equal(recovered.first_error, 'read ECONNRESET');
  assert.equal(recovered.first_valid_result_ms, 10);
  assert.deepEqual(recovered.metrics, { bytes: 4 });
  attempts = 0;
  const negative = await evaluateCase({ ...timeoutCase, retry: true, retryQuality: true, run: async () => {
    attempts++;
    throw Object.assign(new Error('read ECONNRESET'), { kind: 'upstream_network' });
  } });
  assert.equal(negative.status, 'failed');
  assert.equal(negative.attempts, 1);
  assert.equal(attempts, 1);
});

test('availability quality retries and persistent deadline failures preserve existing conventions', async () => {
  let attempts = 0;
  const quality = await evaluateCase({ retry: true, retryQuality: true,
    run: async () => ({ payload: { ok: ++attempts > 1 } }),
    quality: payload => ({ passed: payload.ok }),
  });
  assert.equal(quality.status, 'passed');
  assert.equal(quality.attempts, 2);
  assert.equal(quality.first_error, 'transient quality assertion failed');
  const failure = await evaluateCase({ run: async () => { throw Object.assign(new Error('origin failed', { cause: { kind: 'egress_timeout' } }), { kind: 'request' }); } });
  assert.equal(failure.status, 'failed');
  assert.equal(failure.quality.passed, false);
  assert.equal(failure.error.kind, 'egress_timeout');
});

test('recovered typed deadlines remain measured once per eligible case and fail the timeout gate', async () => {
  for (const kind of ['egress_timeout', 'upstream_timeout']) {
    for (const thrown of [false, true]) {
      let attempts = 0;
      const record = await evaluateCase({ id: 'recovered', retry: true, run: async () => {
        if (++attempts < 3) {
          const error = { kind, message: 'origin timed out' };
          if (thrown) throw Object.assign(new Error(error.message), error);
          return { payload: { error } };
        }
        return { payload: { ok: true }, total_ms: 10 };
      } });
      assert.equal(record.status, 'passed');
      assert.equal(record.attempts, 3);
      assert.equal(record.first_error, 'origin timed out');
      const negative = await evaluateCase({ ...timeoutCase, run: async () => ({ payload: { error: { kind } } }) });
      const summary = summarizeCases([record, negative]);
      assert.equal(summary.passed_cases, 2);
      assert.equal(summary.timeout_eligible_cases, 1);
      assert.equal(summary.timeout_cases, 1, 'repeated attempts count the affected case once');
      assert.equal(summary.timeout_rate_pct, 100);
      const gates = evaluateGates([record, negative], { suite: 'smoke', thresholds: { timeout_rate_pct: 2 } });
      assert.equal(gates.status, 'failed');
      assert.deepEqual(gates.failing_gates, ['timeout_rate_pct']);
      assert.deepEqual(record.attempt_outcomes.map(item => item.error?.kind ?? null), [kind, kind, null]);
    }
  }
});

const timeoutCase = {
  id: 'controlled-timeout', name: 'Controlled read deadline', tool: 'web_read',
  expectation: 'expected_timeout',
  expected_outcome: { kinds: ['timeout', 'upstream_timeout', 'egress_timeout'] },
};

test('a declared deadline succeeds on returned and thrown typed errors', async () => {
  for (const kind of ['timeout', 'upstream_timeout', 'egress_timeout']) {
    for (const thrown of [false, true]) {
      const record = await evaluateCase({ ...timeoutCase, run: async () => {
        if (thrown) throw Object.assign(new Error('deadline reached'), { kind });
        return { payload: { error: { kind, message: 'deadline reached' } }, total_ms: 20 };
      } });
      assert.equal(record.status, 'passed');
      assert.equal(record.quality.passed, true);
      assert.equal(record.error.kind, kind);
      assert.equal(record.attempts, 1);
    }
  }
});
