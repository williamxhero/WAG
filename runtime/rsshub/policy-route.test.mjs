// Run only in the pinned networkless image. Exercise the real route with
// synthetic index/article responses and a cold cache on every invocation.
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';

const origin = 'https://www.gov.cn';
const index = origin + '/zhengce/zuixin/';
const links = Array.from({ length: 8 }, (_, n) => index + 'content_' + (100 + n) + '.htm');
const calls = [];
globalThis.fixtureRequest = async url => {
  calls.push(url);
  if (url === index) return { data: '<img class="wordlogo" src="/logo"><link rel="icon" href="/icon">' +
    links.map(link => '<h4><a href="' + link + '">Sample</a></h4>').join('') };
  assert(links.includes(url));
  return { data: '<meta name="firstpublishedtime" content="2026-12-01-09:00:00"><div id="UCAP-CONTENT">Example</div>' };
};
const replacements = new Map([
  ['./got-BQQP4KR4.mjs', 'export const t = globalThis.fixtureRequest'],
  ['./cache-DIaaetMW.mjs', 'export const t = {tryGet: (_, load) => load()}'],
  ['./ofetch-BqCpylTu.mjs', 'export const t = () => { throw Error("unexpected JSON request") }'],
]);
registerHooks({
  resolve(specifier, context, next) {
    if (replacements.has(specifier)) {
      return { shortCircuit: true, url: 'data:text/javascript,' + encodeURIComponent(replacements.get(specifier)) };
    }
    return next(specifier, context);
  },
});
const { route } = await import('./dist/gov-zuixin-mPawuq21.mjs');
assert.equal(route.path, '/zuixin');
for (const [query, expected] of [[{}, 8], [{ limit: '3' }, 8], [{ sorted: 'false', limit: '3' }, 3]]) {
  calls.length = 0;
  const feed = await route.handler({ req: { param: () => ({}), query: key => query[key] } });
  assert.deepEqual(calls, [index, ...links.slice(0, expected)]);
  assert.equal(feed.item.length, expected);
  console.log(JSON.stringify({ route: '/gov/zhengce/zuixin', query, syntheticRequests: calls.length }));
}
