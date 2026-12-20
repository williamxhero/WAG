import { readFileSync } from 'node:fs';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { searchQualityChecks } from './eval-case.mjs';
import { isReleaseId, parseSearchProtection } from './outbound-protection.mjs';

const MAX_RESPONSE = 2 * 1024 * 1024;
const MAX_OUTPUT = 1024 * 1024;

async function run({ endpoint, releaseId, expected, budgetMs, search }) {
  const url = new URL(endpoint);
  const token = process.env.GATEWAY_TOKEN;
  if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password
      || url.pathname !== '/mcp' || url.search || url.hash || typeof token !== 'string' || token.length < 32
      || !isReleaseId(releaseId) || !Number.isInteger(budgetMs) || budgetMs < 1 || budgetMs > 10000
      || typeof search?.query !== 'string' || !search.query.trim() || search.query.length > 500
      || typeof search.expected_domain !== 'string' || !search.expected_domain.trim()) throw new Error();
  const started = performance.now();
  const signal = AbortSignal.timeout(budgetMs);
  const transport = new StreamableHTTPClientTransport(url, {
    requestInit: { headers: { authorization: `Bearer ${token}`, 'X-WAG-Release-Attempt': releaseId } },
    fetch: async (input, options = {}) => {
      if (new URL(input).href !== url.href) throw new Error();
      const response = await fetch(input, { ...options, redirect: 'error',
        signal: AbortSignal.any([signal, options.signal].filter(Boolean)) });
      if (!response.body) return response;
      let bytes = 0;
      const bounded = response.body.pipeThrough(new TransformStream({
        transform(chunk, controller) {
          bytes += chunk.byteLength;
          if (bytes > MAX_RESPONSE) throw new Error();
          controller.enqueue(chunk);
        },
      }));
      return new Response(bounded, { status: response.status, statusText: response.statusText, headers: response.headers });
    },
  });
  const client = new Client({ name: 'wag-release-search-check', version: '1.0.0' });
  try {
    await client.connect(transport, { signal, timeout: budgetMs });
    signal.throwIfAborted();
    const result = await client.callTool({ name: 'web_search', arguments: { query: search.query } },
      undefined, { signal, timeout: Math.max(1, budgetMs - Math.ceil(performance.now() - started)) });
    signal.throwIfAborted();
    const payload = result.structuredContent;
    const summary = parseSearchProtection(payload, expected);
    if (!summary) throw new Error();
    const status = summary.status;
    const responsive = new Set(summary.engines.filter(entry => entry.status === 'admitted'
      && ['ok', 'empty'].includes(entry.outcome)).map(entry => entry.engine)).size;
    if (result.isError) {
      if (payload.error?.kind !== 'outbound_protection_refused' || payload.retryable !== false || status === 'complete') {
        throw new Error();
      }
      return { search: { status: 'refused', result_count: null, responsive_engine_count: responsive,
        protection_status: status, reason: 'operation_failed' } };
    }
    if (payload.release_id !== releaseId || payload.backend_transactions !== 1 || payload.query !== search.query
        || !Array.isArray(payload.results) || payload.results.length > 20) throw new Error();
    const checks = searchQualityChecks(payload, search.expected_domain);
    const count = payload.results.length;
    const passed = status === 'complete' && responsive >= 2 && checks.every(check => check.passed);
    return { payload, total_ms: Math.round(performance.now() - started),
      search: { status: passed ? 'passed' : 'degraded', result_count: count, responsive_engine_count: responsive,
        protection_status: status, reason: passed ? null : count === 0 ? 'empty' : 'quality_failed' } };
  } finally {
    await client.close();
  }
}

try {
  const request = JSON.parse(readFileSync(0, 'utf8'));
  const result = await run(request);
  const output = JSON.stringify(result);
  if (Buffer.byteLength(output) > MAX_OUTPUT) throw new Error();
  process.stdout.write(output);
} catch {
  process.exitCode = 1;
}
