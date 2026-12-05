import { JSDOM } from 'jsdom';

// This is an identity gate, not another date extractor. A declaration for another article
// cannot lend its proof to the acquired page; uncertainty fails closed for the whole sample.
export function mismatchedPageIdentity(html, finalUrl, normalize) {
  const dom = new JSDOM(html, { url: finalUrl });
  try {
    const document = dom.window.document;
    const compare = value => {
      if (value && typeof value === 'object') value = value['@id'] ?? value.url;
      return typeof value === 'string' && normalize(new URL(value, finalUrl).href) !== finalUrl;
    };
    for (const node of document.querySelectorAll('link[rel~="canonical"], meta[property="og:url"]')) {
      if (compare(node.getAttribute('href') ?? node.getAttribute('content'))) return true;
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
