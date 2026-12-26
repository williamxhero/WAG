// Run from /app via node --input-type=module on stdin in the pinned image.
// Register only inert handlers. Never load publisher modules or dispatch a feed.
import assert from 'node:assert/strict';
import { Hono } from 'hono';
import { matchedRoutes } from 'hono/route';
import { r as registerFeeds } from './dist/registry-helpers-TFWUQbW-.mjs';
import registry from './dist/routes-Cua2hXVv.mjs';

const paths = JSON.parse(process.argv[2]);
assert.equal(paths.length, 91);
assert.equal(new Set(paths).size, paths.length);
// Use the image's own ordering and Hono router. Strip all lazy modules and
// terminate in the first middleware, before any feed callback can run.
const definitions = {};
const metadata = new Map();
for (const [namespace, entry] of Object.entries(registry)) {
  const routes = {};
  definitions[namespace] = { routes };
  for (const [suffix, route] of Object.entries(entry.routes ?? {})) {
    const pattern = '/' + namespace + (suffix === '/' ? '' : suffix);
    const flags = route.features ?? {};
    const config = flags.requireConfig ?? [];
    routes[suffix] = { handler() { throw new Error('unexpected feed dispatch'); } };
    metadata.set(pattern, { pattern, browser: flags.requirePuppeteer === true,
      config: Array.isArray(config) ? config.some(field => field.optional !== true) : Boolean(config),
      antiCrawler: flags.antiCrawler === true });
  }
}
const app = new Hono();
app.use('*', c => c.json(matchedRoutes(c).slice(1).map(r => r.path)));
registerFeeds(app, definitions);
const rows = [];
for (const path of paths) {
  assert.match(path, /^\/(?!\/)[^?#\\\s]+$/u);
  const response = await app.request(path);
  assert.equal(response.status, 200);
  const matches = (await response.json()).map(pattern => {
    assert(metadata.has(pattern), pattern);
    return metadata.get(pattern);
  });
  rows.push({ path, selected: matches[0]?.pattern ?? null, matches });
}
assert.equal(rows.find(row => row.path === '/zhihu/hot').selected, '/zhihu/hot/:category?');
assert.equal(rows.find(row => row.path === '/gov/zhengce/zuixin').selected, '/gov/zhengce/zuixin');
assert.equal(rows.find(row => row.path === '/gov/zhengce/wenjian').selected, '/gov/zhengce/wenjian/:pcodeJiguan?');
assert.equal(rows.find(row => row.path === '/gov/zhengce/zhengceku/bmwj').selected, '/gov/zhengce/zhengceku/:department');
assert.equal(rows.find(row => row.path === '/chinanews').selected, '/chinanews');
assert.deepEqual(rows.find(row => row.path === '/nytimes/daily_briefing_chinese').matches.map(
  ({ pattern, browser }) => [pattern, browser]),
[['/nytimes/daily_briefing_chinese', false], ['/nytimes/:lang?', true]]);
console.log(JSON.stringify({ basis: 'offline_route_patterns', rows }));
