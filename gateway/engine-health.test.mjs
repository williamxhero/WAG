import assert from 'node:assert/strict';
import test from 'node:test';
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import {
  applyEnginePool,
  classifyFailureReason,
  createEngineHealth,
  describeEnginePools,
  startupPoolLog,
  enginePoolConfig,
  failureClasses,
  parseEngineList,
  supportsTimeRange,
  validateStrictPool,
  DEFAULT_ENGINE_COOLDOWN_MS,
  DEFAULT_ENGINE_STATE_TTL_MS,
} from './engine-health.mjs';

test('startup routing applies durable exclusions to defaults and named sources without promoting extras', t => {
  const dir = mkdtempSync(join(tmpdir(), 'wag-routing-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const config = enginePoolConfig({ WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_EXCLUSION_DIR: dir,
    WAG_SEARCH_ENGINE_POOL_GENERAL: 's1search', WAG_SEARCH_EXPLICIT_GENERAL: 'grokipedia',
    WAG_SEARCH_ENGINE_POOL_IMAGES: 'naver images,iconify,uxwing', WAG_SEARCH_DEFAULT_IMAGES: 'naver images,iconify' });
  for (const name of ['naver images', 's1search', 'uxwing']) {
    writeFileSync(join(dir, encodeURIComponent(name) + '.disabled'), 'timeout\n');
  }
  const log = startupPoolLog(config);
  const report = log.startup_routing;
  assert.deepEqual(log.default_images, ['iconify']);
  assert.deepEqual(log.default_general, []);
  assert.deepEqual(log.pools.images.engines, ['naver images', 'iconify', 'uxwing']);
  assert.deepEqual(report.images, { configured: ['naver images', 'iconify', 'uxwing'], defaults: ['iconify'],
    explicit_only: [], excluded: ['naver images', 'uxwing'], rejected: [] });
  assert.deepEqual(report.general.defaults, []);
  assert.deepEqual(report.general.explicit_only, ['grokipedia']);
  assert.deepEqual(report.strict.defaults, ['chinaso news']);
});

test('startup routing keeps strict rejections separate and handles unconfigured layers', () => {
  const report = describeEnginePools(enginePoolConfig({ WAG_SEARCH_ENGINE_POOL_STRICT: 'yandex,chinaso news' }));
  assert.deepEqual(report.strict.rejected, ['yandex']);
  assert.deepEqual(report.strict.defaults, ['chinaso news']);
  assert.deepEqual(report.images.defaults, []);
});

// Every raw form the SPEC #74 sampling matrix observed must map to a stable class — no dependence on
// Chinese prose downstream. The table is the acceptance list, not a sample.
const REASON_TABLE = [
  ['暂停服务: 验证码', 'captcha'],
  ['验证码', 'captcha'],
  ['暂停服务: 超时', 'timeout'],
  ['超时', 'timeout'],
  ['请求过于频繁', 'rate_limited'],
  ['服务器 API 错误', 'upstream_error'],
  ['意外崩溃', 'crash'],
  ['拒绝访问', 'forbidden'],
];

test('classifyFailureReason covers every observed raw reason', () => {
  for (const [raw, expected] of REASON_TABLE) assert.equal(classifyFailureReason(raw), expected, raw);
});

test('classifyFailureReason is stable for empty, unknown and English fixture reasons', () => {
  assert.equal(classifyFailureReason(''), 'unknown');
  assert.equal(classifyFailureReason(undefined), 'unknown');
  assert.equal(classifyFailureReason('some brand new failure'), 'unknown');
  assert.equal(classifyFailureReason('timeout'), 'timeout');
  assert.equal(classifyFailureReason('timeout after 429 ms'), 'timeout');
  for (const reason of ['429', 'HTTP/1.1 429', 'status code: 429', '请求限流']) {
    assert.equal(classifyFailureReason(reason), 'rate_limited');
  }
  assert.equal(classifyFailureReason('captcha'), 'captcha');
  assert.equal(classifyFailureReason('blocked'), 'forbidden');
});

test('failureClasses counts one response\u2019s unresponsive engines by class', () => {
  assert.deepEqual(failureClasses([['quark', '暂停服务: 验证码'], ['quark', '暂停服务: 验证码'], ['bing', '暂停服务: 超时'], ['chinaso news', '服务器 API 错误']]), {
    captcha: 2, timeout: 1, upstream_error: 1,
  });
  assert.deepEqual(failureClasses([]), {});
  assert.deepEqual(failureClasses(undefined), {});
  // A malformed entry is ignored, never crash the search.
  assert.deepEqual(failureClasses([['ok'], 'nonsense', ['x', '意外崩溃']]), { crash: 1 });
});

test('reviewed legacy failures exclude the affected source after the local cooldown', () => {
  for (const [reason, expected] of [
    ['HTTP/2 403', 'forbidden'], ['status code: 403', 'forbidden'], ['403', 'forbidden'],
    ['parsing error', 'upstream_error'], ['HTTP error', 'upstream_error'],
    ['解析错误', 'upstream_error'], ['HTTP 错误', 'upstream_error'],
  ]) {
    const health = createEngineHealth(enginePoolConfig({ WAG_SEARCH_REVIEWED_ONLY: '1' }));
    assert.equal(classifyFailureReason(reason), expected);
    health.beginAttempt(['yandex']).observe({ unresponsive_engines: [['yandex', reason]] }, 1);
    assert.equal(health.shouldSkip('yandex', 1e12), true);
    assert.equal(health.shouldSkip('chinaso news'), false);
  }
  assert.equal(classifyFailureReason('timeout after 403 ms'), 'timeout');
});

test('parseEngineList trims, drops empties, collapses duplicates and keeps order', () => {
  assert.deepEqual(parseEngineList(' yandex, quark ,,yandex, naver '), ['yandex', 'quark', 'naver']);
  assert.deepEqual(parseEngineList(''), []);
  assert.deepEqual(parseEngineList(undefined), []);
});

test('reviewed pools retain source failures but do not quarantine shared admission refusals or empty results', () => {
  const config = enginePoolConfig({ WAG_SEARCH_REVIEWED_ONLY: '1' });
  for (const [status, reason, outcome, skip] of [
    ['refused', 'cooldown', null, true], ['refused', 'lock_busy', null, false],
    ['refused', 'domestic_rate', null, false], ['admitted', null, 'empty', false],
    ['admitted', null, 'captcha', true], ['admitted', null, 'rate_limited', true],
    ['admitted', null, 'redirect_refused', true], ['admitted', null, 'response_limit', true],
    ['admitted', null, 'protocol_retry_refused', true], ['admitted', null, 'cancelled', false],
    ['admitted', null, 'not_sent', false],
  ]) {
    const health = createEngineHealth(config);
    health.beginAttempt(['yandex']).observe(null, 1, { engines: [{ engine: 'yandex', status, reason, outcome }] });
    assert.equal(health.shouldSkip('yandex', 1e12), skip);
    assert.equal(health.shouldSkip('chinaso news'), false);
  }
});

test('reviewed candidates require explicit selection in their own layer', () => {
  const env = { WAG_SEARCH_REVIEWED_ONLY: '1' };
  assert.deepEqual(enginePoolConfig(env).pools.general, ['yandex']);
  assert.deepEqual(enginePoolConfig({ ...env, WAG_SEARCH_EXPLICIT_GENERAL: 'yacy' }).pools.general,
    ['yandex', 'yacy']);
  assert.deepEqual(enginePoolConfig({ ...env, WAG_SEARCH_ENGINE_POOL_GENERAL: '360search,s1search' }).pools.general,
    ['360search', 's1search']);
  assert.deepEqual(enginePoolConfig({ ...env, WAG_SEARCH_ENGINE_POOL_GENERAL: 'Yahoo,Fynd,grokipedia,yahoo news' }).pools.general,
    ['yahoo', 'fynd', 'grokipedia']);
  const pools = enginePoolConfig({ ...env, WAG_SEARCH_ENGINE_POOL_GENERAL: 'MWMBL,mwmbl,google news,bing',
    WAG_SEARCH_ENGINE_POOL_NEWS: 'naver news,yahoo news,seznam',
    WAG_SEARCH_ENGINE_POOL_STRICT: 'chinaso news,naver news,yahoo news' }).pools;
  assert.deepEqual(pools, { general: ['mwmbl'], news: ['naver news', 'yahoo news'], strict: ['naver news'], images: [] });
  assert.deepEqual(enginePoolConfig({ ...env, WAG_SEARCH_ENGINE_POOL_GENERAL: '', WAG_SEARCH_ENGINE_POOL_NEWS: '' }).pools,
    { general: [], news: [], strict: [], images: [] });
});

test('enginePoolConfig defaults every pool to empty with bounded cooldown defaults', () => {
  const config = enginePoolConfig({});
  assert.deepEqual(config.pools, { general: [], news: [], images: [], strict: [] });
  assert.equal(config.cooldownMs, DEFAULT_ENGINE_COOLDOWN_MS);
  assert.equal(config.stateTtlMs, DEFAULT_ENGINE_STATE_TTL_MS);
});

test('fractional and unsafe durations cannot disable cooldown or retain stale state', () => {
  for (const value of ['0.5', '1.1', '9007199254740992']) {
    const config = enginePoolConfig({ WAG_SEARCH_ENGINE_COOLDOWN_MS: value, WAG_SEARCH_ENGINE_STATE_TTL_MS: value });
    assert.equal(config.cooldownMs, DEFAULT_ENGINE_COOLDOWN_MS);
    assert.equal(config.stateTtlMs, DEFAULT_ENGINE_STATE_TTL_MS);
  }
  const health = createEngineHealth({ cooldownMs: 10, stateTtlMs: 100 });
  health.recordFailure('naver', 'timeout', 0);
  // Direct engine selections can record failures without calling shouldSkip.
  const next = health.recordFailure('naver', 'timeout', 100);
  assert.equal(next.failures, 1);
  assert.equal(next.until_ms, 110);
});

test('enginePoolConfig reads and clamps the opt-in pools', () => {
  const config = enginePoolConfig({
    WAG_SEARCH_ENGINE_POOL_GENERAL: 'yandex,quark,naver',
    WAG_SEARCH_ENGINE_POOL_IMAGES: 'artic,naver images',
    WAG_SEARCH_ENGINE_POOL_STRICT: 'quark,naver',
    WAG_SEARCH_ENGINE_COOLDOWN_MS: '45000',
    WAG_SEARCH_ENGINE_STATE_TTL_MS: '-5',
  });
  assert.deepEqual(config.pools.general, ['yandex', 'quark', 'naver']);
  assert.deepEqual(config.pools.images, ['artic', 'naver images']);
  assert.deepEqual(config.pools.strict, ['quark', 'naver']);
  assert.equal(config.cooldownMs, 45000);
  assert.equal(config.stateTtlMs, DEFAULT_ENGINE_STATE_TTL_MS, 'a non-positive TTL falls back to the bounded default');
});

test('the strict layer rejects engines that cannot honour a time window', () => {
  assert.equal(supportsTimeRange('quark'), true);
  assert.equal(supportsTimeRange('naver'), true);
  assert.equal(supportsTimeRange('chinaso news'), true);
  assert.equal(supportsTimeRange('yandex'), false);
  assert.equal(supportsTimeRange('bing'), false);
  assert.equal(supportsTimeRange('baidu images'), false);
  assert.equal(supportsTimeRange('quark images'), false);
  assert.equal(supportsTimeRange('mystery engine'), false, 'unknown engines are treated as unsupported');

  assert.deepEqual(validateStrictPool(['yandex', 'quark', 'bing', 'naver']), { engines: ['quark', 'naver'], rejected: ['yandex', 'bing'] });
});

test('applyEnginePool is a no-op for an unconfigured layer', () => {
  assert.equal(applyEnginePool({ layer: 'general', pools: { general: [] }, health: createEngineHealth() }), null);
  assert.equal(applyEnginePool({ layer: 'strict', pools: {}, health: createEngineHealth() }), null);
});

test('applyEnginePool selects, validates and reports the layer', () => {
  const general = applyEnginePool({ layer: 'general', pools: { general: ['yandex', 'quark'] }, health: createEngineHealth() });
  assert.deepEqual(general.engines, ['yandex', 'quark']);
  assert.equal(general.source, 'config');
  assert.deepEqual(general.rejected, []);

  const strict = applyEnginePool({ layer: 'strict', pools: { strict: ['yandex', 'quark', 'naver'] }, health: createEngineHealth() });
  assert.deepEqual(strict.engines, ['quark', 'naver'], 'yandex is dropped from the strict layer');
  assert.deepEqual(strict.rejected, ['yandex']);
});

test('applyEnginePool never asks an engine inside its cooldown', () => {
  const clock = { t: 1000 };
  const health = createEngineHealth({ cooldownMs: 30000, stateTtlMs: 90000, now: () => clock.t });
  health.recordFailure('quark', '超时', clock.t);

  const pool = applyEnginePool({ layer: 'general', pools: { general: ['quark', 'yandex'] }, health, now: () => clock.t });
  assert.deepEqual(pool.engines, ['yandex']);
  assert.deepEqual(pool.cooling, ['quark']);
});

test('a locally-cooled engine is skipped until its cooldown expires, then allowed half-open', () => {
  const clock = { t: 0 };
  const health = createEngineHealth({ cooldownMs: 30000, stateTtlMs: 90000, now: () => clock.t });

  health.recordFailure('quark', '超时', clock.t);
  assert.equal(health.shouldSkip('quark', clock.t), true);
  assert.equal(health.shouldSkip('quark', clock.t + 29999), true);
  assert.equal(health.shouldSkip('quark', clock.t + 30000), false, 'half-open once the cooldown expires');

  // A repeated failure before recovery extends the cooldown (bounded), instead of a flat retry.
  health.recordFailure('quark', '超时', 1000);
  assert.equal(health.shouldSkip('quark', 1000 + 59999), true, 'second failure doubles the cooldown');
  assert.equal(health.shouldSkip('quark', 1000 + 60000), false);
  health.recordFailure('quark', '超时', 1000 + 60000);
  assert.equal(health.shouldSkip('quark', 1000 + 60000 + 89999), true, 'third failure doubles the interval up to the TTL cap');
  assert.equal(health.shouldSkip('quark', 1000 + 60000 + 90000), false, 'cooldown stays bounded by state TTL');

  // A success on the half-open attempt clears the state entirely.
  health.recordSuccess('quark');
  assert.equal(health.shouldSkip('quark', 1000), false);
});

test('native half-open recovery needs an unambiguous success and cannot clear newer failures', () => {
  const ok = { engine: 'bing', status: 'admitted', outcome: 'ok' };
  for (const other of [{ ...ok, outcome: 'captcha' }, { ...ok, outcome: 'runtime_error' },
    { ...ok, outcome: 'rate_limited' }, { engine: 'bing', status: 'refused', reason: 'cooldown' }]) {
    const health = createEngineHealth({ cooldownMs: 10, stateTtlMs: 100 });
    health.recordFailure('bing', 'timeout', 0);
    const probe = health.beginAttempt(['bing']);
    probe.observe({ results: [{ engine: 'bing' }] }, 10, { engines: [ok, other] });
    probe.release();
    assert.equal(health.shouldSkip('bing', 11), false);
    assert.equal(health.recordFailure('bing', 'timeout', 11).failures, 2);
    const late = health.beginAttempt(['bing']);
    health.recordFailure('bing', 'timeout', 32);
    late.observe({}, 33, { engines: [ok] });
    late.release();
    assert.equal(health.shouldSkip('bing', 33), true);
  }
});

test('the local cooldown is capped and only applies to classes without a SearXNG suspension', () => {
  const clock = { t: 0 };
  const health = createEngineHealth({ cooldownMs: 30000, stateTtlMs: 90000, now: () => clock.t });

  // captcha / rate_limited / forbidden carry their own `suspended_time`; WAG must not double up.
  for (const raw of ['暂停服务: 验证码', '请求过于频繁', '拒绝访问']) health.recordFailure('quark', raw, clock.t);
  assert.equal(health.shouldSkip('quark', clock.t), false, 'not locally cooled');

  // SearXNG also reports suspended timeouts. They must use the native suspension only.
  assert.equal(health.recordFailure('bing', '暂停服务: 超时', clock.t).cooled, false);
  assert.equal(health.shouldSkip('bing', clock.t), false, 'native suspension is not duplicated locally');

  // timeout / upstream_error / crash are the ones that need the local cooldown, capped at the TTL.
  for (let i = 0; i < 5; i++) health.recordFailure('bing', '超时', clock.t);
  assert.deepEqual(health.snapshot(clock.t).cooldown_engines.map(item => item.engine), ['bing']);
  assert.equal(health.shouldSkip('bing', clock.t + 90000 - 1), true);
  assert.equal(health.shouldSkip('bing', clock.t + 90000), false, 'cooldown never exceeds the state TTL');
});

test('snapshot reports only currently-cooling engines', () => {
  const clock = { t: 0 };
  const health = createEngineHealth({ cooldownMs: 30000, stateTtlMs: 90000, now: () => clock.t });
  health.recordFailure('quark', '超时', clock.t);
  health.recordFailure('bing', '服务器 API 错误', clock.t);
  assert.deepEqual(
    health.snapshot(clock.t).cooldown_engines.map(item => [item.engine, item.failure_class]).sort(),
    [['bing', 'upstream_error'], ['quark', 'timeout']],
  );
  assert.deepEqual(health.snapshot(clock.t + 90000).cooldown_engines, []);
});

test('Sina requires configured news membership for both news and strict selection', () => {
  const env = { WAG_SEARCH_REVIEWED_ONLY: '1', WAG_SEARCH_ENGINE_POOL_STRICT: 'sina' };
  assert.deepEqual(enginePoolConfig(env).pools.strict, []);
  const { pools } = enginePoolConfig({ ...env, WAG_SEARCH_ENGINE_POOL_NEWS: 'chinaso news,sina' });
  assert.deepEqual(pools.news, ['chinaso news', 'sina']);
  assert.deepEqual(pools.strict, ['sina']);
  assert.equal(pools.general.includes('sina'), false);
});
