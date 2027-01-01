import { JSDOM } from 'jsdom';
import { SCIENCENET_ARTICLE_PATH } from './spec82-page-identity.mjs';

function text(value) {
  return typeof value === 'string' ? value.trim() : '';
}

function expandCompactTimestamp(raw) {
  const compact = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})?(Z|[+-]\d{2}:?\d{2})$/i.exec(raw);
  if (compact) {
    const [, year, month, day, hour, minute, second = '00'] = compact;
    const zone = compact[7].toUpperCase() === 'Z' ? 'Z' : compact[7].replace(/([+-]\d{2}):?(\d{2})/, '$1:$2');
    return `${year}-${month}-${day}T${hour}:${minute}:${second}${zone}`;
  }
  return raw;
}

function timestamp(value) {
  const raw = expandCompactTimestamp(text(value));
  if (!raw) return null;
  if (!/(?:Z|[+-]\d{2}:?\d{2})$/i.test(raw) && !/\b(?:GMT|UTC)\b/i.test(raw)) return null;
  const milliseconds = Date.parse(raw);
  return Number.isFinite(milliseconds) ? new Date(milliseconds).toISOString() : null;
}

// A civil (calendar) date, optionally month-only, valid in the proleptic Gregorian calendar.
function civilDate(value) {
  const match = /^(\d{4})-(\d{2})(?:-(\d{2}))?$/.exec(value);
  if (!match) return null;
  const [, year, month, day] = match;
  const date = new Date(Date.UTC(Number(year), Number(month) - 1, day == null ? 1 : Number(day)));
  if (date.getUTCFullYear() !== Number(year) || date.getUTCMonth() !== Number(month) - 1) return null;
  if (day != null && date.getUTCDate() !== Number(day)) return null;
  return value;
}

// A declared publisher time. `precision` is the granularity the publisher gave: `instant` (a
// timezone-bearing moment, carried in `value`), `day`, `month`, or `unknown-timezone` (a
// time-of-day with no offset — the civil date is real but the exact UTC moment is not, so `value`
// stays null and it can never be promoted to a verified instant). Month support and unanchored
// support are opt-in so the search-result path keeps its previous behaviour.
function temporalValue(value, options = {}) {
  const raw = text(value);
  if (!raw) return null;
  if (options.month && /^\d{4}-\d{2}$/.test(raw) && civilDate(raw)) return { value: null, on: raw, precision: 'month' };
  if (/^\d{4}-\d{2}-\d{2}$/.test(raw) && civilDate(raw)) return { value: null, on: raw, precision: 'day' };
  const normalized = timestamp(raw);
  if (normalized) return { value: normalized, on: normalized.slice(0, 10), precision: 'instant' };
  if (options.unanchored) {
    const match = /^(\d{4}-\d{2}-\d{2})[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.exec(raw);
    const on = match && civilDate(match[1]);
    if (on) return { value: null, on, precision: 'unknown-timezone' };
  }
  return null;
}

function parseHttpUrl(value, base) {
  try {
    const url = new URL(value, base);
    return ['http:', 'https:'].includes(url.protocol) ? url : null;
  } catch {
    return null;
  }
}

function safeUrl(value, base) {
  const raw = text(value);
  const parsed = raw && parseHttpUrl(raw, base);
  return parsed && !parsed.username && !parsed.password ? parsed.href : null;
}

function firstMediaUrl(base, values, rejectHomepage = false) {
  for (const value of values) {
    const url = safeUrl(value, base);
    if (!url) continue;
    // Openclipart prefixes a missing src with its own origin.
    if (rejectHomepage && normalizeUrlForDedup(url) === 'https://openclipart.org/') continue;
    return url;
  }
  return null;
}

export function normalizeUrlForDedup(value) {
  const url = parseHttpUrl(value);
  if (!url) return text(value);
  url.hash = '';
  for (const key of [...url.searchParams.keys()]) {
    if (/^(?:utm_[^]+|fbclid|gclid)$/i.test(key)) url.searchParams.delete(key);
  }
  url.searchParams.sort();
  if ((url.protocol === 'http:' && url.port === '80') || (url.protocol === 'https:' && url.port === '443')) url.port = '';
  return url.href;
}

function firstMeta(document, selectors) {
  for (const [selector, attribute = 'content'] of selectors) {
    const value = text(document.querySelector(selector)?.getAttribute(attribute));
    if (value) return { value, selector };
  }
  return null;
}

function jsonLdValues(document) {
  const values = [];
  const visit = value => {
    if (Array.isArray(value)) return value.forEach(visit);
    if (!value || typeof value !== 'object') return;
    values.push(value);
    if (value['@graph']) visit(value['@graph']);
  };
  for (const node of document.querySelectorAll('script[type="application/ld+json"]')) {
    try { visit(JSON.parse(node.textContent)); } catch { /* Invalid publisher JSON-LD is not evidence. */ }
  }
  return values;
}

function authorName(value) {
  if (typeof value === 'string') return text(value);
  if (Array.isArray(value)) return value.map(authorName).filter(Boolean).join(', ');
  return value && typeof value === 'object' ? text(value.name) : '';
}

// Ordered by trust: a publisher's own article meta / JSON-LD / article time first. A bare `<time>`
// is only read when it sits inside an <article> or carries an explicit date hook, so page-header and
// recommendation clocks are never mistaken for a publication date. The search-result path is
// unaffected because it calls temporalValue without these options.
const PAGE_TEMPORAL_OPTIONS = { month: true, unanchored: true };

export function pagePublicationDateText(value) {
  return text(value).replace(/^(\d{4})([/.])(\d{1,2})\2(\d{1,2})(?=$|[T ])/, (_, year, _separator, month, day) =>
    `${year}-${month.padStart(2, '0')}-${day.padStart(2, '0')}`)
    .replace(/^(\d{4}-\d{2}-\d{2}[T ])(\d)(?=:)/, (_, date, hour) => `${date}0${hour}`);
}

// Strict opt-in validation before the shared parser: Date.parse can roll an invalid civil day into
// the next month or accept 24:00. Keep that permissive legacy behaviour out of SPEC82 page proof.
export function normalizePagePublicationDate(value) {
  const raw = pagePublicationDateText(value);
  if (/^\d{4}-\d{2}(?:-\d{2})?$/.test(raw)) return temporalValue(raw, PAGE_TEMPORAL_OPTIONS);
  const match = /^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$/i.exec(raw);
  if (!match || !civilDate(match[1]) || Number(match[2]) > 23 || Number(match[3]) > 59 || Number(match[4] ?? 0) > 59) return null;
  return temporalValue(raw, PAGE_TEMPORAL_OPTIONS);
}

// Read the civil date as written by the publisher, before UTC conversion.
export function matchingPublisherDay(day, instant) {
  return day?.precision === 'day' && instant?.precision === 'instant'
    && normalizePagePublicationDate(instant.raw)?.precision === 'instant'
    && day.on === pagePublicationDateText(instant.raw).slice(0, 10);
}

const BEIJING_PUBLICATION_META = 'meta[property="bytedance:published_time" i]';
const POLICY_ARTICLE_PATH = /^\/zhengce\/content\/\d{6}\/content_\d+\.htm$/;
const GOV_NEWS_PATH = /^\/(?:yaowen\/liebiao|lianbo\/(?:bumen|difang))\/\d{4}(?:0[1-9]|1[0-2])\/content_\d{1,16}\.htm$/;
const GOV_FIRST_PUBLICATION = 'html.meta[name="firstpublishedtime"]';
const PUBLISHED_AT_SELECTORS = [
  ['meta[property="article:published_time" i]'],
  ['meta[property="og:published_time" i]'],
  ['meta[property="og:article:published_time" i]'],
  ['meta[property="article:published" i]'],
  ['meta[property="rnews:datePublished" i]'],
  ['meta[name="datePublished" i]'],
  ['meta[itemprop="datePublished" i]'],
  [BEIJING_PUBLICATION_META],
  ['meta[name="publishdate" i]'],
  ['meta[name="publish_date" i]'],
  ['meta[name="pubdate" i]'],
  ['meta[name="pub_date" i]'],
  ['meta[name="parsely-pub-date" i]'],
  ['meta[name="sailthru.date" i]'],
  ['meta[name="DC.date" i]'],
  ['meta[name="dc.date" i]'],
  ['meta[name="dc.date.issued" i]'],
  ['meta[name="dcterms.date" i]'],
  ['meta[name="article.published" i]'],
  ['meta[property="bt:pubdate" i]'],
  ['time[itemprop="datePublished" i]', 'datetime'],
  ['time[pubdate]', 'datetime'],
  ['article time[datetime]', 'datetime'],
];
// SPEC82 is narrower than the legacy extractor: creation/upload and generic page dates are not
// publication proof. Reuse the actual selector vocabulary, never promote an arbitrary html.* label.
export function pagePublicationEvidenceLevel(source) {
  if (source === GOV_FIRST_PUBLICATION) return 'E1';
  if (/^html\.jsonld\[\d+\]\.datePublished$/.test(source ?? '')) return 'E1';
  if (['html.chinese.publication_label', 'html.chinese.source_adjacent'].includes(source)) return 'E2';
  for (const [selector] of PUBLISHED_AT_SELECTORS) {
    if (['meta[name="DC.date" i]', 'meta[name="dc.date" i]', 'meta[name="dcterms.date" i]', 'article time[datetime]'].includes(selector)) continue;
    if (source === `html.${selector.replace(/ i\]$/, ']')}`) return selector.startsWith('meta') ? 'E1' : 'E2';
  }
  return null;
}

const MODIFIED_AT_SELECTORS = [
  ['meta[property="article:modified_time" i]'],
  ['meta[property="og:updated_time" i]'],
  ['meta[property="article:modified" i]'],
  ['meta[name="dateModified" i]'],
  ['meta[itemprop="dateModified" i]'],
  ['meta[name="lastmod" i]'],
  ['time[itemprop="dateModified" i]', 'datetime'],
];
// dateCreated / uploadDate are fallbacks, only consulted when datePublished is absent.
const PUBLISHED_AT_JSONLD = ['datePublished', 'dateCreated', 'uploadDate'];
const MODIFIED_AT_JSONLD = ['dateModified'];

// Every publisher-declared date for one kind, in trust order. Keeping the whole list (instead of only
// the first hit) lets the caller record conflicting declarations and lets a lower-priority source win
// when a higher-priority element is present but unparseable.
function contextualPublicationTimeSource(node) {
  const block = node.parentElement?.closest(PUBLICATION_BLOCKS);
  if (!block?.closest('article, main')) return null;
  const before = node.ownerDocument.createRange();
  before.setStart(block, 0);
  before.setEndBefore(node);
  const after = node.ownerDocument.createRange();
  after.setStartAfter(node);
  after.setEnd(block, block.childNodes.length);
  // Range.toString() concatenates the text of adjacent paragraphs. Restrict
  // the context to inline content on each side of this time element.
  for (const [direction, range] of [['previousElementSibling', before], ['nextElementSibling', after]]) {
    outer: for (let cursor = node; cursor !== block; cursor = cursor.parentElement) {
      for (let sibling = cursor[direction]; sibling; sibling = sibling[direction]) {
        if (!sibling.matches(PUBLICATION_BLOCKS) && !sibling.querySelector(PUBLICATION_BLOCKS)) continue;
        if (range === before) range.setStartAfter(sibling);
        else range.setEndBefore(sibling);
        break outer;
      }
    }
  }
  if (/(?:发布时间|发布日期)\s*[：:]\s*$/.test(before.toString())) return 'html.chinese.publication_label';
  if (/^\s*来源\s*[：:]/.test(after.toString()) || /来源\s*[：:]\s*[^\s：:\uFFFC]{1,40}\s+$/.test(before.toString())) return 'html.chinese.source_adjacent';
  return null;
}

function articleJsonLdType(value) {
  if (value == null) return true; // Untyped datePublished remains supported; no entity claim to contradict.
  const types = Array.isArray(value) ? value : [value];
  return types.length > 0 && types.every(type => typeof type === 'string' && ['Article', 'NewsArticle', 'BlogPosting'].includes(type.replace(/^https?:\/\/schema\.org\//, '')));
}

const CSRC_ORIGIN = 'https://www.csrc.gov.cn';
const CSRC_ARTICLE_PATH = /^\/csrc\/c100028\/c\d+\/content\.shtml$/;
const BEIJING_NEWS_PATH = /^\/ywdt\/gzdt\/\d{6}\/t\d{8}_\d+\.html$/;

function csrcGenerationTime(document, url) {
  if (url.origin !== CSRC_ORIGIN || !CSRC_ARTICLE_PATH.test(url.pathname)) return null;
  const fields = [...document.querySelectorAll('meta[name="others" i]')]
    .map(node => /^页面生成时间\s*[：:]?\s*(.+)$/.exec(text(node.getAttribute('content')))?.[1])
    .filter(Boolean);
  return fields.length === 1 && normalizePagePublicationDate(fields[0]) ? fields[0] : null;
}

function matchingBeijingMinute(document) {
  const fields = new Set([...document.querySelectorAll(BEIJING_PUBLICATION_META)]
    .map(node => text(node.getAttribute('content'))));
  if (fields.size !== 1) return null;
  const [raw] = fields;
  if (normalizePagePublicationDate(raw)?.precision !== 'instant') return null;
  // The publisher emits the second-precision instant and repeats its local minute in PubDate.
  return pagePublicationDateText(raw).slice(0, 16).replace('T', ' ');
}

function declaredCandidates(document, jsonLd, kind, { all = false } = {}) {
  const published = kind === 'published_at';
  const selectors = published ? PUBLISHED_AT_SELECTORS : MODIFIED_AT_SELECTORS;
  const properties = published ? PUBLISHED_AT_JSONLD : MODIFIED_AT_JSONLD;
  const scopedUrl = all && published ? new URL(document.URL) : null;
  const generationTime = scopedUrl ? csrcGenerationTime(document, scopedUrl) : null;
  const beijingArticle = scopedUrl?.origin === 'https://www.beijing.gov.cn' && BEIJING_NEWS_PATH.test(scopedUrl.pathname);
  const beijingMinute = beijingArticle ? matchingBeijingMinute(document) : null;
  const candidates = [];
  const seenNodes = new Set();
  for (const [selector, attribute = 'content'] of selectors) {
    if (selector === BEIJING_PUBLICATION_META && !beijingArticle) continue;
    const nodes = all ? document.querySelectorAll(selector) : [document.querySelector(selector)];
    for (const node of nodes) {
      if (all && seenNodes.has(node)) continue;
      if (all && published && node?.matches('time[itemprop="dateModified" i]')) continue;
      let source = `html.${selector.replace(/ i\]$/, ']')}`;
      if (all && published && selector === 'article time[datetime]') {
        source = contextualPublicationTimeSource(node);
        if (!source) continue;
      }
      const value = text(node?.getAttribute(attribute));
      if (!value) continue;
      if (selector === 'meta[name="pubdate" i]' && (value === generationTime || value === beijingMinute)) continue;
      const normalized = all ? normalizePagePublicationDate(value) : temporalValue(value, PAGE_TEMPORAL_OPTIONS);
      if (selector === BEIJING_PUBLICATION_META && normalized?.precision !== 'instant') continue;
      // Keep legacy source labels stable. Opt-in scanning records every declaration, but does not
      // count the same <time> twice when two selectors match it.
      if (normalized) {
        candidates.push({ ...normalized, source, ...(all ? { raw: value } : {}) });
        seenNodes.add(node);
      }
    }
  }
  for (let index = 0; index < jsonLd.length; index++) {
    if (all && published && !articleJsonLdType(jsonLd[index]?.['@type'])) continue;
    for (const property of properties) {
      const normalized = all ? normalizePagePublicationDate(jsonLd[index]?.[property]) : temporalValue(jsonLd[index]?.[property], PAGE_TEMPORAL_OPTIONS);
      if (normalized) {
        candidates.push({ ...normalized, source: `html.jsonld[${index}].${property}`, ...(all ? { raw: text(jsonLd[index][property]) } : {}) });
        break;
      }
    }
  }
  return candidates;
}

// Report incompatible declarations. SPEC82 retains compatible declarations in publication_candidates.
function declaredConflicts(candidates, allowMatchingDay) {
  const primary = candidates[0] ?? null;
  const keyFor = candidate => candidate.value
    ?? (candidate.precision === 'unknown-timezone' && candidate.raw ? pagePublicationDateText(candidate.raw) : candidate.on);
  const primaryKey = primary ? keyFor(primary) : null;
  // A civil day and one unzoned wall time on that day can describe the same publication.
  // Compare any additional wall times to the first so two differing times still conflict.
  const matchingTime = allowMatchingDay && primary?.precision === 'day'
    ? candidates.find(candidate => candidate.precision === 'unknown-timezone' && candidate.on === primary.on)
    : null;
  const matchingTimeKey = matchingTime ? keyFor(matchingTime) : null;
  const matchingInstant = allowMatchingDay && !matchingTime
    ? candidates.find(candidate => matchingPublisherDay(primary, candidate))
    : null;
  const conflicts = [];
  const seen = new Set();
  for (const candidate of candidates) {
    const key = keyFor(candidate);
    if (key === primaryKey || seen.has(key)) continue;
    if (allowMatchingDay && ((matchingInstant && candidate.value === matchingInstant.value && matchingPublisherDay(primary, candidate))
      || matchingPublisherDay(candidate, primary))) continue;
    if (allowMatchingDay && candidate.on === primary?.on && (
      (candidate.precision === 'unknown-timezone' && key === matchingTimeKey)
      || (candidate.precision === 'day' && primary.precision === 'unknown-timezone')
    )) continue;
    seen.add(key);
    conflicts.push({ kind: 'published_at', ...candidate });
  }
  return conflicts;
}

// Opt-in only: do not let clocks or dates in peripheral page regions become article evidence.
function removePublicationNoise(document, byline) {
  const root = document.documentElement;
  // A document cannot contain a text node in place of its root. A hidden
  // root suppresses all evidence, including metadata and JSON-LD.
  if (root.matches('[hidden], [aria-hidden="true"]') || /^none$/i.test(root.style.display)
      || /^(hidden|collapse)$/i.test(root.style.visibility)) {
    root.replaceChildren();
    return;
  }
  // A quoted document can declare its own publication metadata. Keep a boundary
  // so inline text on either side cannot form a new label/date pair.
  for (const node of document.querySelectorAll('blockquote, q, cite, aside, footer, nav, [hidden], [aria-hidden="true"], script:not([type="application/ld+json"]), style, template, noscript')) node.replaceWith('\uFFFC');
  for (const node of document.querySelectorAll('[style]')) {
    if (/^none$/i.test(node.style?.display) || /^(hidden|collapse)$/i.test(node.style?.visibility)) node.replaceWith('\uFFFC');
  }
  for (const node of document.querySelectorAll('[class], [id], [role]')) {
    // Page-wide layout flags such as sidebar-visible do not identify a widget.
    if (node === root) continue;
    const hook = `${node.id} ${node.className} ${node.getAttribute('role') ?? ''}`;
    if (/sidebar|comment|recommend|related|today|侧栏|评论|推荐|今日/i.test(hook)) node.replaceWith('\uFFFC');
  }
  for (const heading of document.querySelectorAll('h1, h2, h3, h4, h5, h6')) {
    if (!heading.isConnected || !/今日|今天|相关推荐|评论/.test(heading.textContent)) continue;
    const region = heading.closest('section, div, article, main');
    // Keep topical headlines while excluding standalone widget titles.
    if (heading.matches('h1') && byline && ((byline.selector && region?.querySelector(byline.selector)) ||
      (byline.publicationDaySelector && region?.querySelector(byline.publicationDaySelector)))) continue;
    const label = heading.textContent.replace(/\s+/g, '');
    if (heading.matches('h1') && heading.closest('article, main')
        && !/^(?:今日|今天|相关推荐|评论)(?:栏目|推荐|热点|热榜|要闻|新闻|头条|资讯|列表|区)?(?:[（(]\d+[）)])?$/.test(label)) continue;
    // A flat article can contain multiple sections. Stop at a peer or
    // higher-level heading and never discard an earlier publication line.
    let start = heading;
    while (start.parentElement.matches('header, div') && start.parentElement.closest('article, main, section')
        && start.parentElement.childElementCount === 1
        && start.parentElement.textContent.trim() === start.textContent.trim()) start = start.parentElement;
    while (start.nextSibling) {
      const next = start.nextSibling;
      if (next.nodeName === 'MAIN' || (next.nodeName === 'ARTICLE' && !start.closest('article, main, section'))) break;
      if (/^H[1-6]$/.test(next.nodeName) && next.nodeName <= heading.nodeName) break;
      next.remove();
    }
    start.replaceWith('\uFFFC');
  }
}

const PUBLICATION_BLOCKS = 'p, div, li, header, section, article, main';
const PUBLICATION_BOUNDARIES = 'h1, h2, h3, h4, h5, h6, td, th, dt, dd, figure, figcaption, pre';
const CHINESE_DATE = String.raw`(?:\d{4}年\s*\d{1,2}月\s*\d{1,2}日|\d{4}-\d{2}-\d{2}|\d{4}/\d{2}/\d{2})(?:[T\s]+\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:\s*(?:Z|[+-]\d{2}:?\d{2}))?)?(?![\dA-Za-z:+./-]|\s+\d)`;
const EXACT_BYLINE_DATE = ['publication_label', new RegExp(`^(${CHINESE_DATE})$`, 'g')];
const EXACT_LOCAL_DATE = ['publication_label', /^((?:\d{4}\/\d{1,2}\/\d{1,2}|\d{4}\.\d{1,2}\.\d{1,2}) \d{1,2}:\d{2}(?::\d{2})?)$/g];
const HONG_KONG_DATELINE = /^(\d{4})年(\d{1,2})月(\d{1,2})日（星期[一二三四五六日]）\s*香港時間(\d{1,2})時(\d{2})分$/;
const PUBLICATION_PATTERNS = [
  ['publication_label', new RegExp(`(?:发布时间|发布日期)\\s*[：:]\\s*(${CHINESE_DATE})`, 'g')],
  ['source_adjacent', new RegExp(`(${CHINESE_DATE})\\s*[|｜]?\\s*来源\\s*[：:]`, 'g')],
  ['source_adjacent', new RegExp(`来源\\s*[：:]\\s*[^\\s：:\uFFFC]{1,40}\\s+(${CHINESE_DATE})`, 'g')],
];

const MOF_BYLINE = 'div.box_content > div.conbottom > div.docreltime > span';

function hongKongDateline(raw) {
  return raw.replace(HONG_KONG_DATELINE, (_, year, month, day, hour, minute) =>
    `${year}-${month.padStart(2, '0')}-${day.padStart(2, '0')}T${hour.padStart(2, '0')}:${minute}:00+08:00`);
}

// Publisher templates that place a labeled article byline outside main/article.
const NBS_PUBLICATION_HEADER = 'div.detail-content > div.detail-title > h1 + div.detail-title-des > h2:first-child > p:first-child';
const PUBLICATION_BYLINES = {
  'https://mp.weixin.qq.com': {
    path: /^\/s\/[A-Za-z0-9_-]+$/,
    selector: '#js_article #img-content > h1#activity-name ~ #meta_content > em#publish_time',
    pattern: EXACT_BYLINE_DATE,
    select: visibleWechatByline,
  },
  [CSRC_ORIGIN]: {
    path: CSRC_ARTICLE_PATH,
    selector: 'div.main > div.content > div.info > p.fl',
    pattern: ['publication_label', new RegExp(`^日期\\s*[：:]\\s*(${CHINESE_DATE})\\s+来源\\s*[：:]`, 'g')],
  },
  'https://www.mof.gov.cn': {
    path: /^\/zhengwuxinxi\/caizhengxinwen\/\d{6}\/t\d{8}_\d+\.htm$/,
    selector: 'div.box_content > div.laiyuan > p',
  },
  'https://kjs.mof.gov.cn': {
    path: /^\/zhengcejiedu\/\d{6}\/t\d{8}_\d+\.htm$/,
    selector: MOF_BYLINE,
  },
  'https://sc.mof.gov.cn': {
    path: /^\/caizhengjiancha\/\d{6}\/t\d{8}_\d+\.htm$/,
    selector: MOF_BYLINE,
  },
  'https://gs.mof.gov.cn': {
    path: /^\/dcyj\/\d{6}\/t\d{8}_\d+\.htm$/,
    selector: MOF_BYLINE,
  },
  'https://www.gov.cn': [
    {
      path: /^\/yaowen\/liebiao\/\d{6}\/content_\d+\.htm$/,
      selector: 'div.article.oneColumn > div.pages-date',
      beforeNestedBlocks: true,
    },
    {
      path: POLICY_ARTICLE_PATH,
      selector: 'div.abstract.mxxgkabstract > h2 + p',
      previousLabel: /^发布日期\s*[：:]$/,
      pattern: EXACT_BYLINE_DATE,
    },
  ],
  'https://www.shanghai.gov.cn': {
    path: /^\/nw31406\/\d{8}\/[a-f0-9]{32}\.html$/,
    selector: 'div.Article > h2#ivs_title > small#ivs_date.Article-time',
    pattern: ['publication_label', new RegExp(`^(${CHINESE_DATE})(?:\\s+来源\\s*[：:].+)?$`, 'g')],
  },
  'https://news.sciencenet.cn': {
    path: SCIENCENET_ARTICLE_PATH,
    selector: 'table#content > tbody > tr > td > div',
    pattern: ['publication_label', /(?:^|\s)发布时间\s*[：:]\s*(\d{4}\/\d{1,2}\/\d{1,2} \d{1,2}:\d{2}:\d{2})(?![\d:])/g],
  },
  'https://www.bjnews.com.cn': {
    path: /^\/detail\/\d+\.html$/,
    selector: 'div.employ-line > div.left-info > span.timer',
    pattern: EXACT_BYLINE_DATE,
  },
  'https://www.thecover.cn': {
    path: /^\/news\/[\w-]{18,}={0,2}$/,
    selector: 'article.main-article > header > p.props-of-title > span',
    pattern: EXACT_BYLINE_DATE,
  },
  'https://www.info.gov.hk': {
    path: /^\/gia\/general\/\d{6}\/\d{2}\/P\d{13}\.htm$/,
    selector: 'span#pressrelease > div.mB15.f15',
    previousLabel: /^完$/,
    pattern: ['publication_label', new RegExp(`(${HONG_KONG_DATELINE.source})`, 'g')],
    normalize: hongKongDateline,
  },
  'https://www.ithome.com': {
    path: /^\/0\/\d{3}\/\d{3}\.htm$/,
    selector: 'div.content > div.info > div.l > span#pubtime_baidu',
    pattern: EXACT_LOCAL_DATE,
  },
  'https://www.tmtpost.com': {
    path: /^\/\d+\.html$/,
    selector: 'div.post_part_title > div.post_author_infor > div.post_author > p.time',
    pattern: EXACT_LOCAL_DATE,
  },
  'https://www.nbd.com.cn': {
    path: /^\/articles\/\d{4}-\d{2}-\d{2}\/\d+\.html$/,
    selector: 'div.g-article-top > p.u-time > span.time',
    pattern: EXACT_BYLINE_DATE,
  },
  'https://www.yicai.com': {
    path: /^\/news\/\d+\.html$/,
    selector: 'div.m-text > div.title > p.f-cb > em.f-fl',
    pattern: EXACT_BYLINE_DATE,
  },
  'https://www.stcn.com': {
    path: /^\/article\/detail\/\d+\.html$/,
    selector: 'div.column-863 > div.detail-info > span',
    pattern: EXACT_BYLINE_DATE,
  },
  'https://www.jiemian.com': {
    path: /^\/article\/\d+\.html$/,
    selector: 'div.article-info > p.info-s > span:has(+ span.hit)',
    pattern: EXACT_LOCAL_DATE,
    corroborate: jiemianPublication,
  },
  'https://www.cac.gov.cn': {
    path: /^\/\d{4}-\d{2}\/\d{2}\/c_\d+\.htm$/,
    selector: 'div.main-title > div.info > span#pubtime',
    pattern: EXACT_BYLINE_DATE,
  },
  'https://www.ndrc.gov.cn': {
    path: /^\/xwdt\/(?:wszb\/[a-z0-9]+\/|xwfb\/\d{6}\/t\d{8}_\d+\.html)$/,
    selector: 'p.article_time, div.article_l > div.shezhi > div.time',
  },
  'https://news.cctv.com': {
    path: /^\/\d{4}\/\d{2}\/\d{2}\/ARTI[A-Za-z0-9]+\.shtml$/,
    selector: '#title_area > div.info',
    pattern: ['source_adjacent', new RegExp(`^来源\\s*[：:]\\s*[^|｜\uFFFC]{1,40}[|｜]\\s*(${CHINESE_DATE})$`, 'g')],
  },
  'https://www.chinanews.com.cn': {
    path: /^\/(?:cj|gj|sh|ydyl)\/\d{4}\/\d{2}-\d{2}\/\d+\.shtml$/,
    selector: 'div.content_maincontent_more > div.content_left_time',
    beforeNestedBlocks: true,
  },
  'https://www.cma.gov.cn': {
    path: /^\/2011xwzx\/2011xqxxw\/(?:2011xzytq\/)?\d{6}\/t\d{8}_\d+\.html$/,
    selector: 'div.con_detail_wzxx > div.con_detail_rqly > span',
  },
  'https://www.cas.cn': {
    path: /^\/(?:syky|cg\/zh)\/\d{6}\/t\d{8}_\d+\.shtml$/,
    selector: 'div.main.m_main > div.xl > h2.xl_title + h2.xl_title_sub + div.xl_title2 > div.fl_all > span:first-child',
    pattern: ['publication_label', /^(\d{4}年\s*\d{1,2}月\s*\d{1,2}日)$/g],
  },
  'https://www.stats.gov.cn': [{
    path: /^\/sj\/zxfb\/\d{6}\/t\d{8}_\d+\.html$/,
    selector: 'div.detail-content > div.detail-text-content > div.txt-content > div.trs_editor_view > div > p:first-child',
    publicationDaySelector: NBS_PUBLICATION_HEADER,
    nextLabel: /^国家统计局$/,
    pattern: ['publication_label', /^[（(]\s*(\d{4}年\s*\d{1,2}月\s*\d{1,2}日)\s*[）)]$/g],
  }, {
    // Site management pages share the release header, but lack the release body dateline.
    path: /^\/wzgl\/\d{6}\/t\d{8}_\d+\.html$/,
    publicationDaySelector: NBS_PUBLICATION_HEADER,
  }],
  'https://www.forestry.gov.cn': {
    path: /^\/lyj\/1\/(?:mrtt|tpxw)\/\d{8}\/\d+\.html$/,
    selector: 'div.in_box > div.new_name > p',
  },
  'https://www.spb.gov.cn': {
    path: /^\/gjyzj\/(?:c100015\/c100021|c200007)\/\d{6}\/[a-f0-9]{32}\.shtml$/,
    selector: 'div.main > div.content > div.info > p.fl',
    pattern: ['publication_label', new RegExp(`^日期\\s*[：:]\\s*(${CHINESE_DATE})$`, 'g')],
  },
  'https://wsjkw.hebei.gov.cn': {
    path: /^\/mtbd\/\d+\.jhtml$/,
    selector: 'div.con-inf > span.fbsj2',
  },
  'https://www.lxs.gov.cn': {
    path: /^\/lxs\/szyw\/bsyw\/art\/\d{4}\/art_[a-z0-9]+\.html$/,
    selector: '.wzs_title > p.sjly > span.time',
  },
  'https://www.yizhou.gov.cn': {
    path: /^\/xjhm\/jryz\/\d{6}\/[a-z0-9]+\.shtml$/,
    selector: '.detail > .inform > .publishedTime',
  },
  'https://www.shcm.gov.cn': {
    path: /^\/govxxgk\/qczj\/\d{4}-\d{2}-\d{2}\/[a-z0-9-]+\.html$/,
    selector: '.detail-top > .detail-top-left > p.time',
  },
  'https://www.yczf.gov.cn': {
    path: /^\/xwdt\/ycxw\/\d{6}\/t\d{8}_\d+\.shtml$/,
    selector: '.main-wrap > h3 > .mainwrap-time',
  },
};

function hasVisibleText(element) {
  return /[^\s\uFFFC]/.test(element.textContent);
}

function visibleWechatByline(document, selector) {
  const timestamps = document.querySelectorAll('#publish_time');
  if (timestamps.length !== 1 || !timestamps[0].matches(selector)) return null;
  const node = timestamps[0];
  const article = node.parentElement.parentElement;
  const bodies = article.querySelectorAll(':scope > #js_content');
  const headings = article.querySelectorAll(':scope > h1#activity-name');
  if (bodies.length !== 1 || headings.length !== 1 || !hasVisibleText(headings[0])
      || !(node.compareDocumentPosition(bodies[0]) & document.defaultView.Node.DOCUMENT_POSITION_FOLLOWING)
      || !hasVisibleText(bodies[0]) || node.childElementCount) return null;
  return node;
}

function articlePublicationByline(document) {
  const url = new URL(document.URL);
  return [].concat(PUBLICATION_BYLINES[url.origin] ?? []).find(rule => rule.path.test(url.pathname));
}

function corroboratedPublicationDay(document, selector) {
  const header = document.querySelectorAll(selector);
  const metadata = document.head.querySelectorAll('meta[name="pubdate" i]');
  if (header.length !== 1 || metadata.length !== 1) return null;
  const visible = pagePublicationDateText(header[0].textContent);
  if (visible !== pagePublicationDateText(metadata[0].getAttribute('content'))) return null;
  const publication = normalizePagePublicationDate(visible);
  if (publication?.precision !== 'unknown-timezone') return null;
  // The two publication fields corroborate the civil day without assigning a timezone.
  return { ...normalizePagePublicationDate(publication.on), source: 'html.chinese.publication_label', raw: publication.on };
}

// A short bulletin has one header and no second wall clock. Bind its
// publication field to the article ID in both controls and the page title.
function jiemianBulletin(document, epoch) {
  const article = /^https:\/\/www\.jiemian\.com\/article\/([1-9]\d*)\.html$/.exec(document.URL);
  const views = document.querySelectorAll('div.article-view');
  if (!article || views.length !== 1 || !epoch.matches('span.date') || epoch.childNodes.length) return false;
  const view = views[0];
  for (const part of ['.article-header', '.article-info', '.article-main', '.article-content',
    '.navbar-container', '.article-opt']) {
    if (view.querySelectorAll(part).length !== 1) return false;
  }
  const heading = view.querySelector(':scope > div.article-header > h1');
  const body = view.querySelector(':scope > div.article-header + div.article-info + div.article-main > div.article-content');
  if (!heading || !body || !hasVisibleText(heading) || !hasVisibleText(body)
      || document.querySelectorAll('h1').length !== 1 || document.querySelectorAll('title').length !== 1
      || text(document.title) !== text(heading.textContent) + '|界面新闻 · 快讯'
      || view.querySelector(':scope > div.article-info > p.info-s > span.date') !== epoch) return false;
  const controls = view.querySelectorAll(':scope > div.navbar-container div.article-opt > div[data-id]');
  return controls.length === 2 && controls[0].matches('.opt-praise') && controls[1].matches('.opt-collect')
    && controls[0].parentElement === controls[1].parentElement
    && [...controls].every(control => control.getAttribute('data-id') === article[1]);
}

// Full articles have two layouts. Match the headline and local minute
// before using the publisher's Unix field from the other layout.
function jiemianPublication(document, selector) {
  const epochs = document.querySelectorAll('[data-article-publish-time]');
  const bylines = document.querySelectorAll(selector);
  if (epochs.length !== 1 || bylines.length !== 1) return null;
  const epoch = epochs[0];
  const seconds = epoch.getAttribute('data-article-publish-time');
  if (!/^[1-9]\d{9}$/.test(seconds)) return null;
  const ms = Number(seconds) * 1000;
  if (epoch === bylines[0] && jiemianBulletin(document, epoch)) {
    return { standalone: true, raw: new Date(ms).toISOString(), original: seconds };
  }
  if (!epoch.matches('div.article-info > p:not(.info-s) > span:has(+ span.hit)') || epoch.childNodes.length) return null;
  const headline = span => {
    const header = span.closest('div.article-info').previousElementSibling;
    if (!header?.matches('div.article-header')) return '';
    const titles = header.querySelectorAll(':scope > h1');
    return titles.length === 1 ? text(titles[0].textContent) : '';
  };
  const title = headline(bylines[0]);
  if (!title || title !== headline(epoch)) return null;
  const local = new Date(ms + 8 * 3600000).toISOString().slice(0, 16).replaceAll('-', '/').replace('T', ' ');
  return { local, raw: new Date(ms).toISOString(), original: seconds };
}

function chinesePublicationCandidates(document, byline) {
  const siteSelector = byline?.selector;
  const selected = byline?.select?.(document, siteSelector);
  const proof = byline?.corroborate?.(document, siteSelector);
  const blocks = siteSelector ? PUBLICATION_BLOCKS + ', ' + siteSelector : PUBLICATION_BLOCKS;
  const candidates = [];
  if (proof?.standalone) {
    candidates.push({ ...normalizePagePublicationDate(proof.raw), source: 'html.chinese.publication_label',
      raw: proof.raw, original: proof.original });
  }
  if (byline?.publicationDaySelector) {
    const day = corroboratedPublicationDay(document, byline.publicationDaySelector);
    if (day) candidates.push(day);
  }
  for (const node of document.querySelectorAll(blocks)) {
    const siteByline = siteSelector && (byline.select ? node === selected : node.matches(siteSelector))
      && (!byline.previousLabel || byline.previousLabel.test(text(node.previousElementSibling?.textContent)))
      && (!byline.nextLabel || byline.nextLabel.test(text(node.nextElementSibling?.textContent)));
    if (!siteByline && siteSelector && byline.beforeNestedBlocks && node.closest(siteSelector)) continue;
    if (!node.closest('article, main') && !siteByline) continue;
    const nestedBlock = node.querySelector(blocks);
    if (nestedBlock && !(siteByline && byline.beforeNestedBlocks)) continue;
    // Inline markup is transparent; block boundaries are not, so another column's source label
    // cannot lend provenance to an unrelated date. Broad date-only body scans are deliberately absent.
    let bylineText = node.textContent;
    if (nestedBlock) {
      const beforeWidget = document.createRange();
      beforeWidget.setStart(node, 0);
      beforeWidget.setEndBefore(nestedBlock);
      bylineText = beforeWidget.toString();
    }
    const content = text(bylineText).replace(/\s+/g, ' ');
    const patterns = siteByline && byline.pattern ? [byline.pattern] : PUBLICATION_PATTERNS;
    for (const [rule, pattern] of patterns) {
      for (const match of content.matchAll(pattern)) {
        const value = siteByline && byline.normalize ? byline.normalize(match[1]) : match[1];
        const raw = value.replace(/(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日/, (_, year, month, day) => `${year}-${month.padStart(2, '0')}-${day.padStart(2, '0')}`).replace(/\s+(Z|[+-]\d{2}:?\d{2})$/i, '$1');
        if (siteByline && proof && raw === proof.local) {
          candidates.push({ ...normalizePagePublicationDate(proof.raw), source: `html.chinese.${rule}`,
            raw: proof.raw, original: proof.original });
          continue;
        }
        const normalized = normalizePagePublicationDate(raw);
        if (normalized) candidates.push({ ...normalized, source: `html.chinese.${rule}`, raw });
      }
    }
  }
  return candidates;
}

export function extractPageEvidence(html, finalUrl, headers = {}, retrievedAt = new Date().toISOString(), {
  chinesePublicationDates = false, inspectDocument,
} = {}) {
  const dom = new JSDOM(html, { url: finalUrl });
  const document = dom.window.document;
  const url = new URL(finalUrl);
  const websiteRoot = chinesePublicationDates && url.pathname === '/' && !url.search
    && document.querySelector('meta[property="og:type" i][content="website" i]');
  const byline = chinesePublicationDates ? articlePublicationByline(document) : null;
  if (chinesePublicationDates) removePublicationNoise(document, byline);
  const jsonLd = jsonLdValues(document);
  // Retain structured declarations above, but never scan script strings as a visible byline.
  if (chinesePublicationDates) {
    for (const script of document.querySelectorAll('script[type="application/ld+json"]')) script.replaceWith('\uFFFC');
    for (const boundary of document.querySelectorAll(PUBLICATION_BOUNDARIES)) {
      boundary.before('\uFFFC');
      boundary.after('\uFFFC');
    }
  }
  // Some site generators attach their homepage creation time as article metadata.
  const publishedCandidates = websiteRoot ? [] : declaredCandidates(document, jsonLd, 'published_at', { all: chinesePublicationDates });
  if (chinesePublicationDates && !websiteRoot) publishedCandidates.push(...chinesePublicationCandidates(document, byline));
  const governmentNews = GOV_NEWS_PATH.test(url.pathname);
  if (chinesePublicationDates && url.origin === 'https://www.gov.cn' && (governmentNews || POLICY_ARTICLE_PATH.test(url.pathname))) {
    // These templates supply a wall clock. RSSHub's offset is not a page declaration.
    for (const node of document.querySelectorAll('head meta[name="firstpublishedtime" i]')) {
      const original = text(node.getAttribute('content'));
      const match = /^(\d{4}-\d{2}-\d{2})([- ])(\d{2}:\d{2}:\d{2})$/.exec(original);
      if (!match || (!governmentNews && match[2] !== '-')) continue;
      const raw = match[1] + ' ' + match[3];
      const normalized = normalizePagePublicationDate(raw);
      if (!normalized) continue;
      // An identical clock with its own explicit zone already carries more information.
      if (publishedCandidates.some(candidate => candidate.precision === 'instant'
        && pagePublicationDateText(candidate.raw).replace('T', ' ').replace(/(?:\.0+)?(?:Z|[+-]\d{2}:?\d{2})$/i, '') === raw)) continue;
      // News bylines display a minute where the metadata may spell out zero seconds.
      // Preserve the exact tag in diagnostics and compare at the displayed precision only in that case.
      const sameMinute = governmentNews && raw.endsWith(':00') && publishedCandidates.some(candidate =>
        candidate.precision === 'unknown-timezone' && candidate.source.startsWith('html.chinese.')
        && pagePublicationDateText(candidate.raw) === raw.slice(0, -3));
      publishedCandidates.push({ ...normalized, source: GOV_FIRST_PUBLICATION, raw: sameMinute ? raw.slice(0, -3) : raw, original });
    }
  }
  const published = publishedCandidates[0] ?? null;
  const conflicts = declaredConflicts(publishedCandidates, chinesePublicationDates);
  const declaredModified = declaredCandidates(document, jsonLd, 'modified_at')[0] ?? null;
  const headerModified = timestamp(headers['last-modified']);
  const modified = declaredModified ?? (headerModified ? { value: headerModified, source: 'http.header.last-modified' } : null);
  const responseDate = timestamp(headers.date);
  const canonical = firstMeta(document, [['link[rel~="canonical"]', 'href']]);
  const canonicalUrl = safeUrl(canonical?.value, finalUrl);
  const site = firstMeta(document, [['meta[property="og:site_name"]'], ['meta[name="application-name"]']]);
  const authorMeta = firstMeta(document, [['meta[name="author"]'], ['meta[property="article:author"]']]);
  const jsonAuthor = jsonLd.map(value => authorName(value.author)).find(Boolean) ?? '';
  const temporalEvidence = [];
  if (published) temporalEvidence.push({ kind: 'published_at', value: published.value, on: published.on, precision: published.precision, source: published.source, ...(conflicts.length ? { conflict: true } : {}) });
  if (modified) temporalEvidence.push({ kind: 'modified_at', ...modified });
  if (responseDate) temporalEvidence.push({ kind: 'response_date', value: responseDate, source: 'http.header.date' });
  temporalEvidence.push({ kind: 'retrieved_at', value: retrievedAt, source: 'gateway.clock' });
  inspectDocument?.(document, url);
  return {
    published_at: published?.value ?? null,
    published_on: published?.on ?? null,
    precision: published?.precision ?? null,
    modified_at: modified?.value ?? null,
    // Incompatible dates the page declares besides the primary one.
    conflicts,
    ...(chinesePublicationDates ? { publication_candidates: publishedCandidates.map(candidate => ({ kind: 'published_at', ...candidate })) } : {}),
    retrieved_at: retrievedAt,
    source: {
      url: finalUrl,
      host: url.hostname.toLowerCase(),
      ...(canonicalUrl ? { canonical_url: canonicalUrl } : {}),
      site_name: site?.value ?? null,
      author: authorMeta?.value || jsonAuthor || null,
    },
    temporal_evidence: temporalEvidence,
  };
}

function validUrlDate(year, month, day = null) {
  const date = new Date(Date.UTC(Number(year), Number(month) - 1, day == null ? 1 : Number(day)));
  if (date.getUTCFullYear() !== Number(year) || date.getUTCMonth() !== Number(month) - 1 || (day != null && date.getUTCDate() !== Number(day))) return null;
  return {
    on: day == null ? `${year}-${month}` : `${year}-${month}-${day}`,
    precision: day == null ? 'month' : 'day',
    value: null,
    source: 'url.pattern',
  };
}

const URL_DATE_PARAM_KEYS = /^(?:date|pubdate|publishdate|publisheddate|publish_date|published_at|newsdate|dt)$/i;

function urlQueryDate(searchParams) {
  for (const [key, raw] of searchParams) {
    if (!URL_DATE_PARAM_KEYS.test(key)) continue;
    const match = /^(\d{4})[-/]?(\d{2})[-/]?(\d{2})$/.exec(text(raw));
    const normalized = match && validUrlDate(match[1], match[2], match[3]);
    if (normalized) return normalized;
  }
  return null;
}

function urlDate(value) {
  const url = parseHttpUrl(value);
  if (!url) return null;
  const pathname = url.pathname;
  const patterns = [
    /(?:^|\/)(\d{4})-(\d{2})-(\d{2})(?=$|[\/_-])/,
    /(?:^|\/)(\d{4})\/(\d{2})\/(\d{2})(?=$|[\/_-])/,
    /(?:^|\/)(\d{4})(\d{2})(\d{2})(?=$|[\/_-])/,
    // CMS-style compact dates such as `t20260722_` or `content_20260722.htm`.
    /(?:^|[\/_.-]|[a-z])_?(\d{4})(\d{2})(\d{2})(?=$|[\/_.-])/i,
  ];
  for (const pattern of patterns) {
    const match = pattern.exec(pathname);
    const normalized = match && validUrlDate(match[1], match[2], match[3]);
    if (normalized) return normalized;
  }
  const monthMatch = /(?:^|\/)(\d{4})[-/](\d{2})(?=$|\/)/.exec(pathname);
  const month = monthMatch ? validUrlDate(monthMatch[1], monthMatch[2]) : null;
  return month ?? urlQueryDate(url.searchParams);
}

// Date.parse silently normalizes impossible dates and accepts dates with a
// zone but no clock. Validate the original calendar fields before conversion.
function searchPublicationTime(value) {
  let raw = expandCompactTimestamp(text(value));
  if (!raw) return null;
  // Keep zoned RFC feed dates and UTC/GMT clock forms supported.
  const rfc = /^(?:[a-z]{3},\s+)?(\d{1,2})\s+([a-z]{3})\s+(\d{4})\s+(\d{2}:\d{2}(?::\d{2})?)\s+(GMT|UTC|[+-]\d{4})$/i.exec(raw);
  if (rfc) {
    const [, day, month, year, clock, zone] = rfc;
    const number = 'jan feb mar apr may jun jul aug sep oct nov dec'.split(' ').indexOf(month.toLowerCase()) + 1;
    if (!number) return null;
    raw = `${year}-${String(number).padStart(2, '0')}-${day.padStart(2, '0')}T${clock}${/^[+-]/.test(zone) ? zone : 'Z'}`;
  } else if (/\d:\d{2} (GMT|UTC)$/i.test(raw)) {
    raw = raw.slice(0, -4) + 'Z';
  }
  const offset = /[+-](\d{2}):?(\d{2})$/.exec(raw);
  if (offset && Number(offset[1]) * 60 + Number(offset[2]) > 14 * 60) return null;
  const date = normalizePagePublicationDate(raw);
  if (date?.precision !== 'day' && date?.precision !== 'instant') return null;
  return { ...date, localDay: pagePublicationDateText(raw).slice(0, 10) };
}

export function normalizeSearchResult(item, retrievedAt = new Date().toISOString()) {
  const url = text(item?.url);
  const candidates = [
    ['publishedDate', item?.publishedDate],
    ['pubdate', item?.pubdate],
    ['published_at', item?.published_at],
  ];
  let published = null;
  for (const [field, value] of candidates) {
    const normalized = searchPublicationTime(value);
    if (!normalized) continue;
    // Compare days as written, before an offset can shift the UTC date.
    if (published && normalized.localDay !== published.localDay) break;
    if (!published || normalized.value) published = { ...normalized, source: `searxng.result.${field}` };
    if (published.value) break;
  }
  const pathPublished = published ? null : urlDate(url);
  const source = {
    url,
    host: parseHttpUrl(url)?.hostname.toLowerCase() ?? '',
    search_engine: text(item?.engine) || null,
  };
  const imageUrl = firstMediaUrl(url, [item?.img_src, item?.image_url, item?.image], item?.engine === 'openclipart');
  const thumbnailUrl = firstMediaUrl(url, [item?.thumbnail_src, item?.thumbnail, item?.thumbnail_url]);
  const temporalEvidence = [];
  if (published) temporalEvidence.push({ kind: 'published_at', value: published.value, on: published.on, precision: published.precision, source: published.source });
  else if (pathPublished) temporalEvidence.push({ kind: 'published_on', value: null, on: pathPublished.on, precision: pathPublished.precision, source: pathPublished.source });
  temporalEvidence.push({ kind: 'retrieved_at', value: retrievedAt, source: 'gateway.clock' });
  const prefix = published
    ? `[WAG search engine ${published.value ? 'timestamp' : 'date'}: ${published.value ?? published.on}; metadata source: ${published.source}]\n`
    : '';
  return {
    title: item?.title,
    url,
    content: `${prefix}${text(item?.content)}`,
    engine: item?.engine,
    category: item?.category,
    ...(imageUrl ? { image_url: imageUrl, image_alt: text(item?.img_alt) || text(item?.image_alt) || text(item?.title) } : {}),
    ...(thumbnailUrl ? { thumbnail_url: thumbnailUrl } : {}),
    published_at: published?.value ?? null,
    published_on: published?.on ?? pathPublished?.on ?? null,
    precision: published?.precision ?? pathPublished?.precision ?? null,
    retrieved_at: retrievedAt,
    source,
    temporal_evidence: temporalEvidence,
  };
}

function searchResultCompleteness(result) {
  return Math.min(text(result.content).length, 4000) +
    (text(result.title) ? 200 : 0) +
    (result.published_at || result.published_on ? 100 : 0) +
    (text(result.engine) ? 20 : 0) +
    (text(result.category) ? 20 : 0) +
    (result.source?.host ? 20 : 0);
}

export function normalizeSearchResults(...args) {
  return normalizeSearchBatch(...args).results;
}

export function normalizeSearchBatch(items, retrievedAt = new Date().toISOString(), limit = 20, { images = false } = {}) {
  const unique = new Map();
  let invalid = 0;
  let duplicates = 0;
  for (const item of Array.isArray(items) ? items : []) {
    const result = normalizeSearchResult(item, retrievedAt);
    if (images) {
      if (!result.image_url || !safeUrl(result.url)) {
        invalid++;
        continue;
      }
      result.title = text(result.title) || result.image_alt || new URL(result.image_url).pathname.split('/').at(-1) || 'Image';
      result.image_alt ||= result.title;
    }
    const key = normalizeUrlForDedup(images ? result.image_url : result.url);
    // Some icon engines return the asset itself as the only link.
    if (images) result.source_page_url = [key, normalizeUrlForDedup(result.thumbnail_url)]
      .includes(normalizeUrlForDedup(result.url)) ? null : safeUrl(result.url);
    const previous = unique.get(key);
    if (previous) duplicates++;
    if (images && previous && Boolean(result.source_page_url) !== Boolean(previous.source_page_url)) {
      if (result.source_page_url) unique.set(key, result);
    } else if (!previous || searchResultCompleteness(result) > searchResultCompleteness(previous)) unique.set(key, result);
  }
  const results = [...unique.values()].slice(0, limit);
  return { results, invalid, duplicates, over_limit: unique.size - results.length };
}

// Titles that are HTTP error banners rather than article titles. Both patterns are anchored to the
// whole title so a genuine headline that merely starts with a status code is never dropped.
const ERROR_PAGE_TITLE_WITH_STATUS = /^\s*(?:error\s+)?\d{3}\s*[-–—:.]?\s*(?:operations? too frequent|too many requests|not found|forbidden|access denied|denied|unauthorized|bad gateway|service unavailable|internal server error|gateway time-?out|request timeout|error)\s*$/i;
const ERROR_PAGE_TITLE_EXACT = /^\s*(?:access denied|403 forbidden|404 not found|not found|forbidden|unauthorized|too many requests|just a moment\.?|attention required!?|enable javascript and cookies to continue|are you a robot\??|verify you are human|checking your browser|service unavailable|bad gateway)\s*$/i;
const ERROR_PAGE_PATH_TOKENS = new Set(['401', '403', '404', '429', '500', '502', '503', 'error', 'denied', 'forbidden', 'blocked', 'captcha', 'challenge', 'unavailable', 'access-denied']);

export function classifyLowQualityResult(result) {
  const title = text(result?.title);
  if (ERROR_PAGE_TITLE_WITH_STATUS.test(title) || ERROR_PAGE_TITLE_EXACT.test(title)) return 'http_error_page';
  const pathname = (parseHttpUrl(result?.url)?.pathname ?? '').replace(/\/+$/, '').toLowerCase();
  const segments = pathname.split('/').filter(Boolean);
  if (segments.length === 1 && ERROR_PAGE_PATH_TOKENS.has(segments[0])) return 'error_endpoint';
  const host = text(result?.source?.host);
  const bareTitle = !title || (host !== '' && (title.toLowerCase() === host || title.toLowerCase() === `www.${host}`));
  if (bareTitle && !text(result?.content)) return 'empty_result';
  return null;
}

export function filterLowQualityResults(results, { enabled = true } = {}) {
  const list = Array.isArray(results) ? results : [];
  if (!enabled) return { results: list, filtered: [] };
  const kept = [];
  const filtered = [];
  for (const result of list) {
    const reason = classifyLowQualityResult(result);
    if (reason) filtered.push({ url: result?.url ?? '', reason });
    else kept.push(result);
  }
  return { results: kept, filtered };
}

const TEMPORAL_WINDOW_MS = { hour: 3_600_000, day: 86_400_000, week: 604_800_000, month: 2_678_400_000, year: 31_622_400_000 };

function publishedBounds(result) {
  const evidence = Array.isArray(result?.temporal_evidence) ? result.temporal_evidence : [];
  const instant = evidence.find(item => item.kind === 'published_at' && item.value);
  if (instant) {
    const milliseconds = Date.parse(instant.value);
    return Number.isFinite(milliseconds) ? { start: milliseconds, end: milliseconds } : null;
  }
  // Date-only metadata arrives either as `published_at` (SearXNG date field) or `published_on`
  // (URL pattern); both carry `on` plus a precision and are handled identically here.
  const dated = evidence.find(item => item.on && (item.kind === 'published_at' || item.kind === 'published_on'));
  if (!dated) return null;
  if (dated.precision === 'month') {
    const start = Date.parse(`${dated.on}-01T00:00:00.000Z`);
    if (!Number.isFinite(start)) return null;
    const next = new Date(start);
    next.setUTCMonth(next.getUTCMonth() + 1);
    return { start, end: next.getTime() - 1 };
  }
  const start = Date.parse(`${dated.on}T00:00:00.000Z`);
  return Number.isFinite(start) ? { start, end: start + 86_400_000 - 1 } : null;
}

export function timeRangeCompliance(result, timeRange, retrievedAt = new Date().toISOString()) {
  const windowMs = TEMPORAL_WINDOW_MS[timeRange];
  const retrievedMs = Date.parse(retrievedAt);
  if (!windowMs || !Number.isFinite(retrievedMs)) return 'unverified';
  const bounds = publishedBounds(result);
  if (!bounds) return 'unverified';
  const windowStart = retrievedMs - windowMs;
  if (bounds.end < windowStart) return 'outside';
  if (bounds.start >= windowStart) return 'within';
  return 'unverified';
}

// Strict freshness only trusts a publisher-declared *instant* (article meta/JSON-LD/time, or a
// SeXNG date field that carried a timezone). URL-pattern guesses, the gateway clock, the HTTP
// Date/Last-Modified headers and response dates can never be promoted into strict fresh evidence.
const NON_PUBLISHER_TIME_SOURCES = new Set(['url.pattern', 'gateway.clock', 'http.header.date', 'http.header.last-modified']);

export function publisherPublicationInstant(result) {
  const evidence = Array.isArray(result?.temporal_evidence) ? result.temporal_evidence : [];
  const record = evidence.find(item => item.kind === 'published_at' && item.value && !NON_PUBLISHER_TIME_SOURCES.has(item.source));
  if (!record) return null;
  const milliseconds = Date.parse(record.value);
  return Number.isFinite(milliseconds) ? milliseconds : null;
}

// Same five verdicts as timeRangeCompliance, but `within` is only returned when a publisher-sourced
// instant is proven inside the window. Unknown, URL-inferred, timezone-less and date-only evidence
// all stay `unverified`; a timestamp ahead of retrieval (clock skew / future date) is `unverified`,
// never silently treated as fresh.
export function strictTimeRangeCompliance(result, timeRange, retrievedAt = new Date().toISOString()) {
  const windowMs = TEMPORAL_WINDOW_MS[timeRange];
  const retrievedMs = Date.parse(retrievedAt);
  if (!windowMs || !Number.isFinite(retrievedMs)) return 'unverified';
  const instant = publisherPublicationInstant(result);
  if (instant === null) return 'unverified';
  if (instant > retrievedMs) return 'unverified';
  return instant >= retrievedMs - windowMs ? 'within' : 'outside';
}

export function prependPublishedEvidence(markdown, evidence) {
  if (!evidence?.published_at && !evidence?.published_on) return markdown;
  const record = evidence.temporal_evidence.find(item => item.kind === 'published_at');
  const value = evidence.published_at ?? evidence.published_on;
  const label = evidence.published_at ? 'timestamp' : 'date';
  return `> WAG publisher ${label}: ${value} (precision: ${record?.precision ?? 'unknown'}; metadata source: ${record?.source ?? 'unknown'})\n\n${markdown}`;
}
