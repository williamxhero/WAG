// Run with --network none in the pinned RSSHub image. Only the selected
// handler gets an upstream reader. The parent owns all publisher connections.
import { once } from 'node:events';
import { registerHooks } from 'node:module';
import { createInterface } from 'node:readline';

const output = process.stdout.write.bind(process.stdout);
// RSSHub also logs to stdout. Keep logs and response content out of the protocol.
process.stdout.write = () => true;
const input = createInterface({ input: process.stdin, crlfDelay: Infinity, terminal: false })[Symbol.asyncIterator]();
const limit = 1048576;
const route = process.argv[1];
const news = ['/gov/cn/news/bm', '/gov/cn/news/yw'].includes(route);
const library = route === '/gov/zhengce/zhengceku/bmwj';
const cac = route === '/gov/cac/wxzw/wxfb';
if (process.argv.length !== 2 || (!news && !library && !cac && route !== '/gov/zhengce/zuixin')) process.exit(1);
const handler = cac ? 'gov-cac-CUZY1jxm.mjs' : news ? 'gov-news-BtO-rGaA.mjs' : 'gov-zhengce-DHk8oRuq.mjs';
const query = news || library || cac ? 'sorted=false' : 'sorted=false&limit=3';
// Allow for serial reads and the parent's six-reads-per-minute ceiling.
const timeout = cac ? 660000 : news ? 420000 : 150000;
const deadline = setTimeout(() => process.exit(1), timeout + 30000);
process.stdin.once('end', () => process.exit(1));
async function send(message) {
  await new Promise((resolve, reject) => output(JSON.stringify(message) + '\n',
    error => error ? reject(error) : resolve()));
}
async function receive() {
  const { value, done } = await input.next();
  if (done || value.length > 4 * Math.ceil(limit / 3)) throw new Error('missing response');
  return value;
}

// The handlers load articles concurrently. Never let a second request
// reach the pipe before the previous one succeeded.
let tail = Promise.resolve();
globalThis.readPublisher = (get, kind) => {
  tail = tail.then(async () => {
    if (typeof get !== 'string' || get.length > 2048) throw new Error('invalid request');
    await send({ get, kind });
    const data = Buffer.from(await receive(), 'base64');
    if (data.length > limit) throw new Error('response too large');
    const text = new TextDecoder('utf-8', { fatal: true }).decode(data);
    if (cac && get === 'https://www.cac.gov.cn/index.htm') {
      const { load } = await import('cheerio');
      const $ = load(text);
      const channels = new Set();
      for (const anchor of $('a').toArray()) {
        if ($(anchor).text().trim() !== '网信发布') continue;
        const href = $(anchor).attr('href') || '';
        const match = /^(?:https?:)?\/\/www\.cac\.gov\.cn(\/wxzw\/wxfb\/A[0-9]+index_1\.htm)$/.exec(href);
        channels.add(match ? 'https://www.cac.gov.cn' + match[1] : null);
      }
      await send({ get: channels.size === 1 ? [...channels] : [], kind: 'cac_channels' });
      if (await receive() !== Buffer.from('approved').toString('base64')) throw new Error('channel refused');
    }
    if (cac && get === 'https://www.cac.gov.cn/wxzw/wxfb/A093702index_1.htm') {
      // Use the image's own parser and the handler's complete selector. Never
      // remove entries or hand the column to Promise.all before approval.
      const { load } = await import('cheerio');
      const $ = load(text);
      const rows = $('div#loadingInfoPage li').toArray();
      const links = $('head title').length === 1 && $('head title').text().includes('网信发布')
        && $('div#loadingInfoPage').length === 1
        && rows.length <= 30 ? rows.map(row => {
          const anchors = $(row).find('a');
          const href = anchors.attr('href');
          return anchors.length === 1 && href && href.length <= 2048 ? href : null;
        }) : [];
      await send({ get: links, kind: 'cac_links' });
      if (await receive() !== Buffer.from('approved').toString('base64')) throw new Error('column refused');
    }
    // The parent has already checked the media type, charset and bytes.
    if (kind === 'library') return { headers: new Headers({ 'content-type': 'text/html; charset=utf-8' }), _data: text };
    return kind === 'json' ? JSON.parse(text) : { data: text };
  });
  return tail;
};
const modules = new Map([['./got-BQQP4KR4.mjs', 'html'], ['./ofetch-BqCpylTu.mjs', 'json']]);
registerHooks({
  resolve(specifier, context, next) {
    if (library && context.parentURL === 'file:///app/dist/common-config-DURzwWCR.mjs'
        && specifier === './ofetch-BqCpylTu.mjs') {
      const source = 'export function t() { throw new Error("second read denied"); }' +
        't.raw = url => globalThis.readPublisher(url, "library");';
      return { shortCircuit: true, url: 'data:text/javascript,' + encodeURIComponent(source) };
    }
    if (!library && context.parentURL === 'file:///app/dist/' + handler && modules.has(specifier)
        && (!cac || specifier === './got-BQQP4KR4.mjs')) {
      const source = 'export const t = url => globalThis.readPublisher(url, "' + modules.get(specifier) + '")';
      return { shortCircuit: true, url: 'data:text/javascript,' + encodeURIComponent(source) };
    }
    return next(specifier, context);
  },
});

try {
  const { default: server } = await import('./dist/index.mjs');
  if (!server.listening) await once(server, 'listening');
  await send({ ready: true });
  if (await receive() !== 'start') throw new Error('missing start');
  const response = await fetch('http://127.0.0.1:18081' + route + '?' + query,
    { redirect: 'manual', signal: AbortSignal.timeout(timeout) });
  const chunks = [];
  let size = 0;
  for await (const chunk of response.body) {
    if ((size += chunk.length) > limit) throw new Error('feed too large');
    chunks.push(chunk);
  }
  await send({ status: response.status, feed: Buffer.concat(chunks).toString('base64') });
  clearTimeout(deadline);
  process.exit(0);
} catch {
  process.exit(1);
}
