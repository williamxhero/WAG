// Run only in the pinned networkless image. Exercise the real route with
// synthetic index/article responses and a cold cache on every invocation.
import assert from 'node:assert/strict';
import { registerHooks } from 'node:module';

const origin = 'https://www.gov.cn';
const index = origin + '/zhengce/zuixin/';
const links = Array.from({ length: 8 }, (_, n) => origin + '/zhengce/content/202612/content_' + (100 + n) + '.htm');
const redirected = index + 'archive/';
const listing = redirected + 'list.json';
const header = '<img class="wordlogo" src="/logo"><link rel="icon" href="/icon">';
let useJson = false;
const calls = [];
globalThis.fixtureRequest = async url => {
  calls.push(url);
  if (url === index && useJson) return { data: '<script>window.location.href = "./archive/"</script>' };
  if (url === redirected && useJson) return { data: header + '<script>load({url: "./list.json"})</script>' };
  if (url === index) return { data: header +
    links.map(link => '<h4><a href="' + link + '">Sample</a></h4>').join('') };
  assert(links.includes(url));
  return { data: '<meta name="firstpublishedtime" content="2026-12-01-09:00:00">' +
    '<meta name="lastmodifiedtime" content="2026-12-02-10:00:00"><div id="UCAP-CONTENT">Example</div>' };
};
globalThis.fixtureJson = async url => {
  assert(useJson);
  assert.equal(url, listing);
  calls.push(url);
  return ['/other/content_9.htm', ...links.map(link => new URL(link).pathname)]
    .map(URL => ({ TITLE: 'Sample', URL }));
};
const replacements = new Map([
  ['./got-BQQP4KR4.mjs', 'export const t = globalThis.fixtureRequest'],
  ['./cache-DIaaetMW.mjs', 'export const t = {tryGet: (_, load) => load()}'],
  ['./ofetch-BqCpylTu.mjs', 'export const t = globalThis.fixtureJson'],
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
async function check(query, expected) {
  calls.length = 0;
  const feed = await route.handler({ req: { param: () => ({}), query: key => query[key] } });
  const discovery = useJson ? [index, redirected, listing] : [index];
  assert.deepEqual(calls, [...discovery, ...links.slice(0, expected)]);
  assert.equal(feed.item.length, expected);
  assert.equal(feed.item[0].pubDate.toString(), '2026-12-01T01:00:00Z');
  assert.equal(feed.item[0].updated.toString(), '2026-12-02T02:00:00Z');
  console.log(JSON.stringify({ route: '/gov/zhengce/zuixin', query, useJson, syntheticRequests: calls.length }));
}
for (useJson of [false, true]) {
  await check({}, 8);
  await check({ limit: '3' }, 8);
  await check({ sorted: 'false', limit: '3' }, 3);
}
