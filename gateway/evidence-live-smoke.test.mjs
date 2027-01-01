import test from 'node:test';
import assert from 'node:assert/strict';
import { runEvidenceSmoke } from './evidence-live-smoke.mjs';
import { runCandidateReads } from './search-quality-probe.mjs';

const envelope = value => ({ content: [{ type: 'text', text: JSON.stringify(value) }] });
const results = Array.from({ length: 11 }, (_, i) => ({ url: 'https://example.org/' + i }));

test('one partial search ends the smoke even with usable results', async () => {
  let calls = 0;
  await assert.rejects(runEvidenceSmoke({ async callTool({ arguments: { query } }) {
    calls++;
    return envelope({ query, results, unresponsive_engines: [['example', 'timeout']] });
  } }), /Search stopped at call 1: timeout/);
  assert.equal(calls, 1);
});

test('a failed read ends both evaluation paths even with a structured response', async () => {
  let reads = 0;
  await assert.rejects(runEvidenceSmoke({ async callTool({ name, arguments: args }) {
    if (name === 'web_search') return envelope({ query: args.query, results });
    reads++;
    assert.equal(args.render, 'never');
    return envelope({ http_status: 503 });
  } }), /Read stopped at call 1: 503/);
  assert.equal(reads, 1);
  const records = await runCandidateReads({ toRead: results, read: async () =>
    ({ record: { ok: false, raw: { http_status: 503 } } }) });
  assert.deepEqual(Object.keys(records), [results[0].url]);
});

test('healthy smoke retains zero-hit queries and ten unique evidence reads', async () => {
  let calls = 0;
  const report = await runEvidenceSmoke({ async callTool({ name, arguments: args }) {
    calls++;
    if (name === 'web_search') return envelope({ query: args.query, results: calls === 1 ? [] : results });
    return envelope({ url: args.url, markdown: 'body', retrieved_at: new Date().toISOString(),
      source: { url: args.url, host: 'example.org' },
      temporal_evidence: [{ kind: 'retrieved_at', source: 'gateway.clock' }] });
  } });
  assert.equal(report.summary.searches_with_zero_results, 1);
  assert.equal(new Set(report.reads.map(row => row.url)).size, 10);
  assert.equal(calls, 15);
});
