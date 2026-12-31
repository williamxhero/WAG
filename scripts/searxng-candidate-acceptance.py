"""Exercise disabled general search adapters with synthetic responses only."""
import unittest
from urllib.parse import quote_plus

from searx import settings
from searx.engines import load_engine
from searx.network.protected import GuardedResponse


QUERY = "北京大学"
PAGE = "https://example.org/article"
CASES = {
    "abcnyheter": ("startsiden.abcnyheter.no/sok/?q={}&page=1",
                   '<ul class="results__list"><li class="result"><a href="{url}"><h3>{title}</h3></a>'
                   '<div>Text</div></li></ul>'),
    "fastbot": ("fastbot.de/search?q={}",
                '<section class="organic-results"><div class="result-item"><a href="{url}">{title}</a>'
                '<div class="snippet">Text</div></div></section>'),
    "fynd": ("fynd.bot/?search={}&offset=0&safe=1",
             '<div class="result-item"><a href="{url}"><div class="title-line">{title}</div></a>'
             '<div class="description">Text</div></div>'),
    "reloado": ("reloado.com/search?q={}&page=1",
                '<div class="result-item"><div class="result-title"><a href="{url}">{title}</a></div>'
                '<div class="result-excerpt">Text</div></div>'),
    "searchmysite": ("searchmysite.net/search/?q={}&page=1",
                     '<div class="search-result"><a class="result-link" href="{url}">'
                     '<span class="result-title-txt">{title}</span></a><p id="result-hightlight">Text</p></div>'),
    "zapmeta": ("www.zapmeta.com/search?q={}&pg=",
                '<article class="organic-results-item"><h2><a href="{url}">{title}</a></h2><p>Text</p></article>'),
    "encyclosearch": ("encyclosearch.org/encyclosphere/search?q={}&page=1&resultsPerPage=15",
                      {"Results": [{"SourceURL": PAGE, "Title": QUERY, "Description": "Text"}]}),
    "wiby": ("wiby.me/json/?q={}&p=1", [{"URL": PAGE, "Title": QUERY, "Snippet": "Text"}]),
}


class CandidateTests(unittest.TestCase):
    def test_disabled_adapters(self):
        for name, (target, fixture) in CASES.items():
            with self.subTest(engine=name):
                cfg = next(row for row in settings["engines"] if row["name"] == name)
                self.assertEqual(cfg["engine"], "fynd" if name == "fynd" else "xpath" if isinstance(fixture, str) else "json_engine")
                engine = load_engine(dict(cfg, disabled=False, inactive=False))
                self.assertFalse(engine.disabled)
                self.assertIn("general", engine.categories)
                params = dict(searxng_locale="zh-CN", language="zh-CN", pageno=1, time_range=None,
                              headers={}, cookies={}, safesearch=1, method="GET")
                engine.request(QUERY, params)
                self.assertEqual(params["method"], "GET")
                self.assertEqual(params["url"], "https://" + target.format(quote_plus(QUERY)))
                for key in ("headers", "cookies", "data", "json", "impersonate", "curl_options"):
                    self.assertFalse(params.get(key), key)
                if isinstance(fixture, str):
                    response = GuardedResponse(200, text=fixture.format(url=PAGE, title=QUERY))
                else:
                    response = GuardedResponse(200, json=fixture)
                rows = engine.response(response)
                self.assertEqual([(r.url, r.title, r.content) if name == "fynd" else (r["url"], r["title"], r["content"]) for r in rows], [(PAGE, QUERY, "Text")])


if __name__ == "__main__":
    unittest.main()
