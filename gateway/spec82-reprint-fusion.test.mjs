import assert from 'node:assert/strict';
import test from 'node:test';
import { extractPageEvidence } from './evidence-metadata.mjs';
import { resolveNewsWindow } from './news-verified.mjs';
import { JSDOM } from 'jsdom';
import { publisherFingerprint, publisherReprints, reprintRankFusion } from './spec82-reprint-fusion.mjs';

const now = '2026-10-13T04:00:00.000Z';
const window = resolveNewsWindow({ now });
const title = '城市轨道交通建设计划正式发布';
const body = '市交通部门公布城际铁路项目的首轮站点安排，建设范围包括老城与新区之间的通勤走廊。项目说明同时列出了施工阶段、换乘方案以及后续公开征求意见的时间。';

test('publisher fingerprints require an article and distinguish stories behind shared boilerplate', () => {
  function fingerprint(html) {
    const dom = new JSDOM(html);
    try { return publisherFingerprint(dom.window.document); }
    finally { dom.window.close(); }
  }
  const intro = '每日新闻共同导语'.repeat(600);
  const story = value => '<article><h1>' + title + '</h1><p>' + intro + value + '</p></article>';
  const first = story(body.repeat(90));
  const other = story('本市昨日举行青年艺术展览活动，水彩、油画以及雕塑作品均由当地美术学院学生创作，展览将持续至下月中旬。'.repeat(100));
  const copy = first.replace('<p>', '<aside>另一栏目</aside><p>');
  assert.equal(fingerprint(first + other), null);
  assert.equal(fingerprint('<article><h1>' + title + '</h1><nav>' + body + '</nav></article>'), null);
  assert.equal(fingerprint('<h1>' + title + '</h1><p>' + body + '</p>'), null);
  const stored = JSON.parse(JSON.stringify([fingerprint(first), fingerprint(other), fingerprint(copy)]));
  assert.deepEqual(publisherReprints(new Map([['a', stored[0]], ['b', stored[1]], ['c', stored[2]]])), [['a', 'c']]);
});

function article(url, date, fields = {}) {
  const html = date ? `<meta name="pubdate" content="${date}">` : '';
  return {
    url, title, body,
    pageEvidence: extractPageEvidence(html, url, {}, now, { chinesePublicationDates: true }),
    ...fields,
  };
}

function source(source, publisher, tier, ...results) {
  return { source, publisher, tier, results };
}

test('a later query cannot validate a scheduled release or use it as a date witness', () => {
  const later = resolveNewsWindow({ now: '2026-10-13T08:00:00Z' });
  const scheduled = article('https://old.test/item', '2026-10-13T05:00:00Z');
  const list = [source('old', 'archive', 'T1', scheduled)];
  assert.deepEqual(reprintRankFusion(list, later, { strict: true }), []);
  const undated = article('https://copy.test/item', null);
  const witnesses = [{ source: 'old', publisher: 'archive', tier: 'T1', result: scheduled }];
  assert.deepEqual(reprintRankFusion([source('copy', 'other', 'T2', undated)], later, { strict: true, witnesses }), []);
  for (const stamp of [undefined, 'invalid', '2026-10-13T05:00:00']) {
    scheduled.pageEvidence.retrieved_at = stamp;
    assert.deepEqual(reprintRankFusion(list, later, { strict: true }), []);
  }
});

test('civil publication days use the capture day in Kuala Lumpur and keep day precision', () => {
  const day = article('https://source.test/item', '2026-10-14');
  const list = [source('one', 'source', 'T1', day)];
  const calendar = resolveNewsWindow({ now: '2026-10-13T17:00:00Z', window: 'calendar_today' });
  day.pageEvidence.retrieved_at = '2026-10-13T15:59:59.999Z';
  assert.deepEqual(reprintRankFusion(list, calendar, { strict: true }), []);
  day.pageEvidence.retrieved_at = '2026-10-13T16:00:00Z';
  const [result] = reprintRankFusion(list, calendar, { strict: true });
  assert.equal(result.publication.precision, 'day');
  assert.equal(result.publication.published_at, null);
  assert.deepEqual(reprintRankFusion(list, resolveNewsWindow({ now: calendar.evaluated_at }), { strict: true }), []);
});

test('groups matched headlines and bodies, preserves ranks, and credits each registered publisher once', () => {
  const origin = article('https://official.test/notice?utm_source=archive', '2026-10-13T00:00:00Z');
  const copy = article('https://news.test/reprint', '2026-10-13T01:00:00Z', { body: body + '附录。' });
  const independent = article('https://news.test/unrelated', '2026-10-13T02:00:00Z', {
    body: '高校研究团队发布电池材料研究结果。课题关注储能器件的循环寿命、表面结构和实验误差，工作报告同时回顾了不同实验室的复现过程。'
  });
  const sources = [
    source('official', 'city', 'T1', origin),
    source('archive', 'city', 'T1', article('https://official.test/notice#backup', '2026-10-13T00:00:00Z')),
    source('media', 'publisher', 'T3', independent, copy),
  ];
  const [cluster, other] = reprintRankFusion(sources, window, { strict: true });
  assert.equal(cluster.url, 'https://official.test/notice');
  assert.equal(cluster.representative_publisher, 'city');
  assert.equal(cluster.reprint_count, 1);
  assert.equal(cluster.score, 1.10 / 61 + 1 / 62);
  assert.deepEqual(cluster.contributors.map(({ publisher, rank }) => [publisher, rank]),
    [['city', 1], ['publisher', 2]]);
  assert.equal(cluster.members.find(member => member.url === cluster.url).contributions.length, 2);
  assert.equal(other.url, independent.url);
  assert.deepEqual(reprintRankFusion([...sources].reverse(), window, { strict: true }), [cluster, other]);
});

test('uses the earliest supported publisher date in the cluster and applies strict filtering before limit', () => {
  const old = article('https://news.test/old', '2026-10-10T03:00:00Z');
  const fresh = article('https://official.test/fresh-copy', '2026-10-13T03:00:00Z');
  const other = article('https://city.test/unrelated', '2026-10-13T02:00:00Z', {
    title: '高校公布新学年招生安排及注意事项',
  });
  const sources = [source('old', 'one', 'T1', old), source('copy', 'two', 'T2', fresh, other)];
  const [first] = reprintRankFusion(sources, window);
  assert.equal(first.url, old.url);
  assert.equal(first.status, 'out_of_window');
  assert.equal(first.publication.published_at, '2026-10-10T03:00:00.000Z');
  assert.deepEqual(reprintRankFusion(sources, window, { strict: true, limit: 1 }).map(row => row.url), [other.url]);
  const dayOnly = article(old.url, '2026-10-10');
  const daySources = [source('old', 'one', 'T1', dayOnly), sources[1]];
  const [dayCluster] = reprintRankFusion(daySources, window);
  assert.equal(dayCluster.publication.published_at, null);
  assert.equal(dayCluster.publication.published_on, '2026-10-10');
  assert.equal(dayCluster.status, 'unknown');
  assert.deepEqual(reprintRankFusion(daySources, window, { strict: true }).map(row => row.url), [other.url]);
});

test('accepts an alternate publisher headline only with a matching body', () => {
  const primary = '市政年度规划审议通过并进入执行阶段';
  const origin = article('https://official.test/original', '2026-10-13T00:00:00Z', { title: primary });
  const copy = article('https://news.test/reprint', '2026-10-13T01:00:00Z');
  const unrelated = article('https://news.test/unrelated', null, {
    title: '高校公布新学年招生安排及注意事项', cluster_title: title,
    body: '高校研究团队发布电池材料研究结果。课题关注储能器件的循环寿命、表面结构和实验误差。'
  });
  assert.equal(reprintRankFusion([source('origin', 'city', 'T1', origin),
    source('copy', 'media', 'T3', copy, unrelated)], window).length, 3);
  const results = reprintRankFusion([source('origin', 'city', 'T1', { ...origin, cluster_title: title }),
    source('copy', 'media', 'T3', copy, unrelated)], window);
  const cluster = results.find(row => row.url === origin.url);
  assert.deepEqual(cluster.members.map(row => row.url).sort(), [copy.url, origin.url]);
  assert.equal(cluster.members.find(row => row.url === origin.url).contributions[0].result.title, primary);
  assert.ok(results.some(row => row.url === unrelated.url && row.reprint_count === 0));
});

test('does not promote non-page claims, mismatched page identities, or brief snippets to reprint proof', () => {
  const outside = article('https://feed.test/claimed', null, {
    body: '短摘要', published_at: '2026-10-13T03:00:00Z',
  });
  const wrong = article('https://feed.test/mismatch', '2026-10-13T03:00:00Z', {
    body: '短摘要', pageEvidence: article('https://other.test/actual', '2026-10-13T03:00:00Z').pageEvidence,
  });
  const input = [source('ordinary', 'one', 'T3', outside, wrong)];
  assert.equal(reprintRankFusion(input, window).length, 2);
  assert.deepEqual(reprintRankFusion(input, window, { strict: true }), []);
});

test('source tier changes ranking credit while leaving a lower tier eligible', () => {
  const low = article('https://a.test/aggregator', null, { body: '' });
  const official = article('https://z.test/official', null, { body: '' });
  const sources = [source('aggregator', 'one', 'T5', low), source('official', 'two', 'T1', official)];
  assert.deepEqual(reprintRankFusion(sources, window).map(row => row.url), [official.url, low.url]);
  assert.throws(() => reprintRankFusion([sources[0], source('duplicate', 'one', 'T1', official)], window),
    /multiple tiers/);
});

test('corpus rank resolves equal publisher ranks without counting witnesses', () => {
  const broad = article('https://a.test/overview', '2026-10-13T02:00:00Z', { body: '' });
  const precise = article('https://z.test/article', '2026-10-13T02:00:00Z');
  const sources = [source('broad', 'one', 'T3', broad), source('precise', 'two', 'T3', precise)];
  assert.equal(reprintRankFusion(sources, window)[0].url, broad.url);
  const ordered = reprintRankFusion(sources, window, { corpusOrder: [precise.url, broad.url] });
  assert.equal(ordered[0].url, precise.url);
  assert.equal(ordered[0].score, 2 / 61);
  assert.equal(ordered[0].contributors.length, 1);

  const original = article('https://official.test/old', '2026-10-12T03:00:00Z');
  const witnesses = [{ source: 'archive', publisher: 'three', tier: 'T3', result: original }];
  const [cluster] = reprintRankFusion([sources[1]], window, { corpusOrder: [original.url, precise.url], witnesses });
  assert.equal(cluster.url, original.url);
  assert.equal(cluster.score, 1 / 61 + 1 / 62);
  assert.equal(cluster.contributors.length, 1);
  assert.deepEqual(reprintRankFusion([sources[1]], window,
    { corpusOrder: [original.url, precise.url], witnesses, strict: true }), []);
});

test('strict replay reads witness bodies only for plausible titles and only once across groups', () => {
  const copy = article('https://news.test/reprint', '2026-10-13T03:00:00Z');
  const different = article('https://a.test/other', '2026-10-13T02:00:00Z', {
    title,
    body: '全国海洋生态环境监测数据近日正式公布，科研团队介绍了沿海湿地保护与生物多样性方面的新进展。',
  });
  const reads = [];
  function retained(name, fields) {
    const result = article(`https://archive.test/${name}`, '2026-10-12T01:00:00Z', fields);
    Object.defineProperty(result, 'body', { get() { reads.push(name); return body; } });
    return { source: 'archive', publisher: 'city', tier: 'T1', result };
  }
  const witnesses = [
    retained('unrelated', { title: '气象台发布沿海地区强降雨预警' }),
    // Both candidate groups pass the title check. The body misses the first
    // group and matches the second, so this also checks cross-group memoization.
    retained('original', { title }),
  ];
  const results = reprintRankFusion([source('news', 'media', 'T3', different, copy)], window,
    { strict: true, witnesses });
  assert.deepEqual(results.map(row => row.url), [different.url]);
  assert.deepEqual(reads, ['original']);
});

test('an earlier matching archive page still constrains strict dates when a later witness sorts first', () => {
  const alternate = '市政年度规划审议通过并进入执行阶段';
  const copy = article('https://news.test/reprint', '2026-10-13T03:00:00Z', { cluster_title: alternate });
  const ranked = [source('news', 'media', 'T2', copy)];
  const witnesses = [
    { source: 'new', publisher: 'city', tier: 'T1',
      result: article('https://a.test/new', '2026-10-13T01:00:00Z', { title: alternate }) },
    { source: 'old', publisher: 'archive', tier: 'T5',
      result: article('https://z.test/old', '2026-10-10T01:00:00Z') },
  ];
  for (const order of [witnesses, [...witnesses].reverse()]) {
    const [group] = reprintRankFusion(ranked, window, { witnesses: order });
    assert.equal(group.url, witnesses[1].result.url);
    assert.equal(group.status, 'out_of_window');
    assert.equal(group.reprint_count, 1);
    assert.deepEqual(group.contributors.map(item => item.publisher), ['media']);
    assert.deepEqual(reprintRankFusion(ranked, window, { strict: true, witnesses: order }), []);
  }
});

test('a matching witness can identify the original without adding rank credit or independent results', () => {
  const copy = article('https://news.test/reprint', '2026-10-13T03:00:00Z');
  const original = article('https://official.test/original', '2026-10-13T01:00:00Z');
  const unrelated = article('https://official.test/unrelated', '2026-10-13T01:00:00Z', { body: '' });
  const ranked = [source('news', 'news-publisher', 'T3', copy)];
  const witnesses = [
    { source: 'official', publisher: 'official-publisher', tier: 'T1', result: original },
    { source: 'official', publisher: 'official-publisher', tier: 'T1', result: unrelated },
  ];
  const results = reprintRankFusion(ranked, window, { strict: true, witnesses });
  assert.deepEqual(results.map(item => item.url), [original.url]);
  assert.equal(results[0].score, 1 / 61);
  assert.deepEqual(results[0].contributors.map(item => item.publisher), ['news-publisher']);
  assert.equal(results[0].members.find(item => item.url === original.url).witness.publisher, 'official-publisher');
});
