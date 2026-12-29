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
  ['./got-BQQP4KR4.mjs', 'export const t = (...args) => globalThis.fixtureRequest(...args)'],
  ['./cache-DIaaetMW.mjs', 'export const t = {tryGet: (_, load) => load()}'],
  ['./ofetch-BqCpylTu.mjs', 'export const t = Object.assign((...args) => globalThis.fixtureJson(...args), ' +
    '{ raw: (...args) => globalThis.fixtureRaw(...args) })'],
]);
registerHooks({
  resolve(specifier, context, next) {
    if (replacements.has(specifier)) {
      return { shortCircuit: true, url: 'data:text/javascript,' + encodeURIComponent(replacements.get(specifier)) };
    }
    return next(specifier, context);
  },
});
// Registry pattern matches alone do not prove these candidates are dispatchable.
const { default: registry } = await import('./dist/routes-Cua2hXVv.mjs');
// The digest handler sends the limit upstream and also slices an oversized
// response. It carries full descriptions, so no content goes to this log.
const { route: digest } = await registry.ifanr.routes['/digest'].module();
assert.equal(digest.path, '/digest');
const originalJson = globalThis.fixtureJson;
for (const [limit, expected] of [[undefined, 20], ['3', 3]]) {
  calls.length = 0;
  globalThis.fixtureJson = async (url, options) => {
    calls.push(url);
    if (url === 'https://sso.ifanr.com/api/v5/wp/buzz') {
      assert.deepEqual(options.query, { limit: expected, offset: 0 });
      return { objects: Array.from({ length: 24 }, (_, i) => ({
        post_id: 101 + i, post_title: 'Fixture', post_content: '<p>Test</p>',
        created_at: 1796086800, updated_at: 1796090400,
        buzz_original_url: 'https://unrequested.invalid/' + i,
      })) };
    }
    assert.equal(url, 'https://www.ifanr.com/digest');
    return '<html lang="zh-CN"><head><title>Fixture</title></head></html>';
  };
  const feed = await digest.handler({ req: { query: key => key === 'limit' ? limit : undefined } });
  assert.deepEqual(calls, ['https://sso.ifanr.com/api/v5/wp/buzz', 'https://www.ifanr.com/digest']);
  assert.deepEqual(feed.item.map(item => item.link),
    Array.from({ length: expected }, (_, i) => 'https://www.ifanr.com/digest/' + (101 + i)));
  assert.equal(feed.item[0].description, '<p>Test</p>');
  assert.equal(feed.item[0].pubDate.epochMilliseconds, 1796086800000);
  assert.equal(feed.item[0].updated.epochMilliseconds, 1796090400000);
  console.log(JSON.stringify({ route: '/ifanr/digest', limit: limit ?? null, items: expected, syntheticRequests: calls.length }));
}
globalThis.fixtureJson = originalJson;
calls.length = 0;
const { route: rank } = await registry['163'].routes['/news/rank/:category/:type?/:time?'].module();
await assert.rejects(async () => rank.handler({
  req: { param: key => ({ category: 'whole', type: 'click', time: 'day' })[key] },
}), { name: 'InvalidParameterError', message: /^Bad category/ });
const { route: daily } = await registry.nbd.routes['/daily'].module();
const redirects = [];
await daily.handler({ set: (key, value) => redirects.push([key, value]) });
assert.deepEqual(redirects, [['redirect', '/nbd/332']]);
assert.deepEqual(calls, []);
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

// The file search handler passes n to the upstream index. It does not
// truncate the table locally before reading each listed article.
const search = 'http://sousuo.gov.cn/list.htm';
const { route: documents } = await import('./dist/gov-wenjian-Ij_syds4.mjs');
assert.equal(documents.path, '/wenjian/:pcodeJiguan?');
for (const [query, requested, returned] of [[{}, 20, 8], [{ limit: '3' }, 3, 3], [{ limit: '3' }, 3, 8]]) {
  calls.length = 0;
  const articles = links.slice(0, returned);
  globalThis.fixtureRequest = async (url, options) => {
    calls.push(url);
    if (url !== search) {
      assert(articles.includes(url));
      return { data: '<div id="UCAP-CONTENT">Example</div>' };
    }
    assert.deepEqual(options.searchParams, { n: requested, sort: 'pubtime', t: 'paper', pcodeJiguan: '' });
    const rows = articles.map(link => '<tr><td></td><td><a href="' + link +
      '">Document</a></td><td></td><td></td><td>2026-12-01</td></tr>');
    return { url, data: '<div class="dataBox"><table><tr><th>Title</th></tr>' + rows.join('') + '</table></div>' };
  };
  const feed = await documents.handler({ req: { param: () => undefined, query: key => query[key] } });
  assert.deepEqual(calls, [search, ...articles]);
  assert.deepEqual(feed.item.map(item => item.link), articles);
  assert(feed.item.every(item => item.description === 'Example'));
  console.log(JSON.stringify({ route: '/gov/zhengce/wenjian', requested, returned, syntheticRequests: calls.length }));
}

const department = 'http://www.gov.cn/zhengce/zhengceku/bmwj/';
const { route: library } = await import('./dist/gov-zhengceku-D-0S4jko.mjs');
assert.equal(library.path, '/zhengceku/:department');
const html = '<div class="news_box"><div class="list"><ul>' + links.map(link =>
  '<li><h4><a href="' + link + '">Document</a><span class="date">2026-12-01</span></h4></li>'
).join('') + '</ul></div></div>';
for (const charset of ['utf-8', 'gbk']) {
  calls.length = 0;
  globalThis.fixtureRaw = async url => {
    calls.push(url);
    return { headers: new Headers({ 'content-type': 'text/html; charset=' + charset }),
      _data: charset === 'utf-8' ? html : '' };
  };
  globalThis.fixtureJson = async (url, options) => {
    calls.push(url);
    assert.equal(options.responseType, 'arrayBuffer');
    return Buffer.from(html, 'ascii');
  };
  const feed = await library.handler({ req: { param: key => key === 'department' ? 'bmwj' : undefined,
    query: key => key === 'limit' ? '3' : undefined } });
  assert.deepEqual(calls, charset === 'utf-8' ? [department] : [department, department]);
  assert.deepEqual(feed.item.map(item => item.link), links);
  console.log(JSON.stringify({ route: '/gov/zhengce/zhengceku/bmwj', charset, syntheticRequests: calls.length }));
}

// The three WAG sample slots do not limit the handler's own cold-cache work.
async function exercise(route, parameter, value, discovery, articles, fixture) {
  for (const limit of [undefined, '3']) {
    calls.length = 0;
    let active = 0;
    let peak = 0;
    const request = async input => {
      const url = typeof input === 'string' ? input : input.url;
      calls.push(url);
      if (url === discovery) return fixture.index;
      assert(articles.includes(url), url);
      peak = Math.max(peak, ++active);
      await new Promise(resolve => setImmediate(resolve));
      active--;
      return { data: fixture.body };
    };
    globalThis.fixtureRequest = globalThis.fixtureJson = request;
    const feed = await route.handler({ req: {
      param: key => key === parameter ? value : undefined,
      query: key => key === 'limit' ? limit : undefined,
    } });
    assert.deepEqual(calls, [discovery, ...articles]);
    assert.deepEqual(feed.item.map(item => item.link), fixture.links ?? articles);
    assert.equal(peak, fixture.peak);
    console.log(JSON.stringify({ route: fixture.route, limit: limit ?? null, peak, syntheticRequests: calls.length }));
  }
}

const { route: news } = await import('./dist/gov-news-BtO-rGaA.mjs');
assert.equal(news.path, '/news/:uid');
for (const [uid, path] of [['yw', '/yaowen/liebiao/'], ['bm', '/lianbo/']]) {
  const base = origin + path;
  const entries = Array.from({ length: 24 }, (_, i) => ({ URL: 'article-' + i + '.htm', TITLE: 'Sample' }));
  await exercise(news, 'uid', uid, base + 'YAOWENLIEBIAO.json',
    entries.slice(0, 20).map(entry => base + entry.URL), {
      route: '/gov/cn/news/' + uid, index: entries, peak: 3,
      body: '<meta name="firstpublishedtime" content="2026-12-01-09:00:00"><div id="UCAP-CONTENT">Article</div>',
    });
}

const { route: npc } = await import('./dist/gov-npc-DHzJvjQ-.mjs');
const npcBase = 'http://www.npc.gov.cn/npc/c2/c12435/';
const npcLinks = links.map((_, i) => npcBase + i + '.html');
const withPdf = [npcBase + 'notice.pdf', ...npcLinks];
await exercise(npc, 'caty', 'c12435', npcBase, npcLinks, {
  route: '/gov/npc/c12435', links: withPdf, peak: 3,
  index: { data: '<div class="clist">' + withPdf.map(url =>
    '<a href="' + url + '">Item</a><span>2026-12-01</span>').join('') + '</div>' },
  body: '<title>Notice</title><script>var fbrq = "2026年12月01日 09:00";</script><div id="Zoom">Text</div>',
});

const { route: moe } = await import('./dist/gov-moe-oVp7oSVk.mjs');
const moeBase = 'https://www.moe.gov.cn/';
const moeLinks = links.map((_, i) => moeBase + 'srcsite/' + i + '.html');
const withLive = [moeBase + 'live/event', ...moeLinks];
await exercise(moe, 'type', 'newest_file', moeBase, moeLinks, {
  route: '/gov/moe/newest_file', links: withLive, peak: moeLinks.length,
  index: { data: '<div id="nine_con1"><ul>' + withLive.map(url =>
    '<li><a href="' + url + '">Document</a></li>').join('') + '</ul></div>' },
  body: '<div id="content_body_xxgk">Document</div>',
});
