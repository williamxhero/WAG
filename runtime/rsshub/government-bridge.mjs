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
if (process.argv.length !== 2 || (!news && !library && route !== '/gov/zhengce/zuixin')) process.exit(1);
const handler = news ? 'gov-news-BtO-rGaA.mjs' : 'gov-zhengce-DHk8oRuq.mjs';
const query = news || library ? 'sorted=false' : 'sorted=false&limit=3';
// Twenty news articles may require three waits at six reads per minute.
const deadline = setTimeout(() => process.exit(1), news ? 450000 : 180000);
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
    if (!library && context.parentURL === 'file:///app/dist/' + handler && modules.has(specifier)) {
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
    { redirect: 'manual', signal: AbortSignal.timeout(news ? 420000 : 150000) });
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
