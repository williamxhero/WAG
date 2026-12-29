// Run with --network none in the pinned RSSHub image. Only the policy
// handler gets an upstream reader. The parent owns all publisher connections.
import { once } from 'node:events';
import { registerHooks } from 'node:module';
import { createInterface } from 'node:readline';

const output = process.stdout.write.bind(process.stdout);
// RSSHub also logs to stdout. Keep logs and response content out of the protocol.
process.stdout.write = () => true;
const input = createInterface({ input: process.stdin, crlfDelay: Infinity, terminal: false })[Symbol.asyncIterator]();
const limit = 1048576;
const deadline = setTimeout(() => process.exit(1), 180000);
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

// The handler uses Promise.all for articles. Never let a second request
// reach the pipe before the previous one succeeded.
let tail = Promise.resolve();
globalThis.readPublisher = (get, kind) => {
  tail = tail.then(async () => {
    if (typeof get !== 'string' || get.length > 2048) throw new Error('invalid request');
    await send({ get, kind });
    const data = Buffer.from(await receive(), 'base64');
    if (data.length > limit) throw new Error('response too large');
    const text = new TextDecoder('utf-8', { fatal: true }).decode(data);
    return kind === 'json' ? JSON.parse(text) : { data: text };
  });
  return tail;
};
const modules = new Map([['./got-BQQP4KR4.mjs', 'html'], ['./ofetch-BqCpylTu.mjs', 'json']]);
registerHooks({
  resolve(specifier, context, next) {
    if (context.parentURL === 'file:///app/dist/gov-zhengce-DHk8oRuq.mjs' && modules.has(specifier)) {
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
  const response = await fetch('http://127.0.0.1:18081/gov/zhengce/zuixin?sorted=false&limit=3',
    { redirect: 'manual', signal: AbortSignal.timeout(150000) });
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
