// Run from /app via node --input-type=module on stdin in the pinned image.
// Register only inert handlers. Never load publisher modules or dispatch a feed.
import assert from 'node:assert/strict';
import { Hono } from 'hono';
import registry from './dist/routes-Cua2hXVv.mjs';

const paths = JSON.parse(process.argv[2]);
assert.equal(paths.length, 91);
assert.equal(new Set(paths).size, paths.length);
const rows = [];
for (const path of paths) {
  assert.match(path, /^\/(?!\/)[^?#\\\s]+$/u);
  const matches = [];
  for (const [namespace, entry] of Object.entries(registry)) {
    const prefix = '/' + namespace;
    if (path !== prefix && !path.startsWith(prefix + '/')) continue;
    for (const [suffix, route] of Object.entries(entry.routes)) {
      const pattern = suffix === '/' ? prefix : prefix + suffix;
      const app = new Hono({ strict: false });
      app.get(pattern, c => c.body(null, 204));
      const response = await app.request(path);
      if (response.status === 404) continue;
      assert.equal(response.status, 204);
      const flags = route.features ?? {};
      const config = flags.requireConfig ?? [];
      matches.push({ pattern, browser: flags.requirePuppeteer === true,
        config: Array.isArray(config) ? config.some(field => field.optional !== true) : Boolean(config),
        antiCrawler: flags.antiCrawler === true });
    }
  }
  rows.push({ path, matches });
}
assert(rows.find(row => row.path === '/zhihu/hot').matches.some(m => m.pattern === '/zhihu/hot/:category?'));
assert(rows.find(row => row.path === '/gov/zhengce/zuixin').matches.some(m => m.pattern === '/gov/zhengce/zuixin'));
assert(rows.find(row => row.path === '/chinanews').matches.some(m => m.pattern === '/chinanews'));
console.log(JSON.stringify({ basis: 'offline_route_patterns', rows }));
