import { JSDOM } from 'jsdom';

export const SCIENCENET_ARTICLE_PATH = /^\/htmlnews\/\d{4}\/\d{1,2}\/(\d+)\.shtm$/;

export function boundScienceNetPlaceholder(document, finalUrl, value) {
  if (value !== '[path]') return false;
  const url = new URL(finalUrl);
  if (url.origin !== 'https://news.sciencenet.cn') return false;
  const article = SCIENCENET_ARTICLE_PATH.exec(url.pathname);
  if (!article) return false;
  const [, id] = article;
  const fields = document.querySelectorAll('input#myurl[name="myurl"][type="hidden" i]');
  const discussions = document.querySelectorAll('a[href^="/html/comment.aspx?id="]');
  return fields.length === 1 && fields[0].getAttribute('value') === id
    && discussions.length === 1 && discussions[0].getAttribute('href') === `/html/comment.aspx?id=${id}`;
}

function boundCensusHomepageAlias(document, finalUrl, value) {
  const root = 'https://www.census.gov/';
  if (finalUrl !== root || value !== 'https://www.census.gov/content/census/en.html') return false;
  const canonical = document.querySelectorAll('link[rel~="canonical"]');
  return canonical.length === 1 && canonical[0].getAttribute('href') === root;
}

function boundKubernetesTranslation(document, finalUrl, value) {
  const localized = /^https:\/\/kubernetes\.io\/zh-cn(\/blog\/\d{4}\/\d{2}\/\d{2}\/[a-z0-9-]+)\/$/.exec(finalUrl);
  if (!localized || document.documentElement.lang.toLowerCase() !== 'zh-cn') return false;
  const [, article] = localized;
  const original = `https://www.kubernetes.dev${article}`;
  if (value !== original) return false;
  const canonical = document.querySelectorAll('link[rel~="canonical"]');
  const social = document.querySelectorAll('meta[property="og:url"]');
  const alternate = document.querySelectorAll('link[rel~="alternate"][hreflang="en" i]');
  return canonical.length === 1 && social.length === 1 && social[0].content === finalUrl
    && alternate.length === 1 && alternate[0].getAttribute('href') === `https://kubernetes.io${article}/`
    && [...document.querySelectorAll('main a[href]')].some(link => link.getAttribute('href') === original);
}

// This is an identity gate, not another date extractor. A declaration for another article
// cannot lend its proof to the acquired page; uncertainty fails closed for the whole sample.
export function mismatchedPageIdentity(html, finalUrl, normalize, { allowTranslatedCanonical = false } = {}) {
  const dom = new JSDOM(html, { url: finalUrl });
  try {
    const document = dom.window.document;
    const compare = value => {
      if (value && typeof value === 'object') value = value['@id'] ?? value.url;
      return typeof value === 'string' && normalize(new URL(value, finalUrl).href) !== finalUrl;
    };
    for (const node of document.querySelectorAll('link[rel~="canonical"], meta[property="og:url"]')) {
      const value = node.getAttribute('href') ?? node.getAttribute('content');
      // The translation may be indexed as text, while publication evidence still binds to the exact page.
      if (allowTranslatedCanonical && node.matches('link[rel~="canonical"]')
        && boundKubernetesTranslation(document, finalUrl, value)) continue;
      // The publisher's unexpanded OG placeholder is usable only with both
      // article ID markers. Real canonical and JSON-LD URLs still have to agree.
      if (node.matches('meta[property="og:url"]') && (
        boundScienceNetPlaceholder(document, finalUrl, value)
        // Both Census endpoints return the same homepage and declare the root canonical.
        || boundCensusHomepageAlias(document, finalUrl, value)
      )) continue;
      if (compare(value)) return true;
    }
    let count = 0;
    const visit = value => {
      if (++count > 1000) throw new Error();
      if (Array.isArray(value)) return value.some(visit);
      if (!value || typeof value !== 'object') return false;
      if (value.datePublished && [value.url, value['@id'], value.mainEntityOfPage].some(compare)) return true;
      return value['@graph'] ? visit(value['@graph']) : false;
    };
    for (const node of document.querySelectorAll('script[type="application/ld+json"]')) {
      let value;
      try { value = JSON.parse(node.textContent); } catch { continue; }
      if (visit(value)) return true;
    }
    return false;
  } finally { dom.window.close(); }
}
