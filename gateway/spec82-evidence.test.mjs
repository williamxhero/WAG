import assert from 'node:assert/strict';
import test from 'node:test';
import { extractPageEvidence, normalizeUrlForDedup } from './evidence-metadata.mjs';
import { mismatchedPageIdentity } from './spec82-page-identity.mjs';
import { evaluateSpec82Evidence, verifiedHostAudit } from './spec82-evidence.mjs';
import { evaluateResultEvidence, feedItemEvidence, resolveNewsWindow } from './news-verified.mjs';

// Explicitly synthetic HTML, not sampled publisher pages or a 200-page accuracy corpus.
const URL = 'https://synthetic.example/article';
const CLOCK = '2026-10-13T04:00:00.000Z';
const extract = html => extractPageEvidence(html, URL, {}, CLOCK, { chinesePublicationDates: true });

test('Jiemian Unix seconds require matching article headings and the visible local minute', () => {
  const url = 'https://www.jiemian.com/article/123.html';
  const instant = '2026-10-12T16:01:34.000Z';
  const seconds = String(Date.parse(instant) / 1000);
  const header = '<div class="article-header"><h1>文章标题</h1></div><div class="article-info">';
  const end = '<span class="hit"></span></p></div>';
  const epoch = header + `<p><span data-article-publish-time="${seconds}"></span>` + end;
  const visible = header + '<p class="info-s"><span>2026/10/13 00:01</span>' + end;
  const html = epoch + visible;
  const today = resolveNewsWindow({ now: CLOCK, window: 'calendar_today' });
  const read = (body, target = url) => extractPageEvidence(body, target, {}, CLOCK, { chinesePublicationDates: true });
  const proof = evaluateSpec82Evidence(read(html), today);
  assert.equal(proof.status, 'verified');
  assert.equal(proof.evidence_level, 'E2');
  assert.equal(proof.published_at, instant);
  // Instants store the UTC day, but calendar_today is evaluated in Shanghai.
  assert.equal(proof.published_on, '2026-10-12');
  assert.equal(proof.diagnostics[0].original, seconds);
  for (const field of ['', epoch + epoch, epoch.replace(seconds, seconds + '000'), epoch.replace(seconds, 'invalid'),
    epoch.replace('文章标题', '其他文章'), epoch.replace(seconds, String(Number(seconds) + 60)),
    `<aside>${epoch}</aside>`, `<div hidden>${epoch}</div>`, `<div class="recommended">${epoch}</div>`]) {
    const result = evaluateSpec82Evidence(read(field + visible), today);
    assert.equal(result.precision, 'unknown-timezone');
    assert.equal(result.published_at, null);
  }
  assert.equal(read(html + visible).published_at, null);
  for (const target of [URL, url.replace('123', 'abc'), url.replace('https:', 'http:')]) {
    assert.equal(read(html, target).published_at, null);
  }
  assert.equal(extractPageEvidence(html, url, {}, CLOCK).published_at, null);
  const meta = '<meta property="article:published_time" content="2026-10-13T02:00:00Z">';
  assert.equal(evaluateSpec82Evidence(read(meta + html), today).reason, 'conflicting_evidence');
  const future = html.replace(seconds, String(Number(seconds) + 43200)).replace('00:01', '12:01');
  assert.equal(evaluateSpec82Evidence(read(future), today).status, 'unknown');
});

test('a single Jiemian bulletin binds its Unix field to both article controls, heading and body', () => {
  const url = 'https://www.jiemian.com/article/123.html';
  const instant = '2026-10-12T16:01:34.000Z';
  const seconds = String(Date.parse(instant) / 1000);
  const field = `<span class="date" data-article-publish-time="${seconds}"></span>`;
  const title = '<title>测试快讯|界面新闻 · 快讯</title>';
  const markup = '<div class="article-view"><div class="article-header"><h1>测试快讯</h1></div>' +
    '<div class="article-info"><p class="info-s">' + field + '<span class="hit"></span></p></div>' +
    '<div class="article-main"><div class="article-content"><p>测试正文</p></div></div>' +
    '<div class="navbar-container"><div class="article-opt"><div class="opt-praise" data-id="123"></div>' +
    '<div class="opt-collect" data-id="123"></div></div></div></div>';
  const html = title + markup;
  const read = (body, target = url) => extractPageEvidence(body, target, {}, CLOCK, { chinesePublicationDates: true });
  const window = resolveNewsWindow({ now: CLOCK, window: 'rolling_24h' });
  const proof = evaluateSpec82Evidence(read(html), window);
  assert.equal(proof.status, 'verified');
  assert.equal(proof.evidence_level, 'E2');
  assert.equal(proof.published_at, instant);
  assert.equal(proof.diagnostics[0].original, seconds);
  assert.equal(extractPageEvidence(html, url, {}, CLOCK).published_at, null);
  for (const part of ['article-header', 'article-info', 'article-main', 'article-content', 'navbar-container', 'article-opt']) {
    const duplicate = `<div class="${part}"></div>`;
    assert.equal(read(html.replace('<div class="article-header">', duplicate + '<div class="article-header">')).published_at, null);
  }
  for (const body of [html + field, html + markup, html + '<h1>其他</h1>', html + title,
    title + '<aside>' + markup + '</aside>', title + '<div class="related">' + markup + '</div>',
    title.replace('测试快讯', '\uFFFC') + markup.replace('测试快讯', '<i hidden>测试快讯</i>'),
    html.replace('测试正文', '<span hidden>测试正文</span>'), html.replace('class="hit"', 'class="other"'),
    html.replace('<div class="article-main">', '<section></section><div class="article-main">'),
    html.replace('<div class="article-main">', '<div class="article-main"></div><div>'),
    html.replace('article-info', 'recommended'), html.replace('article-view', 'article-list'),
    html.replace('article-content', 'comment'), html.replace('测试正文', ''),
    html.replace('opt-praise', 'other'), html.replace('opt-collect', 'other'),
    html.replace('data-id="123"', 'data-id="456"'), html.replace('opt-collect" data-id="123', 'opt-collect" data-id="456'),
    html.replace('界面新闻 · 快讯', '界面新闻'), html.replace('<h1>测试快讯', '<h1>其他标题'),
    html.replace(seconds, seconds + '000'), html.replace(seconds, 'invalid'), html.replace('info-s', 'other'),
    html.replace(field, field.replace('</span>', '2026/10/12 12:00</span>')),
    html.replace(field, field.replace('<span', '<span hidden'))]) {
    assert.equal(read(body).published_at, null);
  }
  for (const target of [URL, url.replace('123', '456'), url.replace('www.', ''), url.replace('https:', 'http:'),
    url.replace('123', 'abc'), url + '?article=123', url + '#other']) assert.equal(read(html, target).published_at, null);
  const conflict = '<meta property="article:published_time" content="2026-10-13T02:00:00Z">';
  assert.equal(evaluateSpec82Evidence(read(conflict + html), window).reason, 'conflicting_evidence');
  const future = html.replace(seconds, String(Number(seconds) + 43200));
  assert.equal(evaluateSpec82Evidence(read(future), window).status, 'unknown');
});

test('policy first publication clocks check the page without borrowing a feed timezone', () => {
  const url = 'https://www.gov.cn/zhengce/content/202610/content_123.htm';
  const read = (html, target = url) => extractPageEvidence(html, target, {}, CLOCK, { chinesePublicationDates: true });
  const meta = '<meta name="firstpublishedtime" content="2026-10-13-09:00:00">';
  const day = '<div class="abstract mxxgkabstract"><h2>发布日期：</h2><p>2026年10月13日</p></div>';
  const instant = '<meta property="article:published_time" content="2026-10-13T09:00:00+08:00">';
  const today = resolveNewsWindow({ now: CLOCK, window: 'calendar_today' });
  const rolling = resolveNewsWindow({ now: CLOCK, window: 'rolling_24h' });
  const proof = evaluateSpec82Evidence(read(meta), today, {
    auxiliary: [{ source: 'feed.pubDate', precision: 'instant', value: '2026-10-13T01:00:00Z' }],
  });
  assert.equal(proof.status, 'unknown');
  assert.equal(proof.precision, 'unknown-timezone');
  assert.equal(proof.published_at, null);
  assert.equal(proof.diagnostics[0].original, '2026-10-13-09:00:00');
  assert.equal(evaluateSpec82Evidence(read(meta + day), today).status, 'verified');
  assert.equal(evaluateSpec82Evidence(read(meta + day), rolling).status, 'unknown');
  assert.equal(evaluateSpec82Evidence(read(meta + instant), rolling).published_at, '2026-10-13T01:00:00.000Z');
  for (const other of [meta.replace('09:', '08:'), day.replace('13日', '12日'), instant.replace('09:', '10:')]) {
    assert.equal(evaluateSpec82Evidence(read(meta + other), today).reason, 'conflicting_evidence');
  }
  for (const html of [meta.replace('09:', '24:'), meta.replace('-13-', '-32-'), '<body>' + meta,
    meta.replace('firstpublishedtime', 'lastmodifiedtime')]) assert.equal(read(html).published_on, null);
  for (const target of [URL, url.replace('https:', 'http:'), url.replace('gov.cn', 'gov.cn.example'), url.replace('content_123.htm', '')]) {
    assert.equal(read(meta, target).published_on, null);
  }
  assert.equal(extractPageEvidence(meta, url, {}, CLOCK).published_on, null);
});

test('government news head metadata retains civil time on numbered article pages', () => {
  const today = resolveNewsWindow({ now: CLOCK, window: 'calendar_today' });
  const rolling = resolveNewsWindow({ now: CLOCK, window: 'rolling_24h' });
  const read = (url, html) => extractPageEvidence(html, url, {}, CLOCK, { chinesePublicationDates: true });
  const meta = '<meta name="firstpublishedtime" content="2026-10-13-09:00:00">';
  const auxiliary = [{ source: 'feed.pubDate', precision: 'instant', value: '2026-10-13T01:00:00Z' }];
  for (const path of ['yaowen/liebiao', 'lianbo/bumen', 'lianbo/difang']) {
    const url = 'https://www.gov.cn/' + path + '/202610/content_123.htm';
    for (const html of [meta, meta.replace('-09:', ' 09:')]) {
      for (const window of [today, rolling]) {
        const proof = evaluateSpec82Evidence(read(url, html), window, { auxiliary });
        assert.equal(proof.evidence_level, 'E1');
        assert.equal(proof.status, 'unknown');
        assert.equal(proof.precision, 'unknown-timezone');
        assert.equal(proof.published_at, null);
        assert.equal(proof.published_on, '2026-10-13');
      }
    }
    for (const html of ['<body>' + meta, meta.replace('firstpublishedtime', 'lastmodifiedtime'),
      meta.replace('-09:', '-24:'), meta.replace('10-13', '09-31')]) assert.equal(read(url, html).published_on, null);
    for (const wrong of [url.replace('https:', 'http:'), url.replace('www.', 'sub.'), url.replace('gov.cn', 'gov.cn.example'),
      url.replace(path, 'other'), url.replace('202610', '202600'), url.replace('content_123', 'index')]) {
      assert.equal(read(wrong, meta).published_on, null);
    }
    assert.equal(extractPageEvidence(meta, url, {}, CLOCK).published_on, null);
  }
  const url = 'https://www.gov.cn/yaowen/liebiao/202610/content_123.htm';
  const byline = '<div class="article oneColumn"><div class="pages-date">2026-10-13 09:00 <span>来源：测试</span></div></div>';
  const proof = evaluateSpec82Evidence(read(url, meta + byline), rolling);
  assert.equal(proof.conflict_count, 0);
  assert.equal(proof.status, 'unknown');
  assert.deepEqual(proof.diagnostics.filter(item => item.kind === 'published_at').map(item => item.evidence_level), ['E2', 'E1']);
  assert.equal(proof.diagnostics[1].original, '2026-10-13-09:00:00');
  for (const changed of [meta.replace('09:', '08:'), meta.replace('00:00', '00:35'), meta.replace('10-13', '10-12')]) {
    assert.equal(evaluateSpec82Evidence(read(url, changed + byline), today).reason, 'conflicting_evidence');
  }
});

test('WeChat publication byline is scoped to the article header and retains its actual precision', () => {
  const url = 'https://mp.weixin.qq.com/s/Abc_def-12345678901234';
  const html = stamp => `<div id="js_article"><div id="img-content">
    <h1 id="activity-name">今日发布</h1>
    <div id="meta_content"><em id="publish_time">${stamp}</em></div>
    <div id="js_content">正文</div></div></div>`;
  const read = (content, target = url) => extractPageEvidence(content, target, {}, CLOCK, { chinesePublicationDates: true });
  const today = resolveNewsWindow({ now: CLOCK, window: 'calendar_today' });
  const rolling = resolveNewsWindow({ now: CLOCK, window: 'rolling_24h' });
  const page = read(html('2026年10月13日'));
  const proof = evaluateSpec82Evidence(page, today);
  assert.equal(proof.status, 'verified');
  assert.equal(proof.evidence_level, 'E2');
  assert.equal(proof.published_on, '2026-10-13');
  assert.equal(proof.published_at, null);
  assert.equal(evaluateSpec82Evidence(page, rolling).status, 'unknown');
  const local = read(html('2026-10-13 10:00'));
  assert.equal(local.precision, 'unknown-timezone');
  assert.equal(evaluateSpec82Evidence(local, today).status, 'unknown');
  const zoned = read(html('2026-10-13 10:00+08:00'));
  assert.equal(evaluateSpec82Evidence(zoned, rolling).published_at, '2026-10-13T02:00:00.000Z');
  const conflict = read('<meta name="pubdate" content="2026-10-12">' + html('2026-10-13'));
  assert.equal(evaluateSpec82Evidence(conflict, today).reason, 'conflicting_evidence');
  assert.equal(extractPageEvidence(html('2026-10-13'), url, {}, CLOCK).published_on, null);
  for (const target of [url.replace('qq.com', 'qq.com.example'), url.replace('/s/', '/profile/'), url.replace('https:', 'http:')]) {
    assert.equal(read(html('2026-10-13'), target).published_on, null);
  }
  for (const content of [html('昨天'), html('2026-02-30'), html('2026-10-13 修改于'),
    html('').concat('<script>var ct = "1791856800";</script>'),
    html('2026-10-13').replace('正文', ''),
    html('2026-10-13').replace('正文', '<span hidden>无正文</span>'),
    html('2026-10-13').replace('今日发布', '<script>title()</script>'),
    html('2026-10-13').replace('今日发布', ''),
    html('2026-10-13').replace('</em>', '</em><em id="publish_time">2026-10-12</em>'),
    html('2026-10-13').replace('meta_content', 'comments'),
    html('2026-10-13').replace('id="publish_time"', 'hidden id="publish_time"'),
    html('2026-10-13').replace('id="meta_content"', 'style="display: none" id="meta_content"'),
    html('2026-10-13').replace('activity-name', 'unrelated'),
    html('2026-10-13').replace('js_article', 'js_content')]) {
    assert.equal(read(content).published_on, null, content);
  }
});

test('monthly verified hosts require the actual publication selector and its evidence level', () => {
  const dates = { precision: 'day', published_at: null, published_on: '2026-10-13' };
  const results = [
    ['article', 'html.jsonld[1].datePublished', 'E1'],
    ['label', 'html.chinese.publication_label', 'E2'],
    ['created', 'html.jsonld[1].dateCreated', 'E1'],
    ['updated', 'html.meta[property="article:modified_time"]', 'E1'],
    ['wrong', 'html.chinese.publication_label', 'E1'],
  ].map(([host, source, level]) => {
    const url = `https://${host}.example.org/story`;
    return { ...dates, url, state: 'verified', policy: 'spec82_page_only', date_level: level,
      spec82_evidence: { ...dates, status: 'verified', evidence_level: level, source, evidence_url: url, conflict_count: 0 } };
  });
  assert.deepEqual(verifiedHostAudit({ evidence_policy: 'spec82_page_only', results }, Date.parse(CLOCK)),
    { verified_sources: { month: '2026-10', hosts: ['article.example.org', 'label.example.org'] } });
});

test('publisher audit excludes contradictory diagnostics and limits URL normalization to indexed hits', () => {
  const url = 'https://news.example.org/story';
  const dates = { published_on: '2026-10-13', published_at: null, precision: 'day' };
  const proof = { ...dates, status: 'verified', source: 'html.meta[name="pubdate"]',
    evidence_level: 'E1', evidence_url: url, conflict_count: 0, conflicts: [] };
  const news = { ...proof, source_kind: 'page_publisher', verified_eligible: true };
  const row = { ...dates, url, state: 'verified', policy: 'spec82_page_only', date_level: 'E1',
    source: { url }, spec82_evidence: proof, news_evidence: news };
  const audit = overrides => verifiedHostAudit({ evidence_policy: row.policy,
    results: [{ ...row, ...overrides }] }, Date.parse(CLOCK)).verified_sources.hosts;
  assert.deepEqual(audit({}), ['news.example.org']);
  const withDates = fields => audit({ ...fields, spec82_evidence: { ...proof, ...fields },
    news_evidence: { ...news, ...fields } });
  assert.deepEqual(withDates({ published_on: '2026-02-29' }), []);
  assert.deepEqual(withDates({ published_at: '2026-10-13T01:00:00Z' }), []);
  const instant = { precision: 'instant', published_at: '2026-10-13T01:00:00+08:00' };
  assert.deepEqual(withDates(instant), []);
  assert.deepEqual(withDates({ ...instant, published_on: '2026-10-12' }), ['news.example.org']);
  assert.deepEqual(withDates({ ...instant, published_at: '2026-10-13T01:00:00' }), []);
  for (const bad of [{ final_url: url + '/other' }, { source: { url: url + '/other' } },
    { time_range_status: 'outside' }, { spec82_evidence: { ...proof, reason: 'conflicting_evidence' } },
    { spec82_evidence: { ...proof, conflicts: [{}] } }, { news_evidence: { ...news, conflicts: null } },
    { news_evidence: { ...news, published_on: '2026-10-12' } }, { news_evidence: { ...news, verified_eligible: false } },
    { news_evidence: { ...news, evidence_url: url + '/other' } }]) assert.deepEqual(audit(bad), []);
  const original = url + '?utm_source=feed';
  const tracked = { spec82_evidence: { ...proof, evidence_url: original }, news_evidence: { ...news, evidence_url: original } };
  assert.deepEqual(audit(tracked), []);
  const indexed = (retrieved_at, fields = {}) => ({
    ...fields, engine: 'local_index', provider: 'local_index', retrieved_at,
    source: { url, search_engine: 'local_index' },
    spec82_evidence: { ...tracked.spec82_evidence, ...fields, checked_at: retrieved_at },
    news_evidence: { ...tracked.news_evidence, ...fields, checked_at: retrieved_at },
  });
  assert.deepEqual(audit(indexed('2026-10-12T16:00:00Z')), ['news.example.org']);
  assert.deepEqual(audit(indexed('2026-10-12T15:59:59Z')), []);
  assert.deepEqual(audit(indexed(undefined)), []);
  assert.deepEqual(audit({ ...indexed(CLOCK), retrieved_at: '2026-10-13T05:00:00Z' }), []);
  const precise = { ...instant, published_on: '2026-10-12' };
  assert.deepEqual(audit(indexed('2026-10-12T17:00:00Z', precise)), ['news.example.org']);
  assert.deepEqual(audit(indexed('2026-10-12T16:59:59Z', precise)), []);
});

test('a published day can coexist with one same-day unzoned time without proving an instant', () => {
  const day = '<meta name="publishdate" content="2026-10-13">';
  const wallTime = '<meta name="pubdate" content="2026-10-13 10:48">';
  const today = resolveNewsWindow({ now: CLOCK, window: 'calendar_today' });
  const rolling = resolveNewsWindow({ now: CLOCK, window: 'rolling_24h' });
  const page = extract(day + wallTime);
  assert.equal(page.publication_candidates.length, 2);
  const result = evaluateSpec82Evidence(page, today);
  assert.equal(result.status, 'verified');
  assert.equal(result.precision, 'day');
  assert.equal(result.published_at, null);
  assert.equal(result.conflict_count, 0);
  const byline = extractPageEvidence(wallTime + '<p class="article_time">发布时间：2026/10/13 来源：测试来源</p>',
    'https://www.ndrc.gov.cn/xwdt/wszb/example/', {}, CLOCK, { chinesePublicationDates: true });
  for (const sample of [page, extract(wallTime + day), byline]) {
    const calendar = evaluateSpec82Evidence(sample, today);
    const recent = evaluateSpec82Evidence(sample, rolling);
    assert.equal(recent.status, 'unknown');
    assert.equal(recent.precision, 'day');
    assert.equal(recent.published_on, '2026-10-13');
    assert.equal(recent.published_at, null);
    assert.equal(recent.source, calendar.source);
    assert.equal(recent.evidence_level, calendar.evidence_level);
    assert.ok(recent.diagnostics.some(record => record.precision === 'unknown-timezone'));
  }
  assert.equal(evaluateSpec82Evidence(extract(wallTime), today).status, 'unknown');

  for (const other of ['2026-10-14 10:48', '2026-10-13 10:49']) {
    const html = day + wallTime + `<meta name="pubdate" content="${other}">`;
    const conflict = evaluateSpec82Evidence(extract(html), today);
    assert.equal(conflict.status, 'unknown');
    assert.equal(conflict.reason, 'conflicting_evidence');
    assert.equal(conflict.conflicts.at(-1).raw, other);
  }
  const legacy = extractPageEvidence(day + wallTime, URL, {}, CLOCK);
  assert.equal(legacy.published_on, '2026-10-13');
  assert.equal(legacy.publication_candidates, undefined);
});

test('publisher day corroborates a zoned instant using the written local date', () => {
  const day = '<meta name="publishdate" content="2026-10-13">';
  const article = raw => `<script type="application/ld+json">{"@type":"NewsArticle","datePublished":"${raw}"}</script>`;
  const raw = '2026-10-13T00:10:30+08:00';
  const today = resolveNewsWindow({ window: 'calendar_today', now: CLOCK });
  const rolling = resolveNewsWindow({ window: 'rolling_24h', now: CLOCK });
  const page = extract(day + article(raw));
  for (const window of [today, rolling]) {
    const result = evaluateSpec82Evidence(page, window);
    assert.equal(result.status, 'verified');
    assert.equal(result.published_at, '2026-10-12T16:10:30.000Z');
    assert.equal(result.precision, 'instant');
    assert.equal(result.conflict_count, 0);
  }
  assert.equal(evaluateSpec82Evidence(extract(day + article('2026-10-13T17:00:00+08:00')), today).status, 'unknown');
  for (const html of [
    day + article('2026-10-14T00:10:30+08:00'),
    day + article(raw) + article('2026-10-13T00:11:30+08:00'),
    day + article(raw) + '<meta name="pubdate" content="2026-10-13 00:11">',
  ]) {
    const result = evaluateSpec82Evidence(extract(html), today);
    assert.equal(result.status, 'unknown');
    assert.equal(result.reason, 'conflicting_evidence');
  }
  const withUrlConflict = evaluateSpec82Evidence(page, today, {
    auxiliary: [{ source: 'url.pattern', on: '2026-10-12', precision: 'day' }],
  });
  assert.equal(withUrlConflict.reason, 'conflicting_evidence');
});

test('official Hong Kong release dateline proves an instant only within the release template', () => {
  const url = 'https://www.info.gov.hk/gia/general/202610/13/P2026101300123.htm';
  const html = '<span id="pressrelease"><div class="mB15 f15">完</div>'
    + '<div class="mB15 f15">2026年10月13日（星期二）<br>香港時間9時15分</div></span>';
  const window = resolveNewsWindow({ window: 'rolling_24h', now: CLOCK });
  const evaluate = (text, address = url) => evaluateSpec82Evidence(
    extractPageEvidence(text, address, {}, CLOCK, { chinesePublicationDates: true }), window);
  assert.equal(evaluate(html).published_at, '2026-10-13T01:15:00.000Z');
  assert.equal(evaluate(html).status, 'verified');
  assert.equal(evaluate(html, URL).status, 'unknown');
  assert.equal(evaluate(html.replace('>完<', '>附件<')).status, 'unknown');
  assert.equal(evaluate(html.replace('香港時間', '發布時間')).status, 'unknown');
  assert.equal(evaluate(html.replace('9時15分', '25時15分')).status, 'unknown');
});

test('ScienceNet template placeholder requires independent article identity markers', () => {
  const url = 'https://news.sciencenet.cn/htmlnews/2026/10/123.shtm';
  const field = '<input id="myurl" name="myurl" type="hidden" value="123">';
  const discussion = '<a href="/html/comment.aspx?id=123">讨论</a>';
  const placeholder = '<meta property="og:url" content="[path]">';
  const same = (html, address = url) => !mismatchedPageIdentity(html, address, normalizeUrlForDedup);
  assert.equal(same(placeholder + field + discussion), true);
  for (const html of [
    placeholder + field,
    placeholder + discussion,
    placeholder + field.replace('123', '124') + discussion,
    placeholder + field + discussion.replace('123', '124'),
    placeholder + field + discussion + field,
    placeholder + field + discussion + '<link rel="canonical" href="/other">',
  ]) {
    assert.equal(same(html), false);
  }
  assert.equal(same(placeholder + field + discussion, url.replace('news.sciencenet.cn', 'example.org')), false);
});

test('the Census homepage alias requires the exact self-canonical root', () => {
  const root = 'https://www.census.gov/';
  const alternate = 'https://www.census.gov/content/census/en.html';
  const canonical = `<link rel="canonical" href="${root}">`;
  const social = `<meta property="og:url" content="${alternate}">`;
  const same = (html, address = root) => !mismatchedPageIdentity(html, address, normalizeUrlForDedup);
  assert.equal(same(canonical + social), true);
  assert.equal(same(social), false);
  assert.equal(same(canonical + social, alternate), false);
  assert.equal(same(canonical + social.replace('/en.html', '/other.html')), false);
  assert.equal(same(canonical + social + '<link rel="canonical" href="/other.html">'), false);
  assert.equal(same(canonical + social + '<meta property="og:url" content="https://other.example/">'), false);
  assert.equal(same(canonical + social + '<script type="application/ld+json">'
    + '{"@type":"NewsArticle","url":"/other.html","datePublished":"2026-10-13"}</script>'), false);
});

test('a Kubernetes translation requires matching article paths for text admission only', () => {
  const path = '/blog/2026/10/13/synthetic-project-update';
  const url = `https://kubernetes.io/zh-cn${path}/`;
  const original = `https://www.kubernetes.dev${path}`;
  const og = `<meta property="og:url" content="${url}">`;
  const canonical = `<link rel="canonical" href="${original}">`;
  const alternate = `<link rel="alternate" hreflang="en" href="https://kubernetes.io${path}/">`;
  const source = `<main><a href="${original}">原文</a><p>本文是作者批准的译文。</p></main>`;
  const page = (content, language = 'zh-cn') => `<html lang="${language}">${content}</html>`;
  const matches = (html, opt = { allowTranslatedCanonical: true }, address = url) =>
    !mismatchedPageIdentity(html, address, normalizeUrlForDedup, opt);
  assert.equal(matches(page(og + canonical + alternate + source)), true);
  assert.equal(matches(page(og + canonical + alternate + source), {}), false);
  for (const candidate of [
    page(canonical + alternate + source), page(og + canonical + source), page(og + canonical + alternate),
    page(og + canonical + alternate + source, 'en'),
    page(og + canonical.replace('/2026/', '/2025/') + alternate + source),
    page(og + canonical + alternate + source + '<link rel="canonical" href="/other">'),
    page(og + canonical + alternate + source + '<script type="application/ld+json">'
      + '{"@type":"Article","url":"/other","datePublished":"2026-10-13"}</script>'),
  ]) assert.equal(matches(candidate), false);
});

test('CSRC page generation metadata cannot replace a historical article date', () => {
  const url = 'https://www.csrc.gov.cn/csrc/c100028/c123456/content.shtml';
  const meta = '<meta name="PubDate" content="2026-10-13T03:00:00+08:00">';
  const generated = '<meta name="others" content="页面生成时间 2026-10-13T03:00:00+08:00">';
  const byline = '<div class="main"><div class="content"><div class="info"><p class="fl">日期：2021-12-10 来源：测试机构</p></div></div></div>';
  const window = resolveNewsWindow({ window: 'calendar_today', now: CLOCK });
  const evaluate = (html, articleUrl = url) => evaluateSpec82Evidence(extractPageEvidence(html, articleUrl, {}, CLOCK,
    { chinesePublicationDates: true }), window);
  const archived = evaluate(meta + generated + byline);
  assert.equal(archived.status, 'out_of_window');
  assert.equal(archived.published_on, '2021-12-10');
  assert.equal(archived.diagnostics.filter(record => record.evidence_level === 'E1').length, 0);
  assert.equal(evaluate(meta + generated).status, 'unknown');
  assert.equal(evaluate(meta + byline).reason, 'conflicting_evidence');
  assert.equal(evaluate(meta + generated.replace('03:00:00', '03:01:00') + byline).reason, 'conflicting_evidence');
  assert.equal(evaluate(meta + generated, url.replace('c100028', 'unsampled')).status, 'verified');
});

test('Beijing publisher metadata can bind an explicit instant across midnight', () => {
  const url = 'https://www.beijing.gov.cn/ywdt/gzdt/202610/t20261013_123.html';
  const meta = '<meta name="PubDate" content="2026-10-13 00:15">';
  const tagged = '<meta property="bytedance:published_time" content="2026-10-13T00:15:32+08:00">';
  const window = resolveNewsWindow({ window: 'calendar_today', now: CLOCK });
  const evaluate = (html, articleUrl = url) => evaluateSpec82Evidence(extractPageEvidence(html, articleUrl, {}, CLOCK,
    { chinesePublicationDates: true }), window);
  const result = evaluate(meta + tagged);
  assert.equal(result.status, 'verified');
  assert.equal(result.published_at, '2026-10-12T16:15:32.000Z');
  assert.equal(result.published_on, '2026-10-12');
  assert.equal(evaluate(meta + tagged + tagged).status, 'verified');
  assert.equal(evaluate(meta + tagged.replace('00:15:32', '00:16:32')).reason, 'conflicting_evidence');
  assert.equal(evaluate(meta + tagged + tagged.replace('00:15:32', '00:16:32')).reason, 'conflicting_evidence');
  assert.equal(evaluate(meta + tagged.replace('+08:00', '')).status, 'unknown');
  assert.equal(evaluate(meta + tagged.replace('published_time', 'updated_time')).status, 'unknown');
  assert.equal(evaluate(meta + tagged, URL).status, 'unknown');
});

test('publisher meta can use a year-first slash date without inventing a timezone', () => {
  const meta = raw => `<meta name="PubDate" content="${raw}">`;
  const today = resolveNewsWindow({ now: CLOCK, window: 'calendar_today' });
  const rolling = resolveNewsWindow({ now: CLOCK, window: 'rolling_24h' });
  const unzoned = evaluateSpec82Evidence(extract(meta('2026/10/13 10:48') + meta('2026-10-13 10:48')), today);
  assert.equal(unzoned.published_on, '2026-10-13');
  assert.equal(unzoned.published_at, null);
  assert.equal(unzoned.precision, 'unknown-timezone');
  assert.equal(unzoned.status, 'unknown');
  assert.equal(unzoned.conflict_count, 0);
  assert.equal(unzoned.diagnostics[0].raw, '2026/10/13 10:48');
  assert.equal(evaluateSpec82Evidence(extract(meta('2026/10/13')), today).status, 'verified');
  assert.equal(evaluateSpec82Evidence(extract(meta('2026/10/13')), rolling).status, 'unknown');
  assert.equal(evaluateSpec82Evidence(extract(meta('2026/10/13T03:30:00Z')), rolling).status, 'verified');
  for (const invalid of ['2026/02/30', '2026/10/13 24:00', '2026/10-13', '13/10/2026', '2026.10/13']) {
    assert.equal(extract(meta(invalid)).published_on, null, invalid);
  }
});

test('SPEC82 recognizes publication bylines on the observed publisher article paths', () => {
  const cases = [
    ['https://news.sciencenet.cn/htmlnews/2026/10/123.shtm',
      '<table id="content"><tr><td><div>来源：测试来源 发布时间：2026/10/13 9:26:14</div></td></tr></table>', 'unknown-timezone'],
    ['https://www.bjnews.com.cn/detail/1796436202129403.html',
      '<div class="employ-line"><div class="left-info"><span class="timer">2026-10-13 10:48</span></div></div>', 'unknown-timezone'],
    ['https://www.thecover.cn/news/I16nfEpA6I6H90qSdq8Jkw==',
      '<article class="main-article"><header><p class="props-of-title"><span>测试来源</span><span>2026-10-13 10:48</span></p></header></article>', 'unknown-timezone'],
    ['https://www.mof.gov.cn/zhengwuxinxi/caizhengxinwen/202610/t20261013_123.htm',
      '<div class="box_content"><div class="laiyuan"><p>发布日期：2026年10月13日</p></div></div>', 'day'],
    ['https://sc.mof.gov.cn/caizhengjiancha/202610/t20261013_123.htm',
      '<div class="box_content"><div class="conbottom"><div class="docreltime"><span>发布日期：2026年10月13日</span></div></div></div>', 'day'],
    ['https://www.gov.cn/yaowen/liebiao/202610/content_123.htm',
      '<div class="article oneColumn"><div class="pages-date">2026-10-13 10:48 来源：<span>测试来源</span><div>字号</div></div></div>', 'unknown-timezone'],
    ['https://www.gov.cn/zhengce/content/202610/content_123.htm',
      '<div class="abstract mxxgkabstract"><h2>成文日期：</h2><p>2026年10月11日</p><h2>发布日期：</h2><p>2026年10月13日</p></div>', 'day'],
    ['https://www.shanghai.gov.cn/nw31406/20261013/a1234567890000000000000000000000.html',
      '<div class="Article"><h2 id="ivs_title"><small id="ivs_date" class="Article-time">2026-10-13 <span>来源：测试来源</span></small></h2></div>', 'day'],
    ['https://www.ithome.com/0/655/926.htm',
      '<div class="content"><div class="info"><div class="l"><span id="pubtime_baidu">2026/10/13 9:26:14</span></div></div></div>', 'unknown-timezone'],
    ['https://www.tmtpost.com/1234567.html',
      '<div class="post_part_title"><div class="post_author_infor"><div class="post_author"><p class="time">2026.10.13 10:48</p></div></div></div>', 'unknown-timezone'],
    ['https://www.nbd.com.cn/articles/2026-10-13/123.html',
      '<div class="g-article-top"><h1>政策今天发布</h1><p class="u-time"><span class="time">2026-10-13 10:48:30</span></p></div>', 'unknown-timezone'],
    ['https://www.yicai.com/news/123.html',
      '<div class="m-text"><div class="title"><p class="f-cb"><em class="f-fl">2026-10-13 10:48:30</em></p></div></div>', 'unknown-timezone'],
    ['https://www.stcn.com/article/detail/123.html',
      '<div class="column-863"><div class="detail-info"><span>来源：测试来源 2026-10-13 A001版</span><span>2026-10-13 10:48</span></div></div>', 'unknown-timezone'],
    ['https://www.jiemian.com/article/123.html',
      '<div class="article-info"><p class="info-s"><span>2026/10/13 10:48</span><span class="hit"></span></p></div>', 'unknown-timezone'],
    ['https://www.cac.gov.cn/2026-10/13/c_123.htm',
      '<div class="main-title"><div class="info"><span id="pubtime">2026年10月13日 10:48</span></div></div>', 'unknown-timezone'],
    ['https://www.ndrc.gov.cn/xwdt/wszb/example/',
      '<p class="article_time">发布时间：2026/10/13 来源：测试来源</p>', 'day'],
    ['https://www.ndrc.gov.cn/xwdt/xwfb/202610/t20261013_123.html',
      '<div class="article_l"><div class="shezhi"><div class="time">发布时间：2026/10/13</div></div></div>', 'day'],
    ['https://news.cctv.com/2026/10/13/ARTIexample.shtml',
      '<div id="title_area"><div class="info">来源：测试来源 | 2026年10月13日 10:48:30</div></div>', 'unknown-timezone'],
    ['https://www.chinanews.com.cn/cj/2026/10-13/123.shtml',
      '<div class="content_maincontent_more"><div class="content_left_time">2026年10月13日 10:48 来源：<a>测试来源</a><div>发布日期：2026-10-14</div></div></div>', 'unknown-timezone'],
    ['https://www.cma.gov.cn/2011xwzx/2011xqxxw/2011xzytq/202610/t20261013_123.html',
      '<div class="con_detail_wzxx"><div class="con_detail_rqly"><span>发布时间：2026年10月13日</span></div></div>', 'day'],
    ['https://www.forestry.gov.cn/lyj/1/tpxw/20261013/123.html',
      '<div class="in_box"><div class="new_name"><p>2026-10-13 来源：测试来源</p></div></div>', 'day'],
    ['https://www.spb.gov.cn/gjyzj/c200007/202610/a1234567890000000000000000000000.shtml',
      '<div class="main"><div class="content"><div class="info"><p class="fl">日期：2026-10-13</p></div></div></div>', 'day'],
    ['https://wsjkw.hebei.gov.cn/mtbd/123.jhtml',
      '<div class="con-inf"><span class="fbsj2">发布时间：2026-10-13</span></div>', 'day'],
    ['https://www.lxs.gov.cn/lxs/szyw/bsyw/art/2026/art_fixture.html',
      '<div class="wzs_title"><p class="sjly"><span class="time">发布时间：2026-10-13</span></p></div>', 'day'],
    ['https://www.yizhou.gov.cn/xjhm/jryz/202610/fixture.shtml',
      '<div class="detail"><div class="inform"><div class="publishedTime">发布时间：2026-10-13</div></div></div>', 'day'],
    ['https://www.shcm.gov.cn/govxxgk/qczj/2026-10-13/fixture.html',
      '<div class="detail-top"><div class="detail-top-left"><p class="time">发布时间：<span>2026-10-13 10:48</span></p></div></div>', 'unknown-timezone'],
    ['https://www.yczf.gov.cn/xwdt/ycxw/202610/t20261013_123.shtml',
      '<div class="main-wrap"><h3><div class="mainwrap-time"><b>发布时间：</b><span>2026-10-13 20:10:54</span></div></h3></div>', 'unknown-timezone'],
  ];
  const today = resolveNewsWindow({ window: 'calendar_today', now: CLOCK });
  const options = { chinesePublicationDates: true };
  for (const [url, html, precision] of cases) {
    const page = extractPageEvidence(html, url, {}, CLOCK, options);
    assert.equal(page.published_on, '2026-10-13', url);
    assert.equal(page.precision, precision, url);
    assert.equal(page.published_at, null, url);
    const evaluated = evaluateSpec82Evidence(page, today);
    assert.equal(evaluated.evidence_level, 'E2', url);
    assert.equal(evaluated.status, precision === 'day' ? 'verified' : 'unknown', url);
    assert.equal(extractPageEvidence(html, url, {}, CLOCK).published_on, null, url);
    for (const wrongUrl of [URL, new globalThis.URL('/archive/index.html', url).href]) {
      assert.equal(extractPageEvidence(html, wrongUrl, {}, CLOCK, options).published_on, null, wrongUrl);
    }
    const sidebar = `<aside>${html}</aside>`;
    assert.equal(extractPageEvidence(sidebar, url, {}, CLOCK, options).published_on, null, url);
    const conflicting = `<meta name="pubdate" content="2026-10-14 10:55">${html}`;
    const conflict = evaluateSpec82Evidence(extractPageEvidence(conflicting, url, {}, CLOCK, options), today);
    assert.equal(conflict.status, 'unknown', url);
    assert.equal(conflict.reason, 'conflicting_evidence', url);
    assert.ok(conflict.conflicts.some(record => record.on === '2026-10-13'), url);
  }
});

test('calendar evidence can use an explicit matching day after an unzoned publisher time', () => {
  const today = resolveNewsWindow({ window: 'calendar_today', now: CLOCK });
  const rolling = resolveNewsWindow({ window: 'rolling_24h', now: CLOCK });
  const meta = '<meta name="pubdate" content="2026-10-13 10:48">';
  const page = extract(meta + '<article><p>发布时间：2026-10-13</p></article>');
  const result = evaluateSpec82Evidence(page, today);
  assert.equal(result.status, 'verified');
  assert.equal(result.evidence_level, 'E2');
  assert.equal(result.precision, 'day');
  assert.equal(result.published_at, null);
  assert.equal(result.diagnostics[0].precision, 'unknown-timezone');
  assert.equal(evaluateSpec82Evidence(page, rolling).status, 'unknown');

  const conflict = evaluateSpec82Evidence(extract(meta + '<article><p>发布时间：2026-10-14</p></article>'), today);
  assert.equal(conflict.status, 'unknown');
  assert.equal(conflict.reason, 'conflicting_evidence');
  assert.equal(evaluateSpec82Evidence(extract(meta + '<article><p>发布时间：2026/10/13/</p></article>'), today).status, 'unknown');
});

test('CAS article title byline proves a calendar day without assigning a timezone', () => {
  const url = 'https://www.cas.cn/syky/202610/t20261012_123.shtml';
  const today = resolveNewsWindow({ window: 'calendar_today', now: CLOCK });
  const rolling = resolveNewsWindow({ window: 'rolling_24h', now: CLOCK });
  const meta = '<meta name="PubDate" content="2026-10-13 08:10">';
  const byline = '<div class="center main m_main"><div class="xl"><h2 class="xl_title">测试标题</h2>'
    + '<h2 class="xl_title_sub"></h2><div class="xl_title2"><div class="fl_all">'
    + '<span><!--文章日期-->2026年10月13日<!--文章日期--></span><span>研究所</span></div></div></div></div>';
  const page = (html, address = url) => extractPageEvidence(meta + html, address, {}, CLOCK,
    { chinesePublicationDates: true });
  for (const path of ['syky', 'cg/zh']) {
    const published = page(byline, url.replace('/syky/', `/${path}/`));
    const result = evaluateSpec82Evidence(published, today);
    assert.equal(result.status, 'verified');
    assert.equal(result.evidence_level, 'E2');
    assert.equal(result.precision, 'day');
    assert.equal(result.published_on, '2026-10-13');
    assert.equal(result.published_at, null);
    assert.equal(evaluateSpec82Evidence(published, rolling).status, 'unknown');
  }
  for (const invalid of [page(byline, URL), page(byline, 'https://www.cas.cn/syky/'),
    page(byline.replace('class="xl_title_sub"', 'class="unrelated"')),
    page(byline.replace('<span><!--文章日期-->', '<span hidden><!--文章日期-->'))]) {
    assert.equal(evaluateSpec82Evidence(invalid, today).status, 'unknown');
  }
  const conflict = evaluateSpec82Evidence(page(byline.replace('10月13日', '10月12日')), today);
  assert.equal(conflict.status, 'unknown');
  assert.equal(conflict.reason, 'conflicting_evidence');
});

test('the NBS signed release day must precede the publisher signature in the article', () => {
  const url = 'https://www.stats.gov.cn/sj/zxfb/202610/t20261013_123.html';
  const meta = '<meta name="PubDate" content="2026/10/13 10:00">';
  const visible = '<div class="detail-content"><div class="detail-text-content"><div class="txt-content">'
    + '<div class="trs_editor_view"><div><p><span>（</span><span>2026</span>年10月13日）</p>'
    + '<p>国家统计局</p><p>调查期为2026年9月1日。</p></div></div></div></div></div>';
  const evaluate = (html, address = url, window = 'calendar_today') => evaluateSpec82Evidence(
    extractPageEvidence(meta + html, address, {}, CLOCK, { chinesePublicationDates: true }),
    resolveNewsWindow({ now: CLOCK, window }));
  const day = evaluate(visible);
  assert.deepEqual([day.status, day.precision, day.published_on, day.published_at], ['verified', 'day', '2026-10-13', null]);
  assert.equal(evaluate(visible, url, 'rolling_24h').status, 'unknown');
  assert.equal(evaluate(visible, URL).status, 'unknown');
  assert.equal(evaluate(visible.replace('<p>国家统计局</p>', '<p>统计年份</p>')).status, 'unknown');
  assert.equal(evaluate(visible.replace('<p><span>（', '<p>导语</p><p><span>（')).status, 'unknown');
  assert.equal(evaluate(visible.replace('13日', '14日')).reason, 'conflicting_evidence');
});

test('an NBS release header and matching PubDate corroborate only the civil publication day', () => {
  const url = 'https://www.stats.gov.cn/sj/zxfb/202610/t20261013_123.html';
  const meta = '<meta name="PubDate" content="2026/10/13 10:00">';
  const visible = '<div class="detail-content"><div class="detail-title"><h1>今日公报</h1>'
    + '<div class="detail-title-des"><h2><p>2026/10/13 10:00</p></h2>'
    + '<h2><p class="ft">Aa</p><p class="share">分享到：</p></h2></div></div></div>';
  const evaluate = (html, address = url, window = 'calendar_today', auxiliary = []) => evaluateSpec82Evidence(
    extractPageEvidence(html, address, {}, CLOCK, { chinesePublicationDates: true }),
    resolveNewsWindow({ now: CLOCK, window }), { auxiliary });
  const result = evaluate(meta + visible);
  assert.deepEqual([result.status, result.precision, result.published_on, result.published_at], ['verified', 'day', '2026-10-13', null]);
  assert.equal(result.diagnostics.find(row => row.precision === 'unknown-timezone').raw, '2026/10/13 10:00');
  assert.equal(evaluate(meta + visible, url, 'rolling_24h').status, 'unknown');
  assert.equal(evaluate(meta + visible, 'https://www.stats.gov.cn/other.html').status, 'unknown');
  assert.equal(evaluate(meta + visible.replace('10:00', '11:00')).status, 'unknown');
  assert.equal(evaluate(meta + visible.replace('<p>', '<p hidden>')).status, 'unknown');
  assert.equal(evaluate(visible).status, 'unknown');
  assert.equal(evaluate(meta + meta + visible).status, 'unknown');
  const disagreement = [{ source: 'url.pattern', precision: 'day', on: '2026-10-12' }];
  assert.equal(evaluate(meta + visible, url, 'calendar_today', disagreement).reason, 'conflicting_evidence');
});

test('NBS site management dates require matching header and metadata despite a later URL', () => {
  const address = 'https://www.stats.gov.cn/wzgl/202302/t20230217_123.html';
  const meta = '<meta name="PubDate" content="2022/09/02 17:13">';
  const header = '<div class="detail-content"><div class="detail-title"><h1>测试</h1>'
    + '<div class="detail-title-des"><h2><p>2022/09/02 17:13</p></h2></div></div></div>';
  const evaluate = (html, url = address, window = 'calendar_today') => evaluateSpec82Evidence(
    extractPageEvidence(html, url, {}, CLOCK, { chinesePublicationDates: true }),
    resolveNewsWindow({ now: CLOCK, window }));
  const result = evaluate(meta + header);
  assert.deepEqual([result.status, result.precision, result.published_on, result.published_at],
    ['out_of_window', 'day', '2022-09-02', null]);
  assert.equal(evaluate(meta + header, address, 'rolling_24h').status, 'unknown');
  for (const html of [meta, header, meta + header + header, meta + header.replace('17:13', '17:14'),
    meta + header.replace('<p>', '<p hidden>')]) assert.equal(evaluate(html).status, 'unknown');
  assert.equal(evaluate(meta + header, address.replace('/wzgl/', '/other/')).status, 'unknown');
});

test('the China News byline stops before nested widgets even inside an article', () => {
  const url = 'https://www.chinanews.com.cn/gj/2026/10-13/123.shtml';
  const html = '<main><div class="content_maincontent_more"><div class="content_left_time">'
    + '2026年10月13日 10:48 来源：<a>测试来源</a><div>发布日期：2026-10-14</div></div></div></main>';
  const page = extractPageEvidence(html, url, {}, CLOCK, { chinesePublicationDates: true });
  assert.equal(page.published_on, '2026-10-13');
  assert.equal(page.conflicts.length, 0);
});

test('SPEC82 never promotes an event time to publication; explicit publication hooks and context still work', () => {
  const window = resolveNewsWindow({ now: CLOCK });
  const event = '<article><p>活动开始于<time datetime="2026-10-13T03:30Z">10月13日</time>，发布日期不详。</p></article>';
  assert.equal(evaluateSpec82Evidence(extract(event), window).status, 'unknown');
  assert.equal(extract(event).published_at, null);
  assert.equal(extract('<main><p>日期：2026-10-13</p><p>来源：测试来源 | 2026-10-13</p></main>').published_on, null);
  const legacy = extractPageEvidence(event, URL, {}, CLOCK);
  assert.equal(legacy.published_at, '2026-10-13T03:30:00.000Z');
  const legacyWindow = evaluateResultEvidence({ source: 'html.article time[datetime]', value: legacy.published_at, precision: 'instant' }, window);
  assert.equal(legacyWindow.status, 'verified');
  for (const body of [
    '<time itemprop="datePublished" datetime="2026-10-13T03:30Z">10月13日</time>',
    '<time pubdate datetime="2026-10-13T03:30Z">10月13日</time>',
    '<p>发布时间：<time datetime="2026-10-13T03:30Z">10月13日</time></p>',
    '<p><time datetime="2026-10-13T03:30Z">10月13日</time> 来源：合成来源</p>',
  ]) {
    assert.equal(evaluateSpec82Evidence(extract(`<article>${body}</article>`), window).status, 'verified', body);
  }
  const spoof = { temporal_evidence: [{ kind: 'published_at', source: 'html.article time[datetime]', precision: 'instant', value: CLOCK }] };
  assert.equal(evaluateSpec82Evidence(spoof, window).status, 'unknown');
});

test('an explicit website root does not inherit the template article publication date', () => {
  const root = 'https://synthetic.example/';
  const template = '<meta property="og:type" content="website">'
    + '<meta property="article:published_time" content="2026-10-13T03:00:00Z">'
    + '<script type="application/ld+json">{"@type":"Article","datePublished":"2026-10-13T03:00:00Z"}</script>';
  const window = resolveNewsWindow({ window: 'calendar_today', now: CLOCK });
  const check = (html, url) => evaluateSpec82Evidence(
    extractPageEvidence(html, url, {}, CLOCK, { chinesePublicationDates: true }), window);
  const homepage = check(template, root);
  assert.equal(homepage.status, 'unknown');
  assert.equal(homepage.published_at, null);
  assert.equal(check(template.replace('content="website"', 'content="article"'), root).status, 'verified');
  assert.equal(check(template, URL).status, 'verified');
  assert.equal(extractPageEvidence(template, root, {}, CLOCK).published_at, '2026-10-13T03:00:00.000Z');
});

test('JSON-LD explicitly non-article entities never provide publication proof, legacy extraction stays unchanged', () => {
  const window = resolveNewsWindow({ now: CLOCK });
  for (const type of ['Event', 'Product', 'Organization', 'WebSite', 'Person', ['Event', 'NewsArticle']]) {
    const html = `<script type="application/ld+json">${JSON.stringify({ '@type': type, datePublished: '2026-10-13T03:30Z' })}</script>`;
    assert.equal(evaluateSpec82Evidence(extract(html), window).status, 'unknown', JSON.stringify(type));
    assert.equal(extractPageEvidence(html, URL, {}, CLOCK).published_at, '2026-10-13T03:30:00.000Z');
  }
  for (const type of ['Article', 'NewsArticle', 'BlogPosting', 'https://schema.org/NewsArticle', ['Article', 'NewsArticle']]) {
    const html = `<script type="application/ld+json">${JSON.stringify({ '@type': type, datePublished: '2026-10-13T03:30Z' })}</script>`;
    assert.equal(evaluateSpec82Evidence(extract(html), window).status, 'verified', JSON.stringify(type));
  }
});

test('auxiliary records cannot declare page proof and E3/E4 remain diagnostic when no page exists', () => {
  const window = resolveNewsWindow({ now: CLOCK });
  const forged = { kind: 'published_at', source: 'html.meta[name="pubdate"]', value: '2026-10-13T03:30Z', precision: 'instant' };
  assert.equal(evaluateSpec82Evidence({}, window, { auxiliary: [forged] }).status, 'unknown');
  for (const source of ['url.pattern', 'sitemap.lastmod']) {
    const result = evaluateSpec82Evidence({}, window, { auxiliary: [{ source, on: '2026-10-13', precision: 'day' }] });
    assert.equal(result.status, 'unknown');
    assert.equal(result.evidence_level, 'E3');
    assert.equal(result.published_on, null);
    assert.equal(result.diagnostics[0].source, source);
  }
  const emptyClaim = evaluateSpec82Evidence({}, window, { auxiliary: [{ source: 'api.baidu.date', value: null, on: null }] });
  assert.equal(emptyClaim.status, 'unknown');
});

test('modified article times and untrusted html provenance cannot substitute for publication', () => {
  const modified = extract('<article><time itemprop="dateModified" datetime="2026-10-13T03:30Z">更新时间</time><p>正文</p></article>');
  assert.equal(modified.published_at, null);
  assert.equal(evaluateSpec82Evidence(modified, resolveNewsWindow({ now: CLOCK })).status, 'unknown');
  const knownPublication = extract('<article><time pubdate datetime="2026-10-13T03:30Z">发表</time><time itemprop="dateModified" datetime="2026-10-13T03:45Z">更新</time></article>');
  const verdict = evaluateSpec82Evidence(knownPublication, resolveNewsWindow({ now: CLOCK }));
  assert.equal(verdict.status, 'verified');
  assert.equal(verdict.conflict_count, 0);
  for (const body of ['<article><p>发布时间：2026-10-13T03:30Zgarbage</p></article>', '<article><p>发布日期：2026-10-130</p></article>']) {
    assert.equal(extract(body).published_on, null, body);
  }
});

test('legal zoned instants honor inclusive boundaries, future rejection and out-of-window status', () => {
  const rolling = resolveNewsWindow({ now: CLOCK });
  const today = resolveNewsWindow({ window: 'calendar_today', now: CLOCK });
  const cases = [
    ['2026-10-12T12:00+08:00', rolling, 'verified'],
    ['2026-10-12T03:59:59.999Z', rolling, 'out_of_window'],
    ['2026-10-13T04:00Z', rolling, 'verified'],
    ['2026-10-13T04:00:00.001Z', rolling, 'unknown'],
    ['2026-10-13T00:00+08:00', today, 'verified'],
    ['2026-10-12T15:59:59.999Z', today, 'out_of_window'],
    ['2026-10-13T12:00+09:00', today, 'verified'],
    ['2026-10-12T23:00-04:00', today, 'verified'],
  ];
  for (const [value, window, status] of cases) {
    const page = extract(`<article><p>发布时间：${value}</p></article>`);
    assert.equal(evaluateSpec82Evidence(page, window).status, status, value);
  }
  for (const [on, status] of [['2026年10月12日', 'out_of_window'], ['2026年10月14日', 'unknown']]) {
    assert.equal(evaluateSpec82Evidence(extract(`<article><p>发布日期：${on}</p></article>`), today).status, status);
  }
});

test('invalid civil dates, clocks, zones and forged instant precision cannot become page proof', () => {
  const window = resolveNewsWindow({ window: 'calendar_today', now: '2026-03-02T04:00Z' });
  for (const raw of ['2026-02-30T03:30Z', '2026-03-02 25:00', '2026-03-02T24:00Z', '2026-03-02T03:60Z', '2026-03-02T03:30+25:00', '2026年2月30日']) {
    const chinese = extract(`<article><p>发布时间：${raw}</p></article>`);
    assert.equal(chinese.published_on, null, raw);
    const meta = extract(`<meta name="pubdate" content="${raw}">`);
    assert.equal(meta.published_at, null, raw);
  }
  for (const record of [
    { precision: 'instant', value: '2026-03-02 03:30' },
    { precision: 'instant', value: '2026-02-30T03:30Z' },
    { precision: 'day', on: '2026-02-30' },
    { precision: 'instant', value: '2026-03-02' },
  ]) {
    const page = { temporal_evidence: [{ kind: 'published_at', source: 'html.meta[name="pubdate"]', ...record }] };
    assert.equal(evaluateSpec82Evidence(page, window).status, 'unknown', JSON.stringify(record));
  }
});

test('all publication declarations and E3 conflicts are auditable and fail closed, E4 stays diagnostic', () => {
  const window = resolveNewsWindow({ now: CLOCK });
  const cases = [
    '<meta property="article:published_time" content="2026-10-13T03:30Z"><meta property="article:published_time" content="2024-01-01T00:00Z">',
    '<meta property="article:published_time" content="2026-10-13T03:30Z"><script type="application/ld+json">{"datePublished":"2024-01-01T00:00Z"}</script>',
    '<meta property="article:published_time" content="2026-10-13T03:30Z"><article><p>发布日期：2024年1月1日</p></article>',
    '<article><p>发布时间：2026-10-13 11:30</p><p>发布时间：2026-10-13 12:00</p></article>',
  ];
  for (const html of cases) {
    const page = extract(html);
    assert.equal(page.conflicts.length, 1, html);
    const result = evaluateSpec82Evidence(page, window);
    assert.equal(result.status, 'unknown', html);
    assert.equal(result.reason, 'conflicting_evidence', html);
    assert.equal(result.conflict_count, 1, html);
    assert.ok(result.conflicts[0].source, html);
    assert.equal(result.diagnostics.filter(record => ['E1', 'E2'].includes(record.evidence_level)).length, 2, html);
  }
  const page = extract('<meta property="article:published_time" content="2026-10-13T03:30Z">');
  const oldUrl = { source: 'url.pattern', on: '2024-01-01', precision: 'day' };
  const disagreement = evaluateSpec82Evidence(page, window, { auxiliary: [oldUrl] });
  assert.equal(disagreement.status, 'unknown');
  assert.equal(disagreement.conflicts[0].source, 'url.pattern');
  const api = { source: 'api.aliyun.publishedTime', value: '2024-01-01T00:00Z', precision: 'instant' };
  const claim = evaluateSpec82Evidence(page, window, { auxiliary: [api] });
  assert.equal(claim.status, 'verified');
  assert.equal(claim.diagnostics.at(-1).evidence_level, 'E4');
  const equivalent = extract('<meta property="article:published_time" content="2026-10-13T11:30+08:00"><meta name="pubdate" content="2026-10-13T03:30Z">');
  assert.equal(evaluateSpec82Evidence(equivalent, window).status, 'verified');
  const genericFirst = extract('<meta name="DC.date" content="2026-10-13T03:30Z"><meta name="pubdate" content="2026-10-13T03:30Z">');
  assert.equal(evaluateSpec82Evidence(genericFirst, window).evidence_level, 'E1');
});

test('SPEC82 only verifies known page E1/E2 and reuses calendar_today and rolling24h precision semantics', () => {
  const today = resolveNewsWindow({ window: 'calendar_today', now: CLOCK });
  const rolling = resolveNewsWindow({ now: CLOCK });
  const dayPage = extract('<article><p>发布日期：2026年10月13日</p></article>');
  const day = evaluateSpec82Evidence(dayPage, today, { checked_at: CLOCK });
  assert.equal(day.status, 'verified');
  assert.equal(day.evidence_level, 'E2');
  assert.equal(day.published_at, null);
  assert.equal(day.published_on, '2026-10-13');
  assert.equal(day.checked_at, CLOCK);
  assert.equal(evaluateSpec82Evidence(dayPage, rolling).status, 'unknown');
  const noZone = extract('<article><p>发布时间：2026-10-13 11:30</p></article>');
  assert.equal(evaluateSpec82Evidence(noZone, today).status, 'unknown');
  assert.equal(evaluateSpec82Evidence(noZone, rolling).status, 'unknown');
  const meta = extract('<meta property="article:published_time" content="2026-10-13T11:30+08:00">');
  const instant = evaluateSpec82Evidence(meta, rolling);
  assert.equal(instant.status, 'verified');
  assert.equal(instant.evidence_level, 'E1');
  assert.equal(instant.published_at, '2026-10-13T03:30:00.000Z');
  const jsonld = extract('<script type="application/ld+json">{"@type":"NewsArticle","datePublished":"2026-10-13T03:30Z"}</script>');
  assert.equal(evaluateSpec82Evidence(jsonld, rolling).status, 'verified');
});

test('SPEC82 source claims never verify while SPEC78 controlled feed remains verified', () => {
  const window = resolveNewsWindow({ now: CLOCK });
  const item = feedItemEvidence({ link: URL, published: { source: 'feed.item.pubDate', precision: 'instant', value: '2026-10-13T03:30:00.000Z' } });
  assert.equal(evaluateResultEvidence(item, window).status, 'verified');
  for (const source of ['feed.item.pubDate', 'searxng.result.publishedDate', 'api.aliyun.publishedTime', 'provider.baidu.date', 'gdelt.seendate']) {
    const record = { kind: 'published_at', source, value: '2026-10-13T03:30:00.000Z', precision: 'instant', source_kind: 'page_publisher', evidence_level: 'E1' };
    const result = evaluateSpec82Evidence({ temporal_evidence: [record] }, window);
    assert.equal(result.status, 'claimed', source);
    assert.equal(result.evidence_level, 'E4', source);
    assert.equal(result.published_at, null, source);
  }
  for (const source of ['html.unknown', 'html.jsonld[0].dateCreated', 'http.header.date', 'gateway.clock', 'url.pattern', 'sitemap.lastmod']) {
    const result = evaluateSpec82Evidence({ temporal_evidence: [{ kind: 'published_at', source, value: CLOCK, precision: 'instant', source_kind: 'page_publisher', evidence_level: 'E1' }] }, window);
    assert.equal(result.status, 'unknown', source);
  }
});

test('source-adjacent Chinese dates retain explicit zones or unknown-timezone without assumptions', () => {
  const cases = [
    ['<div>2026年10月13日 <span>来源：</span>合成来源</div>', null, 'day'],
    ['<div><span>2026-10-13</span> <b>11:30</b> 来源：合成来源</div>', null, 'unknown-timezone'],
    ['<div>来源：合成来源 2026-10-13 11:30+08:00</div>', '2026-10-13T03:30:00.000Z', 'instant'],
    ['<div>发布时间：2026年10月13日 11:30+08:00</div>', '2026-10-13T03:30:00.000Z', 'instant'],
    ['<p>发布日期：2026-10-13 03:30Z</p>', '2026-10-13T03:30:00.000Z', 'instant'],
  ];
  for (const [body, value, precision] of cases) {
    const page = extract(`<main><article>${body}</article></main>`);
    assert.equal(page.published_on, '2026-10-13', body);
    assert.equal(page.published_at, value, body);
    assert.equal(page.precision, precision, body);
  }
});

test('quoted publication dates neither verify a page nor conflict with the article byline', () => {
  for (const quote of [
    '<blockquote><p>发布时间：2026年10月13日</p></blockquote>',
    '<q><time itemprop="datePublished" datetime="2026-10-13T03:30Z"></time></q>',
    '<cite>2026-10-13 来源：其他报刊</cite>',
    '<blockquote><script type="application/ld+json">{"@type":"Article","datePublished":"2026-10-13"}</script></blockquote>',
    '发布时间：<q>引文</q>2026-10-13',
    '来源：<q>引文</q> 2026-10-13',
    '来源：<q>引文</q> <time datetime="2026-10-13T03:30Z">上午</time>',
    '发布时间：<q>引文</q><time datetime="2026-10-13T03:30Z">上午</time>',
  ]) {
    const body = `<article><div>${quote}</div><p>合成正文</p></article>`;
    assert.equal(extract(body).published_on, null, quote);
    const page = extract('<meta name="pubdate" content="2026-10-12">' + body);
    assert.equal(page.published_on, '2026-10-12', quote);
    assert.deepEqual(page.conflicts, [], quote);
  }
});

test('publication context cannot cross blocks or reuse embedded descriptions as visible bylines', () => {
  const time = '<time datetime="2026-10-13T03:30Z">活动时间</time>';
  for (const body of [
    '<p>发布时间：</p>' + time,
    time + '<div>来源：活动方</div>',
    '<h2>发布时间：</h2>2026-10-13',
    '<span>发布时间：</span><span hidden>无</span>2026-10-13',
    '发布时间：<span class="related">其他报道</span>' + time,
    '<script type="application/ld+json">{"@type":"Event","description":"发布时间：2026-10-13"}</script>',
    '<noscript>发布时间：2026-10-13</noscript>',
  ]) {
    assert.equal(extract(`<article><div>${body}</div></article>`).published_on, null, body);
  }
  const inline = '<article><div><h2>新闻</h2><span>发布时间：</span><b>' + time + '</b></div></article>';
  assert.equal(extract(inline).published_at, '2026-10-13T03:30:00.000Z');
  assert.equal(extract('<article><h1>新闻</h1>发布时间：2026-10-13</article>').published_on, '2026-10-13');
  const structured = '<article><script type="application/ld+json">{"@type":"Article",'
    + '"datePublished":"2026-10-12","description":"发布时间：2026-10-13"}</script></article>';
  const page = extract(structured);
  assert.equal(page.published_on, '2026-10-12');
  assert.deepEqual(page.conflicts, []);
});

test('document layout flags keep article evidence while hidden roots suppress all dates', () => {
  const content = '<head><meta name="PubDate" content="2026-10-13">'
    + '<script type="application/ld+json">{"datePublished":"2026-10-13"}</script></head>'
    + '<body><main><div class="sidebar"><p>发布时间：2026-10-12</p></div>'
    + '<p>发布时间：2026-10-13</p></main></body></html>';
  const page = extract('<html class="light sidebar-visible">' + content);
  assert.ok(page.publication_candidates.length >= 2);
  assert.ok(page.publication_candidates.every(row => row.on === '2026-10-13'));
  for (const flag of ['hidden', 'aria-hidden="true"', 'style="display:none"', 'style="visibility:collapse"']) {
    assert.deepEqual(extract(`<html ${flag}>` + content).publication_candidates, []);
  }
});

test('publication extraction ignores sidebar, footer, comments, recommendations and today sections', () => {
  const noise = [
    '<aside><p>发布时间：2026年10月13日</p></aside>',
    '<footer><p>发布日期：2026年10月13日</p></footer>',
    '<div class="sidebar"><p>发布时间：2026年10月13日</p></div>',
    '<section id="comments"><div>2026-10-13 11:30+08:00 来源：合成来源</div></section>',
    '<section class="recommendations"><time itemprop="datePublished" datetime="2026-10-13T03:30Z"></time></section>',
    '<section><h2>今日栏目</h2><p>发布时间：2026年10月13日</p></section>',
    '<h2>相关推荐</h2><p>发布时间：2026年10月13日</p>',
    '<section><div><h2>相关推荐</h2></div><p>发布时间：2026年10月13日</p></section>',
    '<section><h2>相关推荐</h2><article><p>发布时间：2026年10月13日</p></article></section>',
    '<h2>评论</h2><h3>用户留言</h3><time itemprop="datePublished" datetime="2026-10-13T03:30Z"></time>',
    '<h1>今日栏目</h1><p>发布时间：2026年10月13日</p>',
    '<p style="display: none !important">发布时间：2026年10月13日</p>',
    '<div style="visibility:hidden"><p>发布时间：2026年10月13日</p></div>',
    '<p>发布时间：<span style="visibility:collapse">2026年10月13日</span></p>',
    '<div class="related"><p>发布日期：2026年10月13日</p></div>',
    '<div hidden><p>发布时间：2026年10月13日</p></div>',
    '<p>事件发生于2026年10月13日，本文没有发表日期。</p>',
    '<div><p>2026年10月13日</p><p>来源：另一栏目</p></div>',
  ];
  for (const body of noise) {
    const page = extract(`<article>${body}<p>合成正文</p></article>`);
    assert.equal(page.published_on, null, body);
  }
});

test('Chinese article dates survive topic headlines and adjacent recommendation sections', () => {
  const date = '<p>发布时间：2026年10月13日</p>';
  const noise = '<h2>相关推荐</h2><p>发布时间：2026年10月12日</p>';
  for (const body of [
    '<h1>今日发布新规</h1>' + date,
    '<h1>专家评论今日政策</h1>' + date + noise,
    date + noise,
    noise + '<h2>正文</h2>' + date,
  ]) {
    const page = extract('<main><div><article>' + body + '</article></div></main>');
    const evidence = evaluateSpec82Evidence(page, resolveNewsWindow({ now: CLOCK, window: 'calendar_today' }));
    assert.equal(evidence.status, 'verified', body);
    assert.equal(evidence.published_on, '2026-10-13');
  }
  assert.equal(extract('<h2>今日栏目</h2><article>' + date + '</article>').published_on, '2026-10-13');
});

test('Chinese publication labels retain civil-day precision across inline markup, opt-in only', () => {
  for (const label of ['发布时间', '发布日期']) {
    const html = `<article><p>${label}：<span>2026年</span><b>10月</b>13日</p><p>合成正文</p></article>`;
    const page = extract(html);
    assert.equal(page.published_on, '2026-10-13');
    assert.equal(page.published_at, null);
    assert.equal(page.precision, 'day');
    assert.equal(page.temporal_evidence[0].source, 'html.chinese.publication_label');
    assert.equal(extractPageEvidence(html, URL, {}, CLOCK).published_on, null);
  }
});
