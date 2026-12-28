import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, unlinkSync, mkdirSync, lstatSync, openSync, closeSync, fsyncSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { stopsProviderBatch } from './provider-contract.mjs';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { parseSearchProtection } from './outbound-protection.mjs';
import { parseToolResult, probeFailureClasses, stopSignal } from './probe-response.mjs';

const strictPin = 'a36ea892bdb91e393204de0e23d0efe4f727c1007668096758e1581f4d3f6265';
const goldenPin = '745d0edf2659980caca68dd92a045d35574dc56cf7440c29485d3f2e1b28c9ed';
const defaultEndpoint = 'http://127.0.0.1:8930/mcp';

function captureEndpoint() {
  const raw = process.env.GATEWAY_EVAL_URL?.trim() || defaultEndpoint;
  let parsed;
  try { parsed = new URL(raw); } catch { throw new Error('invalid gateway evaluation endpoint'); }
  if (parsed.protocol !== 'http:' || parsed.username || parsed.password || parsed.search || parsed.hash
      || parsed.pathname !== '/mcp' || parsed.port && parsed.port !== '8930'
      || !['127.0.0.1', 'localhost', 'yosef-server'].includes(parsed.hostname)) {
    throw new Error('invalid gateway evaluation endpoint');
  }
  return parsed.href;
}

function isBingCooldownOnly(protection) {
  if (protection?.status !== 'partial' || protection.retryable !== false) return false;
  const failed = protection.engines.filter(entry => entry.status === 'unfinished' || entry.status === 'refused'
    || entry.status === 'admitted' && !['ok', 'empty'].includes(entry.outcome));
  return failed.length === 1 && failed[0].status === 'refused'
    && failed[0].engine.toLowerCase() === 'bing' && failed[0].reason === 'cooldown';
}

async function search(args, token, send, endpoint) {
  const deadline = AbortSignal.timeout(30000);
  let failure = 'connection';
  let started = performance.now();
  const transport = new StreamableHTTPClientTransport(new URL(endpoint), {
    requestInit: { headers: { authorization: 'Bearer ' + token } },
    reconnectionOptions: { maxRetries: 0 },
    fetch: async (url, init) => {
      if (String(url) !== endpoint) throw new Error();
      // WAG is stateless. Suppress the SDK's optional background SSE subscription.
      if (init.method === 'GET') return new Response(null, { status: 405 });
      const signal = init.method === 'DELETE' ? AbortSignal.timeout(2000) : deadline;
      const response = await send(url, { ...init, redirect: 'manual',
        signal: AbortSignal.any([signal, init.signal].filter(Boolean)) });
      if (!response.ok && init.method === 'POST') {
        failure = response.status < 500 ? 'refused' : 'upstream_error';
        await response.body?.cancel();
        throw new Error();
      }
      if (!response.body) return response;
      let size = 0;
      return new Response(response.body.pipeThrough(new TransformStream({
        transform(chunk, controller) {
          size += chunk.byteLength;
          if (size > 2 * 1024 * 1024) throw new Error();
          controller.enqueue(chunk);
        },
      })), { status: response.status, headers: response.headers });
    },
  });
  const client = new Client({ name: 'wag-spec82-capture', version: '1.0.0' });
  try {
    await client.connect(transport, { signal: deadline });
    deadline.throwIfAborted();
    started = performance.now();
    failure = 'invalid_response';
    const response = await client.callTool({ name: 'web_search', arguments: args }, undefined, { signal: deadline });
    if (JSON.stringify(response).includes(token) || !response.structuredContent || parseToolResult(response).parseError) {
      throw new Error();
    }
    return { response, elapsed_ms: performance.now() - started };
  } catch {
    return { failure: deadline.aborted ? 'timeout' : failure, elapsed_ms: performance.now() - started };
  } finally {
    if (transport.sessionId) await transport.terminateSession().catch(() => {});
    await client.close().catch(() => {});
  }
}

export async function capture(argv, token, send = fetch) {
  const [flag, plan, id, directory] = argv;
  const strict = flag === '--strict-day-once';
  const pin = strict ? strictPin : goldenPin;
  if (argv.length !== 4 || (!strict && flag !== '--live-once') || !directory || !token || token.trim().length < 32) throw new Error();
  const endpoint = captureEndpoint();
  const raw = readFileSync(plan);
  if (createHash('sha256').update(raw).digest('hex') !== pin) throw new Error();
  const item = JSON.parse(raw).queries.find(q => q.id === id);
  if (!item || item.reference_clock) throw new Error();
  mkdirSync(directory, { recursive: true, mode: 0o700 });
  const stat = lstatSync(directory);
  if (!stat.isDirectory() || (process.getuid && (stat.uid !== process.getuid() || (stat.mode & 0o077)))) throw new Error();
  const write = (path, data) => writeFileSync(path, JSON.stringify(data) + '\n', { flag: 'wx', mode: 0o600, flush: true });
  const lock = join(directory, 'pending-or-stopped.json');
  const record = join(directory, id + '.json');
  const mode = send === fetch ? 'live' : 'synthetic';
  const intent = { plan_sha256: pin, mode, id };
  // Leave the batch locked after interruption or any uncertain outcome.
  write(lock, intent);
  write(join(directory, id + '.intent'), intent);
  const fd = openSync(record, 'wx', 0o600);
  let result;
  try {
    const started = new Date().toISOString();
    result = await search(item.arguments, token, send, endpoint);
    if (strict) Object.assign(result, { started_at: started, finished_at: new Date().toISOString() });
    writeFileSync(fd, JSON.stringify({ plan_sha256: pin, mode, attempts: [{ ...item, ...result }] }) + '\n');
    fsyncSync(fd);
  } finally {
    closeSync(fd);
  }
  const payload = result.response?.structuredContent;
  const failures = probeFailureClasses(payload);
  const status = payload?.http_status ?? payload?.status;
  const protection = parseSearchProtection(payload);
  const benignBingCooldown = isBingCooldownOnly(protection);
  if (result.response?.isError || payload?.query !== item.arguments.query || !Array.isArray(payload.results)
      || payload.error != null || payload.blocked_reason != null || stopSignal(payload) && !benignBingCooldown
      || (status != null && (status < 200 || status >= 300)) || failures.captcha || failures.rate_limited
      || stopsProviderBatch(payload.provider_attempts)
      || payload.degraded === true && !benignBingCooldown
      || payload.retryable !== true && !benignBingCooldown
      || protection?.status !== 'complete' && !benignBingCooldown) throw new Error();
  if (strict) {
    // Reuse the offline page-proof checks before unlocking the next query.
    const script = fileURLToPath(new URL('../scripts/spec82-date-benchmark.py', import.meta.url));
    const { GATEWAY_TOKEN: unused, ...env } = process.env;
    const output = execFileSync(process.platform === 'win32' ? 'python' : 'python3',
      ['-B', script, '--strict-plan', plan, '--strict-captures', record],
      { env, timeout: 30000, stdio: ['ignore', 'pipe', 'pipe'] });
    const row = JSON.parse(output).strict_day.outcomes.find(entry => entry.id === id);
    const partialBingCooldown = benignBingCooldown && row?.protection === 'partial';
    const scoredStatus = ['returned', 'empty'].includes(row?.status)
      || partialBingCooldown && row?.status === 'invalid_response';
    if (!scoredStatus || row.nonverified !== 0 || row.protection !== 'complete' && !partialBingCooldown) throw new Error();
  }
  unlinkSync(lock);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    await capture(process.argv.slice(2), process.env.GATEWAY_TOKEN);
    console.log('Capture recorded.');
  } catch {
    console.error('Capture stopped. Review private batch records before any further sampling.');
    process.exitCode = 1;
  }
}
