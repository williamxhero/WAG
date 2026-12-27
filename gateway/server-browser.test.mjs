import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import crypto from 'node:crypto';
import http from 'node:http';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { Client } from '@modelcontextprotocol/sdk/client/index.js';
import { StreamableHTTPClientTransport } from '@modelcontextprotocol/sdk/client/streamableHttp.js';
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { createMcpExpressApp } from '@modelcontextprotocol/sdk/server/express.js';
import { StreamableHTTPServerTransport } from '@modelcontextprotocol/sdk/server/streamableHttp.js';
import * as z from 'zod/v4';

const moduleDir = path.dirname(fileURLToPath(import.meta.url));
const publicLocation = 'https://8.8.8.8/';

async function listen(server) {
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  return server.address().port;
}

async function browserFixture(t, env = {}) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'wag-browser-'));
  const artifactDir = path.join(root, 'artifacts');
  const outputDir = path.join(root, 'browser-output');
  await fs.mkdir(artifactDir); await fs.mkdir(outputDir);
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  const screenshot = { bytes: Buffer.from('abc'), filenames: [] };
  const waits = [];
  const sessions = new Map();
  const streams = new Set();
  const failure = { tool: null };
  const app = createMcpExpressApp({ host: '127.0.0.1' });
  app.all('/mcp', async (req, res) => {
    if (req.method === 'GET') {
      streams.add(res);
      res.once('close', () => streams.delete(res));
    }
    if (req.body?.method === 'tools/call' && req.body.params.name === failure.tool) {
      return res.json({ jsonrpc: '2.0', id: req.body.id, error: { code: -32603, message: 'offline upstream failure' } });
    }
    let transport = sessions.get(req.get('mcp-session-id'))?.transport;
    if (!transport && req.method === 'POST') {
      const server = new McpServer({ name: 'offline-playwright', version: '1.0.0' });
      // Locked Playwright MCP accepts fractional seconds. Record rather than sleep.
      server.registerTool('browser_wait_for', { inputSchema: { time: z.number().optional() } }, async ({ time }) => {
        waits.push(time);
        if (!time) return { isError: true, content: [{ type: 'text', text: 'Either time, text or textGone must be provided' }] };
        return { content: [{ type: 'text', text: 'wait complete' }] };
      });
      server.registerTool('browser_evaluate', { inputSchema: { function: z.string() } }, async () => ({
        content: [{ type: 'text', text: JSON.stringify(publicLocation) }],
      }));
      // Emulate the locked SDK: every screenshot writes a file; an explicit
      // filename produces a text link only, while an implicit one adds an image.
      server.registerTool('browser_take_screenshot', { inputSchema: { fullPage: z.boolean(), filename: z.string().optional() } }, async ({ filename }) => {
        const destination = filename ?? path.join(artifactDir, 'playwright', `${crypto.randomUUID()}.png`);
        await fs.mkdir(path.dirname(destination), { recursive: true });
        await fs.writeFile(destination, screenshot.bytes);
        screenshot.filenames.push(destination);
        return { content: [{ type: 'text', text: `Screenshot saved: ${destination}` },
          ...(filename ? [] : [{ type: 'image', data: screenshot.bytes.toString('base64'), mimeType: 'image/png' }])] };
      });
      transport = new StreamableHTTPServerTransport({
        sessionIdGenerator: () => crypto.randomUUID(),
        onsessioninitialized: id => sessions.set(id, { server, transport }),
      });
      await server.connect(transport);
    }
    if (!transport) return res.status(404).end();
    await transport.handleRequest(req, res, req.body);
  });
  const upstream = http.createServer(app);
  const upstreamPort = await listen(upstream);
  t.after(async () => {
    for (const { server } of sessions.values()) await server.close();
    upstream.closeAllConnections();
    await new Promise(resolve => upstream.close(resolve));
  });

  const reservation = http.createServer();
  const gatewayPort = await listen(reservation);
  await new Promise(resolve => reservation.close(resolve));
  const token = crypto.randomUUID();
  const child = spawn(process.execPath, [path.join(moduleDir, 'server.mjs')], {
    cwd: moduleDir,
    env: {
      PATH: process.env.PATH, SystemRoot: process.env.SystemRoot,
      GATEWAY_TOKEN: token,
      CRAWL4AI_TOKEN: '',
      GATEWAY_BIND_HOST: '127.0.0.1',
      GATEWAY_HOST: '127.0.0.1',
      GATEWAY_ALLOWED_HOSTS: '127.0.0.1',
      GATEWAY_PORT: String(gatewayPort),
      GATEWAY_TOKEN_RATE_LIMIT: '1000',
      PLAYWRIGHT_MCP_URL: `http://127.0.0.1:${upstreamPort}/mcp`,
      SEARXNG_URL: `http://127.0.0.1:${upstreamPort}`,
      CRAWL4AI_URL: `http://127.0.0.1:${upstreamPort}`,
      EGRESS_PROXY: `http://127.0.0.1:${upstreamPort}`,
      ARTIFACT_DIR: artifactDir,
      ARTIFACT_BASE_URL: `http://127.0.0.1:${gatewayPort}`,
      PLAYWRIGHT_OUTPUT_DIR: outputDir,
      ...env,
    },
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  t.after(async () => {
    if (child.exitCode !== null || child.signalCode !== null) return;
    await new Promise(resolve => { child.once('exit', resolve); child.kill(); });
  });
  await new Promise((resolve, reject) => {
    let output = '';
    const timer = setTimeout(() => reject(new Error(`gateway startup timed out: ${output}`)), 20000);
    const finish = error => { clearTimeout(timer); error ? reject(error) : resolve(); };
    child.stdout.on('data', chunk => {
      output += chunk.toString();
      if (output.includes('web-access-gateway listening')) finish();
    });
    child.stderr.on('data', chunk => { output += chunk.toString(); });
    child.once('exit', code => finish(new Error(`gateway exited during startup (${code}): ${output}`)));
  });
  const client = new Client({ name: 'browser-contract-test', version: '1.0.0' });
  await client.connect(new StreamableHTTPClientTransport(new URL(`http://127.0.0.1:${gatewayPort}/mcp`), {
    requestInit: { headers: { authorization: `Bearer ${token}` } },
  }));
  t.after(() => client.close());
  const call = args => client.callTool({ name: 'web_browser', arguments: args });
  const close = session_id => call({ session_id, actions: [{ type: 'close' }] });
  const disconnected = () => new Promise((resolve, reject) => {
    if (!streams.size) return resolve();
    const timer = setTimeout(() => reject(new Error('upstream browser stream was not closed')), 1000);
    for (const stream of streams) stream.once('close', () => {
      if (streams.size) return;
      clearTimeout(timer);
      resolve();
    });
  });
  return { client, waits, call, close, failure, streams, disconnected, artifactDir, outputDir, screenshot, token };
}

test('page-only browser output remains retrieval-only and cannot manufacture publication proof', async t => {
  const fixture = await browserFixture(t, { WAG_SEARCH_EVIDENCE_POLICY: 'spec82_page_only' });
  const result = await fixture.call({ actions: [{ type: 'wait', ms: 100 }] });
  assert.notEqual(result.isError, true, JSON.stringify(result));
  assert.equal(result.structuredContent.policy, 'spec82_page_only');
  assert.equal(result.structuredContent.state, 'unknown');
  assert.equal(result.structuredContent.date_level, 'E5');
  assert.equal(result.structuredContent.published_at, null);
  assert.deepEqual(JSON.parse(result.content[0].text), result.structuredContent);
});

test('installed browser output is outside retained storage and its directory is provisioned for both services', async () => {
  const root = path.resolve(moduleDir, '..');
  const playwright = await fs.readFile(path.join(root, 'systemd/web-access-playwright.service'), 'utf8');
  const gateway = await fs.readFile(path.join(root, 'systemd/web-access-gateway.service'), 'utf8');
  const bootstrap = await fs.readFile(path.join(root, 'scripts/bootstrap.sh'), 'utf8');
  const upgrade = await fs.readFile(path.join(root, 'scripts/upgrade.sh'), 'utf8');
  const template = await fs.readFile(path.join(root, 'config/gateway.env.template'), 'utf8');
  const staging = '/data/web-access-gateway/data/playwright/output';
  assert.ok(playwright.includes(`--output-dir ${staging} `));
  assert.equal(playwright.includes('--output-dir /data/web-access-gateway/artifacts'), false);
  for (const unit of [playwright, gateway]) {
    // A prior run can leave the tree (or its parent) root-owned; an unprivileged
    // "mkdir -p" as User=yosef then fails with EACCES and the service loops on
    // restart (observed 2026-10-07). Preparation must therefore repair ownership
    // with full privileges, covering the root-owned parent, not just `output`.
    assert.ok(unit.includes(`ExecStartPre=+/usr/bin/mkdir -p ${staging} `));
    assert.ok(unit.includes('ExecStartPre=+/usr/bin/chown yosef:yosef /data/web-access-gateway/data/playwright '));
    assert.equal(unit.includes('ExecStartPre=/usr/bin/mkdir'), false);
    assert.match(unit, /^ReadWritePaths=.*\/data\/web-access-gateway\/data\s*$/m);
    assert.match(unit, /^User=yosef\s*$/m);
  }
  assert.ok(bootstrap.includes('"$ROOT/data/playwright/output"'));
  assert.ok(bootstrap.includes('install -d -o "$APP_USER" -g "$APP_GROUP" -m 0750'));
  // Deployment layer: the documented upgrade path must provision the tree up front.
  assert.ok(upgrade.includes('install -d -o "$APP_USER" -g "$APP_GROUP" -m 0750'));
  assert.ok(upgrade.includes('"$ROOT/data/playwright/output"'));
  assert.ok(template.includes(`PLAYWRIGHT_OUTPUT_DIR=${staging}`));
});

test('web_browser rejects publication without leaving SDK output inside the retained quota and recovers', { timeout: 15000 }, async t => {
  const fixture = await browserFixture(t, { ARTIFACT_QUOTA_BYTES: '12' });
  const existing = path.join(fixture.artifactDir, 'operator-evidence.bin');
  await fs.writeFile(existing, Buffer.alloc(10, 120));
  const rejected = await fixture.call({ actions: [{ type: 'screenshot' }] });
  assert.equal(rejected.isError, true);
  assert.equal(rejected.structuredContent.error.kind, 'artifact_quota_exceeded');
  assert.deepEqual(await fs.readdir(fixture.artifactDir), ['operator-evidence.bin'], 'SDK files must not bypass rejected admission');
  assert.deepEqual(await fs.readdir(fixture.outputDir), [], 'owned screenshot staging is removed on rejection');
  await fixture.disconnected();
  fixture.screenshot.bytes = Buffer.from('ab');
  const recovered = await fixture.call({ actions: [{ type: 'screenshot' }] });
  assert.notEqual(recovered.isError, true, JSON.stringify(recovered));
  const artifact = recovered.structuredContent.outputs[0].artifact;
  assert.equal(artifact.bytes, 2);
  assert.equal(artifact.content_hash, crypto.createHash('sha256').update('ab').digest('hex'));
  const downloaded = await fetch(artifact.url, { headers: { authorization: `Bearer ${fixture.token}` } });
  assert.equal(downloaded.status, 200); assert.equal(await downloaded.text(), 'ab');
  assert.equal((await fs.readdir(fixture.artifactDir)).length, 2);
  assert.deepEqual(await fs.readdir(fixture.outputDir), []);
  for (const filename of fixture.screenshot.filenames) {
    assert.ok(filename.startsWith(fixture.outputDir + path.sep));
    assert.equal(JSON.stringify(recovered).includes(filename), false, 'do not publish temporary filesystem links');
    await assert.rejects(fs.stat(filename), { code: 'ENOENT' });
  }
  assert.equal((await fs.readFile(existing)).length, 10, 'existing retained evidence is untouched');
  await fixture.close(recovered.structuredContent.session_id);
});

test('web_browser forwards 1000 milliseconds as one upstream second', { timeout: 15000 }, async t => {
  const fixture = await browserFixture(t);
  const result = await fixture.call({ actions: [{ type: 'wait', ms: 1000 }] });
  assert.equal(result.isError, undefined);
  assert.deepEqual(fixture.waits, [1]);
  await fixture.close(result.structuredContent.session_id);
});

test('web_browser accepts a zero-millisecond no-op despite the upstream zero guard', { timeout: 15000 }, async t => {
  const fixture = await browserFixture(t);
  const result = await fixture.call({ actions: [{ type: 'wait', ms: 0 }] });
  assert.equal(result.isError, undefined);
  assert.deepEqual(fixture.waits, []);
  assert.equal(result.structuredContent.outputs[0].isError, undefined);
  assert.equal(result.structuredContent.url, publicLocation);
  assert.deepEqual(result.structuredContent.source, { url: publicLocation, host: '8.8.8.8' });
  assert.equal(result.structuredContent.outputs[0].content[0].text, 'Waited for 0 seconds');
  await fixture.close(result.structuredContent.session_id);
});

test('web_browser preserves the default, upper boundary and fractional upstream seconds', { timeout: 30000 }, async t => {
  const fixture = await browserFixture(t);
  const result = await fixture.call({ actions: [
    { type: 'wait' },
    { type: 'wait', ms: 10000 },
    { type: 'wait', ms: 1 },
    { type: 'wait', ms: 250 },
    { type: 'wait', ms: 999 },
    { type: 'wait', ms: 1001 },
    { type: 'wait', ms: 1500 },
    { type: 'wait', ms: 9999 },
  ] });
  assert.equal(result.isError, undefined);
  assert.deepEqual(fixture.waits, [1, 10, 0.001, 0.25, 0.999, 1.001, 1.5, 9.999]);
  assert.equal(result.structuredContent.outputs.length, 8);
  await fixture.close(result.structuredContent.session_id);
});

test('web_browser rejects invalid milliseconds before upstream work without closing a valid session', { timeout: 15000 }, async t => {
  const fixture = await browserFixture(t);
  const opened = await fixture.call({ actions: [{ type: 'wait', ms: 1 }] });
  const session_id = opened.structuredContent.session_id;
  for (const ms of [-1, 10001, 0.5, '1000', null, true, {}, []]) {
    const result = await fixture.call({ session_id, actions: [{ type: 'wait', ms }] });
    assert.equal(result.isError, true, `invalid ms: ${JSON.stringify(ms)}`);
  }
  assert.deepEqual(fixture.waits, [0.001]);
  const valid = await fixture.call({ session_id, actions: [{ type: 'wait', ms: 500 }] });
  assert.equal(valid.isError, undefined);
  assert.deepEqual(fixture.waits, [0.001, 0.5]);
  await fixture.close(session_id);
});

test('web_browser keeps the advertised millisecond, action and scroll ranges', { timeout: 15000 }, async t => {
  const fixture = await browserFixture(t);
  const { tools } = await fixture.client.listTools();
  const { actions } = tools.find(tool => tool.name === 'web_browser').inputSchema.properties;
  assert.deepEqual(actions.items.properties.type.enum, ['navigate', 'click', 'wait', 'scroll', 'snapshot', 'screenshot', 'close']);
  assert.equal(actions.minItems, 1);
  assert.equal(actions.maxItems, 8);
  assert.deepEqual(actions.items.properties.ms, { type: 'integer', minimum: 0, maximum: 10000 });
  assert.deepEqual(actions.items.properties.pixels, { type: 'integer', minimum: -3000, maximum: 3000 });
  const invalid = await fixture.call({ actions: [{ type: 'fill', ms: 1000 }] });
  assert.equal(invalid.isError, true);
  assert.deepEqual(fixture.waits, []);
});

for (const [label, failingTool, ms] of [
  ['upstream wait failure', 'browser_wait_for', 1500],
  ['location failure after a zero-duration no-op', 'browser_evaluate', 0],
]) {
  test(`web_browser closes and removes its session on ${label}`, { timeout: 15000 }, async t => {
    const fixture = await browserFixture(t);
    for (let attempt = 0; attempt < 3; attempt++) {
      const opened = await fixture.call({ actions: [{ type: 'wait', ms: 1 }] });
      assert.equal(opened.isError, undefined);
      const session_id = opened.structuredContent.session_id;
      assert.equal(fixture.streams.size, 1);
      fixture.failure.tool = failingTool;
      const failed = await fixture.call({ session_id, actions: [{ type: 'wait', ms }] });
      assert.equal(failed.isError, true);
      assert.match(failed.structuredContent.error.message, /offline upstream failure/);
      await fixture.disconnected();
      assert.equal(fixture.streams.size, 0);
      fixture.failure.tool = null;
      const stale = await fixture.call({ session_id, actions: [{ type: 'wait', ms: 1000 }] });
      assert.equal(stale.isError, true);
      assert.match(stale.structuredContent.error.message, /absent or expired/);
    }
    const recovered = await fixture.call({ actions: [{ type: 'wait', ms: 1000 }] });
    assert.equal(recovered.isError, undefined);
    assert.deepEqual(fixture.waits, [0.001, 0.001, 0.001, 1]);
    await fixture.close(recovered.structuredContent.session_id);
  });
}
