import { createHash } from 'node:crypto';
import { normalizeUrlForDedup } from './evidence-metadata.mjs';
import { resolveNewsWindow } from './news-verified.mjs';
import { evaluateIndexedEvidence } from './spec82-evidence.mjs';
import { rankFusionCandidates, reciprocalRankScore } from './spec82-rrf.mjs';

// Initial offline weights. Production selection still requires a labeled corpus.
export const TIER_WEIGHT = Object.freeze({ T1: 1.10, T2: 1.05, T3: 1, T4: 0.95, T5: 0.85 });

function compareText(left, right) {
  return left < right ? -1 : left > right ? 1 : 0;
}

function publicationTime(evidence) {
  if (evidence?.published_at) return Date.parse(evidence.published_at);
  if (evidence?.published_on) return Date.parse(`${evidence.published_on}T00:00:00+08:00`);
  return Infinity;
}

function simhash(text, minimum) {
  if (typeof text !== 'string') return null;
  const characters = Array.from(text.normalize('NFKC').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ''));
  if (characters.length < minimum) return null;
  const shingles = new Set();
  for (let index = 0; index <= characters.length - 3; index++) {
    shingles.add(characters.slice(index, index + 3).join(''));
  }
  const counts = Array(64).fill(0);
  for (const shingle of shingles) {
    const hash = createHash('sha256').update(shingle).digest();
    for (let bit = 0; bit < counts.length; bit++) {
      counts[bit] += hash[bit >> 3] & (1 << (bit % 8)) ? 1 : -1;
    }
  }
  return counts.reduce((value, count, bit) => count > 0 ? value | (1n << BigInt(bit)) : value, 0n);
}

function similar(left, right, maximum) {
  if (left === null || right === null) return false;
  let difference = left ^ right;
  while (difference && maximum-- > 0) difference &= difference - 1n;
  return difference === 0n;
}

function publisherMetadata(sources) {
  const bySource = new Map();
  const byPublisher = new Map();
  for (const { source, publisher, tier } of sources) {
    if (typeof publisher !== 'string' || !publisher || publisher !== publisher.trim() || !Object.hasOwn(TIER_WEIGHT, tier)) {
      throw new TypeError('each source needs a registered publisher and tier');
    }
    if (byPublisher.has(publisher) && byPublisher.get(publisher) !== tier) {
      throw new TypeError('one publisher cannot have multiple tiers');
    }
    if (bySource.has(source) && bySource.get(source).publisher !== publisher) {
      throw new TypeError('one source cannot have multiple publishers');
    }
    byPublisher.set(publisher, tier);
    bySource.set(source, { publisher, tier, weight: TIER_WEIGHT[tier] });
  }
  return bySource;
}

function matchingGroup(groups, member) {
  return groups.find(items => items.every(item =>
    member.titles.some(title => item.titles.some(other => similar(title, other, 10)))
    && similar(member.bodyHash(), item.bodyHash(), 8)));
}

// Search reads retain only JSON-safe fingerprints in the bounded page cache.
// Do not cluster discovery snippets, navigation, or multi-article listings.
export function publisherFingerprint(document) {
  const articles = document.querySelectorAll('article, [itemprop="articleBody"], #js_content');
  const roots = [...articles].filter(node => !node.parentElement?.closest('article, [itemprop="articleBody"], #js_content'));
  if (roots.length !== 1 || roots[0].querySelector('article')) return null;
  const root = roots[0].cloneNode(true);
  root.querySelectorAll('aside, nav, footer, script, style, template, noscript, [hidden], [aria-hidden="true"]').forEach(node => node.remove());
  const headline = root.querySelector('h1') ?? (document.querySelectorAll('h1').length === 1 ? document.querySelector('h1') : null);
  const title = simhash(headline?.textContent.slice(0, 256), 6);
  if (title === null) return null;
  root.querySelectorAll('header, h1, time').forEach(node => node.remove());
  const text = root.textContent.trim();
  // Bound hashing cost without letting a shared long introduction stand in for the article.
  const middle = Math.floor(text.length / 2);
  const sample = text.length <= 4096 ? text :
    text.slice(0, 1024) + text.slice(middle - 1024, middle + 1024) + text.slice(-1024);
  const body = simhash(sample, 32);
  return body === null ? null : { title: title.toString(16), body: body.toString(16) };
}

export function publisherReprints(fingerprints) {
  const groups = [];
  for (const [url, fingerprint] of [...fingerprints].sort(([a], [b]) => compareText(a, b))) {
    if (![fingerprint?.title, fingerprint?.body].every(value => typeof value === 'string' && /^[a-f0-9]{1,16}$/.test(value))) continue;
    const member = { url, titles: [BigInt('0x' + fingerprint.title)], bodyHash: () => BigInt('0x' + fingerprint.body) };
    const group = matchingGroup(groups, member);
    if (group) group.push(member);
    else groups.push([member]);
  }
  return groups.filter(group => group.length > 1).map(group => group.map(item => item.url));
}

function articleMember(url, article, contributions, fingerprints, witness = null) {
  const cached = fingerprints?.get(article);
  if (cached) return { url, ...cached, contributions, witness };
  const titles = [simhash(article?.title, 6), simhash(article?.cluster_title, 6)].filter(hash => hash !== null);
  // Strict queries consider the entire retained archive. Most witnesses never
  // match a title. Cache even a null fingerprint for short or missing bodies.
  let hash;
  function bodyHash() {
    if (hash === undefined) hash = simhash(article?.body, 32);
    return hash;
  }
  if (article) fingerprints?.set(article, { titles, bodyHash });
  return { url, titles, bodyHash, contributions, witness };
}

function publicationFor(contribution, url, window, calendar) {
  // Only the trusted page reader supplies pageEvidence. Feed and provider dates
  // stay on the contribution as diagnostics and never determine the cluster date.
  const page = contribution.result.pageEvidence;
  const source = page?.source;
  if (!source?.url || normalizeUrlForDedup(source.url) !== url ||
      (source.canonical_url && normalizeUrlForDedup(source.canonical_url) !== url) ||
      page.publication_identity_validated === false) return null;
  const calendarEvidence = evaluateIndexedEvidence(page, calendar);
  const knownDate = ['verified', 'out_of_window'].includes(calendarEvidence.status);
  const jsonLd = /^html\.jsonld\[\d+\]\./.test(calendarEvidence.source ?? '');
  if (!knownDate || (jsonLd && page.publication_identity_validated !== true)) return null;
  return { orderedAt: publicationTime(calendarEvidence), contribution, evidence: evaluateIndexedEvidence(page, window) };
}

// Sources are ranked lists with a registered publisher ID and tier. Results
// carry canonicalizable URLs, article text and optional trusted page evidence.
export function reprintRankFusion(sources, window, {
  limit = 20, strict = false, witnesses = [], corpusOrder = [], preferredUrl, onEvaluated, fingerprints,
} = {}) {
  if (!Number.isInteger(limit) || limit < 0 || limit > 20 || typeof strict !== 'boolean') {
    throw new TypeError('expected an integer limit from 0 through 20 and a boolean strict flag');
  }
  const candidates = rankFusionCandidates(sources);
  const corpusRanks = new Map(corpusOrder.map((url, index) => [normalizeUrlForDedup(url), index + 1]));
  const preferred = !strict && preferredUrl ? normalizeUrlForDedup(preferredUrl) : null;
  const metadata = publisherMetadata([...sources, ...witnesses]);
  const calendar = resolveNewsWindow({ now: window.evaluated_at, window: 'calendar_today' });
  const groups = [];

  for (const candidate of candidates.sort((left, right) => compareText(left.url, right.url))) {
    const contributions = candidate.contributions.map(item => ({ ...item, ...metadata.get(item.source) }));
    const article = contributions.find(({ result }) => result.title && result.body)?.result;
    const member = articleMember(candidate.url, article, contributions, fingerprints);
    // Require agreement with every existing member so two weakly related endpoint
    // articles cannot be joined by a chain of pairwise matches.
    const group = matchingGroup(groups, member);
    if (group) group.push(member);
    else groups.push([member]);
  }

  const seen = new Set(candidates.map(candidate => candidate.url));
  const retained = witnesses.map(witness => {
    const parsed = new URL(witness.result.url);
    if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) {
      throw new TypeError('invalid witness URL');
    }
    return { url: normalizeUrlForDedup(parsed.href), witness };
  }).sort((left, right) => compareText(left.url, right.url) || compareText(left.witness.source, right.witness.source));
  const matches = [];
  for (const { url, witness } of retained) {
    if (seen.has(url)) continue;
    seen.add(url);
    const contribution = { ...witness, ...metadata.get(witness.source) };
    // A retained witness can constrain the publication date, but cannot start
    // a result cluster or earn reciprocal-rank credit.
    const member = articleMember(url, witness.result, [], fingerprints, contribution);
    // Avoid evaluating dates for unrelated archive pages. A group can only
    // grow, so a witness rejected by every ranked group cannot qualify later.
    if (!matchingGroup(groups, member)) continue;
    member.publication = publicationFor(contribution, url, window, calendar);
    matches.push(member);
  }
  // Two witnesses can match different headlines of the same ranked article
  // without matching each other. Admit the oldest supported date first, then
  // recheck all members to avoid joining articles through a weak chain.
  matches.sort((a, b) => (a.publication?.orderedAt ?? Infinity) - (b.publication?.orderedAt ?? Infinity)
    || b.witness.weight - a.witness.weight || compareText(a.url, b.url));
  for (const member of matches) {
    matchingGroup(groups, member)?.push(member);
  }

  const ranked = groups.map(members => {
    const credits = new Map();
    const publications = [];
    let corpusRank = Infinity;
    for (const member of members) {
      if (member.contributions.length) corpusRank = Math.min(corpusRank, corpusRanks.get(member.url) ?? Infinity);
      for (const contribution of member.contributions) {
        const { publisher, weight, score } = contribution;
        const weightedScore = weight * score;
        if (weightedScore > (credits.get(publisher)?.score ?? 0)) credits.set(publisher, { ...contribution, score: weightedScore });
        const publication = publicationFor(contribution, member.url, window, calendar);
        if (publication) publications.push({ ...publication, url: member.url });
      }
      if (member.publication) publications.push({ ...member.publication, url: member.url });
    }
    const publishers = [...credits.values()].sort((left, right) => compareText(left.publisher, right.publisher));
    const byDate = (left, right) => left.orderedAt - right.orderedAt ||
      right.contribution.weight - left.contribution.weight || compareText(left.url, right.url);
    const oldest = publications.sort(byDate)[0];
    const representative = oldest ?? members.flatMap(member => member.contributions.map(contribution => ({
      url: member.url, contribution,
    }))).sort((left, right) => right.contribution.weight - left.contribution.weight ||
      left.contribution.rank - right.contribution.rank || compareText(left.url, right.url))[0];
    return {
      url: representative.url,
      score: publishers.reduce((sum, item) => sum + item.score, 0) + reciprocalRankScore(corpusRank),
      contributors: publishers,
      representative_publisher: representative.contribution.publisher,
      representative_tier: representative.contribution.tier,
      publication: oldest?.evidence ?? null,
      status: oldest?.evidence.status ?? 'unknown',
      reprint_count: members.length - 1,
      members: members.map(({ url, contributions, witness }) => ({
        url, contributions,
        ...(witness ? { witness: { source: witness.source, publisher: witness.publisher, document_id: witness.result.document_id } } : {}),
      })),
    };
  });
  onEvaluated?.(ranked.map(item => item.status));
  return ranked.filter(item => !strict || item.status === 'verified')
    .sort((left, right) => Number(right.url === preferred) - Number(left.url === preferred) ||
      right.score - left.score ||
      TIER_WEIGHT[right.representative_tier] - TIER_WEIGHT[left.representative_tier] ||
      publicationTime(left.publication) - publicationTime(right.publication) ||
      compareText(left.url, right.url))
    .slice(0, limit);
}
