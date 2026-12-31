// Supply a single previously fetched list and its approved pages to the real
// RSSHub handler. The container has no publisher network access.
import assert from 'node:assert/strict';
import { once } from 'node:events';
import { registerHooks } from 'node:module';
import { networkInterfaces } from 'node:os';
import { readFileSync } from 'node:fs';

assert(Object.values(networkInterfaces()).flat().every(item => item.internal));
const write = process.stdout.write.bind(process.stdout);
process.stdout.write = process.stderr.write = () => true;
const { route, index, list, pages } = JSON.parse(readFileSync(0, 'utf8'));
const cctv = ['/cctv/china', '/cctv/world', '/cctv/tech'].includes(route);
assert(cctv || ['/yicai/brief', '/yicai/latest'].includes(route));
if (cctv) {
  assert(Object.keys(pages).length >= 1 && Object.keys(pages).length <= 3);
  assert.equal(index, 'https://news.cctv.com/2019/07/gaiban/cmsdatainterface/page/' + route.slice(6) + '_1.jsonp');
}
const calls = [];
globalThis.fixtureRead = async (url, options) => {
  calls.push(url);
  assert.equal(options?.method?.toUpperCase() ?? 'GET', 'GET');
  if (calls.length === 1) {
    assert.equal(url, index);
    return { data: list, body: list };
  }
  assert(cctv || route === '/yicai/latest');
  assert(Object.hasOwn(pages, url));
  return { data: pages[url], body: pages[url] };
};
registerHooks({
  resolve(specifier, context, next) {
    if (specifier === './ofetch-BqCpylTu.mjs' && context.parentURL === 'file:///app/dist/got-BQQP4KR4.mjs') {
      return { shortCircuit: true, url: 'data:text/javascript,export%20const%20t%3DglobalThis.fixtureRead' };
    }
    return next(specifier, context);
  },
});
const { default: server } = await import('./dist/index.mjs');
if (!server.listening) await once(server, 'listening');
const response = await fetch('http://127.0.0.1:18081' + route + '?sorted=false&limit=3',
  { redirect: 'error', signal: AbortSignal.timeout(10000) });
assert.equal(response.status, 200);
assert.equal(calls[0], index);
assert.deepEqual(calls.slice(1).sort(), Object.keys(pages).sort());
const bytes = Buffer.from(await response.arrayBuffer());
assert(bytes.length <= 1048576);
write(bytes, () => process.exit(0));
