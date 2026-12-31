// Run in a disposable, networkless container. Stop at the first attempted
// publisher read. Never log request paths, parameters, credentials or bodies.
import assert from 'node:assert/strict';
import { AsyncLocalStorage } from 'node:async_hooks';
import { registerHooks } from 'node:module';
import { networkInterfaces } from 'node:os';
import { Hono } from 'hono';
import { matchedRoutes } from 'hono/route';

assert(Object.values(networkInterfaces()).flat().every(item => item.internal));
const write = process.stdout.write.bind(process.stdout);
process.stdout.write = process.stderr.write = () => true;
const context = new AsyncLocalStorage();
function stop(transport, input, method) {
  const row = context.getStore();
  if (row && !row.transport) {
    row.transport = transport;
    row.method = ['GET', 'POST', 'HEAD'].includes(method) ? method : 'other';
    try {
      const url = new URL(input?.url ?? input);
      if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password || url.port) throw Error();
      row.host = url.hostname;
      row.scheme = url.protocol.slice(0, -1);
    } catch {
      row.host = null;
    }
  }
  throw new Error('offline preview');
}
globalThis.fetch = async (url, opts) => stop('fetch', url, opts?.method ?? url?.method ?? 'GET');
globalThis.previewReader = transport => {
  const read = async (url, opts) => stop(transport, url, opts?.method?.toUpperCase() ?? url?.method ?? 'GET');
  read.raw = read;
  read.create = () => read;
  read.parseURL = read;
  return read;
};
const modules = new Map([
  ['./ofetch-BqCpylTu.mjs', 'ofetch'], ['./rss-parser-Cc_mp5Qh.mjs', 'rss'],
]);
registerHooks({
  resolve(specifier, options, next) {
    if (options.parentURL?.startsWith('file:///app/dist/') && modules.has(specifier)) {
      const source = 'export const t = globalThis.previewReader(' + JSON.stringify(modules.get(specifier)) + ')';
      return { shortCircuit: true, url: 'data:text/javascript,' + encodeURIComponent(source) };
    }
    return next(specifier, options);
  },
});
const { r: registerFeeds } = await import('./dist/registry-helpers-TFWUQbW-.mjs');
const { default: registry } = await import('./dist/routes-Cua2hXVv.mjs');
const app = new Hono();
app.onError((error, c) => {
  if (error.name === 'InvalidParameterError') context.getStore().reason = 'invalid_parameter';
  return c.body(null, 500);
});
app.use('*', async (c, next) => {
  context.getStore().pattern = matchedRoutes(c)[1]?.path;
  await next();
  if (c.get('redirect') === '/nbd/332') context.getStore().reason = 'internal_redirect';
  return c.body(null, 204);
});
registerFeeds(app, registry);
const rows = [];
const paths = JSON.parse(process.argv[2]);
assert.equal(paths.length, 91);
assert.equal(new Set(paths).size, paths.length);
async function preview(route) {
  assert.match(route, /^\/(?!\/)[^?#\\\s]+$/u);
  const row = { route };
  await context.run(row, async () => {
    let timer;
    try {
      await Promise.race([
        app.request(route + '?sorted=false&limit=3'),
        new Promise((_, reject) => { timer = setTimeout(reject, 3000); }),
      ]);
    } catch {
      row.incomplete = true;
    } finally {
      clearTimeout(timer);
    }
  });
  return { ...row };
}
for (const route of paths) rows.push(await preview(route));
// Never follow a dynamic redirect. These two independent probes exercise
// fixed paths without changing the catalog or treating a narrower feed as equivalent.
const alternatives = [await preview('/nbd/332'), await preview('/163/news/rank/news/click/day')];
write(JSON.stringify({ basis: 'offline_handler_preview', rows, alternatives }), () => process.exit(0));
