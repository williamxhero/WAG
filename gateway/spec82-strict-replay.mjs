// Private offline evaluator. Invoke only the local search path, never the HTTP server.
import { readFileSync } from 'node:fs';
import { createLocalIndex, localDayRequest } from './local-index.mjs';

try {
  if (process.argv.length !== 3) throw new Error();
  const local = createLocalIndex('spec82_page_only', process.argv[2]);
  const { queries } = JSON.parse(readFileSync(0, 'utf8'));
  const attempts = [];
  for (const { id, arguments: input, reference_clock } of queries) {
    const clock = Date.parse(reference_clock);
    if (!localDayRequest(input) || input.news_mode !== 'verified' || !Number.isFinite(clock)) throw new Error();
    const start = performance.now();
    const search = await local({ input, now: () => clock, signal: AbortSignal.timeout(15000) });
    const elapsed_ms = performance.now() - start;
    if (search.attempts !== 0 || search.provider_attempts.length !== 0 ||
        search.news_verification.source !== 'local_index' || search.news_verification.read_attempts !== 0 ||
        search.news_verification.evaluated_at !== new Date(clock).toISOString()) throw new Error();
    attempts.push({ id, arguments: input, elapsed_ms,
      response: { structuredContent: { query: input.query, ...search } } });
  }
  process.stdout.write(JSON.stringify(attempts));
} catch {
  process.stderr.write('Local strict replay failed. No external fallback.\n');
  process.exitCode = 1;
}
