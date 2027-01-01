// Extract candidates or dates inside the networkless RSSHub image.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { networkInterfaces } from 'node:os';
import { load } from 'cheerio';

assert(Object.values(networkInterfaces()).flat().every(item => item.internal));
const { route, list, pages } = JSON.parse(readFileSync(0, 'utf8'));
const selectors = new Map([
  ['/ithome/it', '#list > div.fl > ul > li > div > h2 > a'],
  ['/ithome/ranking/24h', '#d-1 > li'],
  ['/bjnews/cat/depth', '#waterfall-container .pin_demo > a'],
]);
assert(selectors.has(route));
const bj = route === '/bjnews/cat/depth';
if (pages) {
  const dates = pages.map(page => {
    const $ = load(page);
    const date = $(bj ? '.left-info .timer' : '#pubtime_baidu');
    assert(date.length <= 1);
    assert($(bj ? '#contentStr' : '#paragraph').text().trim());
    return date.text().trim();
  });
  process.stdout.write(JSON.stringify(dates));
} else {
  const $ = load(list);
  const nodes = $(selectors.get(route));
  const links = nodes.slice(0, 3).toArray().map(node => {
    const a = route === '/ithome/ranking/24h' ? $(node).find('a') : $(node);
    assert.equal(a.length, 1);
    assert(a.text().trim());
    return a.attr('href');
  });
  nodes.slice(3).remove();
  process.stdout.write(JSON.stringify({ links, list: $.html(), count: nodes.length }));
}
