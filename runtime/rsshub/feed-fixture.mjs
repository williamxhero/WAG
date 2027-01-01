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
const { route, index, list, pages, preview = false } = JSON.parse(readFileSync(0, 'utf8'));
const broadcast = route === '/cctv/tv/lm/xwlb';
const cctv = ['/cctv/china', '/cctv/world', '/cctv/tech'].includes(route);
const articles = ['/ithome/it', '/ithome/ranking/24h', '/bjnews/cat/depth'].includes(route);
const fixed = new Map([
  ['/ifeng/news', 'https://news.ifeng.com/'],
  ['/ithome/it', 'https://it.ithome.com/'],
  ['/ithome/ranking/24h', 'https://www.ithome.com/block/rank.html'],
  ['/bjnews/cat/depth', 'https://www.bjnews.com.cn/depth'],
  ['/36kr/newsflashes', 'https://www.36kr.com/newsflashes'],
  ['/caixin/k', 'https://k.caixin.com/app/v1/list?productIdList=8,28&uid&unit=1&name&code&deviceType&device&userTag&p=1&c=20'],
  ['/thepaper/sidebar', 'https://cache.thepaper.cn/contentapi/wwwIndex/rightSidebar'],
  ['/thepaper/featured', 'https://m.thepaper.cn/'],
  ['/zhihu/daily', 'https://daily.zhihu.com/api/4/stories/latest'],
  ['/bilibili/popular/all', 'https://api.bilibili.com/x/web-interface/popular'],
  ['/gelonghui/live', 'https://www.gelonghui.com/api/live-channels/all/lives/v4'],
  ['/baidu/top', 'https://top.baidu.com/board?tab=realtime'],
  ['/wallstreetcn/live', 'https://api-one-wscn.awtmt.com/apiv1/content/lives?channel=global-channel&limit=3'],
  ['/wallstreetcn/news', 'https://api-one-wscn.awtmt.com/apiv1/content/information-flow?channel=global&accept=article&limit=3'],
]);
assert(fixed.has(route) || broadcast || cctv || ['/yicai/brief', '/yicai/latest'].includes(route));
if (fixed.has(route)) {
  assert.equal(index, fixed.get(route));
  if (articles || route === '/ifeng/news') assert.equal(Object.keys(pages).length, 3);
  else assert(Object.keys(pages).length <= (['/wallstreetcn/news', '/zhihu/daily', '/thepaper/sidebar',
    '/thepaper/featured'].includes(route) ? 3 : 0));
}
assert(!preview || broadcast);
if (broadcast) {
  assert.equal(index, 'https://tv.cctv.com/lm/xwlb/');
  assert.equal(Object.keys(pages).length, preview ? 0 : 3);
}
if (cctv) {
  assert(Object.keys(pages).length >= 1 && Object.keys(pages).length <= 3);
  assert.equal(index, 'https://news.cctv.com/2019/07/gaiban/cmsdatainterface/page/' + route.slice(6) + '_1.jsonp');
}
const calls = [];
const direct = {
  '/bjnews/cat/depth': ['bjnews-cat-DNvPAVnD', 'bjnews-utils-Cw1BezvA'],
  '/zhihu/daily': ['zhihu-daily-uZN5S0Kd'],
  '/thepaper/sidebar': ['thepaper-sidebar-CLEn2QV7', 'thepaper-utils-CT640ybD'],
  '/thepaper/featured': ['thepaper-featured-DqLGkmtI', 'thepaper-utils-CT640ybD'],
};
globalThis.fixtureRead = async (url, options) => {
  if (route === '/ifeng/news' && url === 'https://news.ifeng.com') url += '/';
  if (route === '/thepaper/featured' && url === 'https://m.thepaper.cn') url += '/';
  calls.push(url);
  assert.equal(options?.method?.toUpperCase() ?? 'GET', 'GET');
  if (calls.length === 1) {
    assert.equal(url, index);
    return direct[route] ? list : { data: list, body: list };
  }
  if (direct[route]) {
    assert(Object.hasOwn(pages, url));
    return pages[url];
  }
  assert(articles || broadcast || cctv || route === '/ifeng/news' || route === '/yicai/latest' || route === '/wallstreetcn/news');
  if (broadcast) {
    assert.match(url, /^https:\/\/tv\.cctv\.com\/lm\/xwlb\/day\/[0-9]{8}\.shtml$/);
    assert(calls.length <= 4);
    if (preview) return { data: '<html></html>', body: '<html></html>' };
    const { load } = await import('cheerio');
    const $ = load(pages[url]);
    assert($('body li a[href][title]').toArray().some(a => $(a).attr('title').trim() && $(a).attr('href').trim()));
  }
  assert(Object.hasOwn(pages, url));
  return { data: pages[url], body: pages[url] };
};
registerHooks({
  resolve(specifier, context, next) {
    if (specifier === './ofetch-BqCpylTu.mjs'
        && direct[route]?.some(name => context.parentURL === 'file:///app/dist/' + name + '.mjs')) {
      return { shortCircuit: true, url: 'data:text/javascript,export%20const%20t%3DglobalThis.fixtureRead' };
    }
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
if (preview) assert.equal(new Set(calls.slice(1)).size, 3);
else assert.deepEqual(calls.slice(1).sort(), Object.keys(pages).sort());
const bytes = Buffer.from(await response.arrayBuffer());
assert(bytes.length <= 1048576);
write(bytes, () => process.exit(0));
