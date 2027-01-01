"""Exercise web, news and stock image adapters with synthetic responses only."""
import json
import unittest
from unittest.mock import patch
from urllib.parse import quote_plus
from uuid import UUID

from searx import settings
from searx.engines import engines, load_engine
from searx.network.protected import GuardedResponse


QUERY = "北京大学"
PAGE = "https://example.org/article"
DEDICATED = {"findborg", "fynd", "purili", "searchrockit", "searchzee", "startpagina", "tonline"}
CASES = {
    "findborg": ("www.findborg.com/apis/proxy.php?q={}&type=search",
                 {"data": {"web": {"results": [{"url": PAGE, "title": QUERY, "description": "Text"}]}}}),
    "purili": ("puri.li/api/search?q={}&page=1",
               {"results": [{"url": PAGE, "title": QUERY, "description": "Text"}]}),
    "searchrockit": ("searchrockit.com/results/web?q={}&p=1",
                     '<div class="results-list"><div class="result-item">'
                     '<a class="result-item--title" href="{url}">{title}</a>'
                     '<a class="result-item--desc">Text</a></div></div>'),
    "searchzee": ("searchzee.com/api/search?q={}&type=web&offset=0",
                  {"results": [{"url": PAGE, "title": QUERY, "summary": "Text"}]}),
    "startpagina": ("search.kompas.services/api/v2/search/web/?q={}&page_size=10&page=1",
                    {"results": [{"original_url": PAGE, "title": QUERY, "description": "Text"}],
                     "related_searches": []}),
    "tonline": ("suche.t-online.de/web?q={}&mandant=toi&dia=suche&ptl=std&page=1",
                '<div id="google_re"><div class="doc"><a href="{url}"><span class="tMMReshl">{title}</span>'
                '</a><div class="tMMRest">Text</div></div></div>'),
    "authentic": ("authentic.inbeta.cc/?q={}&p=0",
                  '<ol class="res"><li><a href="{url}">{title}</a><div class="s">Text</div></li></ol>'),
    "avalw": ("avalw.org/api/search?q={}&page=1&limit=10&tbm=all",
              {"results": [{"url": PAGE, "title": QUERY, "snippet": "Text"}]}),
    "cl0q": ("cl0q.com/search?q={}&limit=20&offset=0",
             {"results": [{"domain": "example.org/article", "title": QUERY, "description": "Text"}]}),
    "crowdview": ("crowdview-next-js.onrender.com/api/search-v3?query={}",
                  {"results": [{"link": PAGE, "title": QUERY, "snippet": "<b>Text</b>"}]}),
    "kozmonavt": ("kozmonavt.su/s?q={}",
                  '<div class="list"><section><a href="/?q=example.org/article">example.org</a>'
                  '<div class="info"><div class="title"><em>{title}</em></div></div>'
                  '<div class="snip">Text</div></section></div>'),
    "kukei": ("kukei.eu/?q={}",
              '<ul><li class="result-item-first-level"><a href="{url}"><h3>{title}</h3></a><p>Text</p></li></ul>'),
    "littlelayer": ("litterlayer.com/load_results/?q={}&page=1",
                    {"results": [{"url": PAGE, "title": QUERY, "description": "Text"}]}),
    "rawweb": ("api.rawweb.org/api/search?keyword={}&page=1&lang=*",
               {"data": [{"link": PAGE, "title": QUERY, "content": "<b>Text</b>"}]}),
    "unobtanium": ("unobtanium.rocks/search?search={}&page=0",
                   '<ul class="search-results"><li><a href="{url}"><b>{title}</b></a>'
                   '<p>Metadata</p><p>Text</p></li></ul>'),
    "searchch": ("search.ch/web/api/loadmore.html?path=/web/&q={}&page=1",
                 '<div class="www-feed-web-result"><a class="sl-gus-result-url" href="{url}">Link</a>'
                 '<a class="sl-gus-result-title">{title}</a><div class="sl-gus-result-body">Text</div></div>'),
    "xonaly": ("xonaly.com/?query={}",
               '<div class="results-block"><ul><li><div class="result-title"><a href="{url}">{title}</a></div>'
               '<p class="excerpt">Text</p></li></ul></div>'),
    "yioop": ("yioop.com/?q={}&limit=0&f=api",
              '<div class="result"><h2><a href="{url}">{title}</a></h2><p>Text</p></div>'),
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
    def test_sogou_image_state_without_trailing_semicolon(self):
        config = next(c for c in settings["engines"] if c["name"] == "sogou images")
        adapter = load_engine(dict(config, disabled=False, inactive=False))
        params = dict(pageno=1, method="GET")
        adapter.request(QUERY, params)
        self.assertEqual(params, dict(pageno=1, method="GET",
                                      url=f"https://pic.sogou.com/pics?query={quote_plus(QUERY)}&start=0"))
        card = dict(title=QUERY + " };", url=PAGE, oriPicUrl=PAGE + ".jpg", thumbUrl=PAGE + "-sm.jpg")
        state = json.dumps({"searchList": {"searchList": [card]}})
        body = "<script>window.__INITIAL_STATE__=" + state + "</script>"
        row, = adapter.response(GuardedResponse(200, text=body))
        self.assertEqual((row["title"], row["url"], row["img_src"], row["thumbnail_src"]),
                         (card["title"], PAGE, card["oriPicUrl"], card["thumbUrl"]))
        with self.assertRaises(ValueError):
            adapter.response(GuardedResponse(200, text="<html></html>"))

    def test_day_news_requests_and_publication_precision(self):
        def adapter(name):
            config = next(row for row in settings["engines"] if row["name"] == name)
            return load_engine(dict(config, disabled=False, inactive=False))

        def request(engine, window):
            params = dict(time_range=window, pageno=1, method="GET", cookies={}, headers={},
                          searxng_locale="zh-CN", safesearch=1)
            engine.request(QUERY, params)
            self.assertEqual(params["method"], "GET")
            return params.get("url")

        # A time-range flag can mean only month and year.
        italian = adapter("il post")
        self.assertTrue(italian.time_range_support)
        self.assertTrue(request(italian, "month"))
        self.assertFalse(request(italian, "day"))
        for name in ("brave.news", "qwant news"):
            with self.subTest(name=name):
                self.assertFalse(adapter(name).time_range_support)

        findborg = adapter("findborg news")
        self.assertEqual(request(findborg, "day"),
                         f"https://www.findborg.com/apis/proxy.php?q={quote_plus(QUERY)}&type=news&time=day")
        for age, expected in (("2026-12-31T10:30:00+00:00", "2026-12-31T10:30:00+00:00"),
                              ("3 hours ago", None), (None, None)):
            with self.subTest(age=age):
                hit = dict(url=PAGE, title=QUERY, description="Text", age=age)
                row, = findborg.response(GuardedResponse(200, json={"data": {"results": [hit]}}))
                self.assertEqual((row.url, row.title), (PAGE, QUERY))
                self.assertEqual(row.publishedDate.isoformat() if row.publishedDate else None, expected)

        tonline = adapter("tonline news")
        self.assertEqual(request(tonline, "day"),
                         f"https://suche.t-online.de/news?q={quote_plus(QUERY)}&mandant=toi&dia=suche&ptl=std&age=d&page=1")
        body = (f'<div id="portal_re"><div class="doc"><a class="tMMReshl" href="{PAGE}">{QUERY}</a>'
                '<div class="tMMRest">Text</div></div></div>')
        row, = tonline.response(GuardedResponse(200, text=body))
        self.assertEqual((row.url, row.title, row.publishedDate), (PAGE, QUERY, None))

    def test_yacy_general_and_images_share_the_configured_endpoint(self):
        configs = {c["name"]: c for c in settings["engines"] if c["engine"] == "yacy"}
        web = load_engine(dict(configs["yacy"], disabled=False))
        images = load_engine(dict(configs["yacy images"], disabled=False))
        asset = "https://example.org/picture.jpg"
        with patch.dict(engines, {"yacy": web}):
            for adapter, kind in ((web, "text"), (images, "image")):
                with self.subTest(kind=kind):
                    params = dict(pageno=2, language="zh-CN", method="GET")
                    adapter.request(QUERY, params)
                    self.assertEqual(params["method"], "GET")
                    self.assertNotIn("curl_options", params)
                    self.assertEqual(params["url"], "https://yacy.searchlab.eu/yacysearch.json?"
                                     f"query={quote_plus(QUERY)}&startRecord=10&maximumRecords=10"
                                     f"&contentdom={kind}&resource=global&lr=lang_zh")
                    self.assertEqual(adapter.response(GuardedResponse(200, json={"channels": []})), [])
                    item = dict(link=PAGE, title=QUERY, description="<b>Text</b>", image=asset)
                    row, = adapter.response(GuardedResponse(200, json={"channels": [{"items": [item]}]}))
                    self.assertEqual((row["url"], row["title"]), (PAGE, QUERY))
                    if kind == "image":
                        self.assertEqual((row["template"], row["img_src"]), ("images.html", asset))
                    else:
                        self.assertEqual(row["content"], "Text")

    def test_stock_image_adapters(self):
        thumb = "https://example.org/thumb.jpg"
        large = "https://example.org/large.jpg"
        photo = dict(id="7", title="mountain", description="", width=800, height=600,
                     uploader={"displayName": "A"}, urls={"size_1": thumb, "size_2": large})
        cases = [
            ("shopify stock", "https://www.shopify.com/stock-photos/photos/search?q=mountain&page=1",
             '<div class="js-masonry-grid"><div><a class="photo-tile" href="/stock-photos/photos/snow-peak">'
             f'<img class="photo-card__image" src="{thumb}"></a><p class="photo-tile__title">mountain</p></div></div>',
             "https://www.shopify.com/stock-photos/photos/snow-peak", thumb,
             "https://www.shopify.com/stock-photos/photos/snow-peak/download?quality=premium"),
            ("1x", "https://1x.com/backend/search.php?q=mountain",
             '<data><![CDATA[<a href="/photo/7"><img src="/peak.jpg">mountain</a>]]></data>',
             "https://1x.com/photo/7", "https://gallery.1x.com/peak.jpg", "https://gallery.1x.com/peak.jpg"),
            ("500px", "https://api-neo.500px.com/graphql",
             {"data": {"searchResource": {"edges": [{"node": photo}]}}},
             "https://500px.com/photo/7", thumb, large),
            ("unsplash", "https://unsplash.com/napi/search/photos?query=mountain&page=1&per_page=20",
             {"results": [{"links": {"html": PAGE}, "alt_description": "mountain",
                           "urls": {"thumb": thumb, "regular": large + "?ixid=tracking&w=800"}}]},
             PAGE, thumb, large + "?w=800"),
            ("stocksnap", "https://stocksnap.io/api/search-photos/mountain/relevance/desc/1",
             {"results": [dict(keywords=["peak"], img_id="7", tags="mountain", img_width=800, img_height=600)]},
             "https://stocksnap.io/photo/peak-7", "https://cdn.stocksnap.io/img-thumbs/280h/7.jpg",
             "https://cdn.stocksnap.io/img-thumbs/960w/7.jpg"),
            ("picjumbo", "https://picjumbo.com/search/mountain/page/1",
             f'<div class="photo_query"><div class="photo_item"><a class="image" href="{PAGE}">'
             f'<img class="image" src="{thumb}?w=200"></a><h3>mountain</h3></div></div>',
             PAGE, thumb + "?w=200", thumb + "?w=10000&quality=100"),
        ]
        for name, target, fixture, page, small, image in cases:
            with self.subTest(engine=name):
                cfg = next(row for row in settings["engines"] if row["name"] == name)
                engine = load_engine(dict(cfg, disabled=False, inactive=False))
                self.assertIn("stock images", engine.categories)
                params = dict(pageno=1, headers={}, cookies={}, method="GET")
                engine.request("mountain", params)
                self.assertEqual(params["url"], target)
                self.assertEqual(params["method"], "POST" if name == "500px" else "GET")
                if name == "500px":
                    self.assertEqual(params["json"]["variables"]["keyword"], "mountain")
                response = (GuardedResponse(200, text=fixture) if isinstance(fixture, str)
                            else GuardedResponse(200, json=fixture))
                row, = engine.response(response)
                keys = ("title", "url", "thumbnail_src", "img_src")
                values = tuple(row[k] if isinstance(row, dict) else getattr(row, k) for k in keys)
                self.assertEqual(values, ("mountain", page, small, image))

    def test_disabled_adapters(self):
        for name, (target, fixture) in CASES.items():
            with self.subTest(engine=name):
                cfg = next(row for row in settings["engines"] if row["name"] == name)
                generic = "xpath" if isinstance(fixture, str) else "json_engine"
                self.assertEqual(cfg["engine"], name if name in DEDICATED or name == "kozmonavt" else generic)
                engine = load_engine(dict(cfg, disabled=False, inactive=False))
                self.assertFalse(engine.disabled)
                self.assertIn("general", engine.categories)
                params = dict(searxng_locale="zh-CN", language="zh-CN", pageno=1, time_range=None,
                              headers={}, cookies={}, safesearch=1, method="GET")
                engine.request(QUERY, params)
                self.assertEqual(params["method"], "GET")
                self.assertEqual(params["url"], "https://" + target.format(quote_plus(QUERY)))
                self.assertEqual(params["headers"], {"X-Requested-With": "XMLHttpRequest"} if name == "littlelayer" else {})
                if name == "searchzee":
                    self.assertEqual(set(params["cookies"]), {"szs"})
                    self.assertEqual(UUID(params["cookies"]["szs"]).version, 4)
                else:
                    expected = {"yioopbiscuit": "something-that-looks-random"} if name == "yioop" else {}
                    self.assertEqual(params["cookies"], expected)
                for key in ("data", "json", "impersonate", "curl_options"):
                    self.assertFalse(params.get(key), key)
                if isinstance(fixture, str):
                    response = GuardedResponse(200, text=fixture.format(url=PAGE, title=QUERY))
                else:
                    response = GuardedResponse(200, json=fixture)
                rows = engine.response(response)
                actual = ([(r.url, r.title, r.content) for r in rows] if name in DEDICATED
                          else [(r["url"], r["title"], r["content"]) for r in rows])
                self.assertEqual(actual, [(PAGE, QUERY, "Text")])


if __name__ == "__main__":
    unittest.main()
