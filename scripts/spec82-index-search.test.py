"""Run the complete local snapshot-to-strict-search path with synthetic publishers."""

from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from spec82_index import OfflineIndex
from spec82_query_expansion import query_variants


SCRIPTS = Path(__file__).resolve().parent
NOW = "2026-10-13T04:00:00Z"
CIRCULATED = "市交通部门公布城际铁路项目的首轮站点安排，建设范围包括老城与新区之间的通勤走廊。项目说明同时列出了施工阶段、换乘方案以及后续公开征求意见的时间。"


class LocalSearchTests(unittest.TestCase):
    def test_supply_audit_preserves_scoring_and_strict_source_and_release_constraints(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            db, registry, plan = root / "index.sqlite", root / "publishers.json", root / "plan.json"
            registry.write_text(json.dumps({key: {"publisher": key, "tier": "T1"} for key in ("current", "old")}))
            phrase = "satellite cloud mapping"
            with closing(OfflineIndex(db, "pretokenized")) as index:
                index.ingest([
                    {"document_id": key, "canonical_url": f"https://{key}.example/", "title": title,
                     "body": "Cloud data", "source_id": key, "source_tier": "T1",
                     "html": f'<meta name="pubdate" content="2026-10-{day}T03:00Z">', "retrieved_at": NOW}
                    for key, title, day in [("current", phrase, "13"), ("old", "Satellite imagery", "10")]
                ], NOW)
            row = {"language": "en", "category": "general", "query": phrase, "expected": []}
            plan.write_text(json.dumps({"queries": [
                {**row, "id": "all"},
                {**row, "id": "strict", "category": "strict_day"},
                {**row, "id": "filtered", "source": "current"},
                {**row, "id": "missing", "query": "GitHub acme/satellite release v1.2.3"},
                {**row, "id": "enough", "query": "Cloud data"},
            ]}))
            command = [sys.executable, "-B", SCRIPTS / "spec82-index-acceptance.py", "--plan", plan,
                       "--database", db, "--publishers", registry, "--now", NOW, "--ascii-fallback",
                       "--release-lookup", "--field-fallback", "--portal-ranking"]
            control = json.loads(subprocess.check_output(command, timeout=40))
            report = json.loads(subprocess.check_output([*command, "--audit-publishers"], timeout=40))
            audit = {item["id"]: item for item in report.pop("publisher_audit")}
            self.assertEqual(report, control)
            self.assertEqual(set(audit), {"all", "strict", "filtered", "missing"})
            self.assertEqual(audit["all"]["candidate_publishers"], 2)
            self.assertEqual(audit["all"]["top10_publishers"], 2)
            self.assertEqual(audit["strict"]["candidate_publishers"], 2)
            self.assertEqual(audit["strict"]["top20_publishers"], 1)
            self.assertEqual(audit["filtered"]["candidate_publishers"], 1)
            self.assertEqual(audit["missing"]["candidates"], 0)
            self.assertNotIn("example", json.dumps(audit))

    def test_later_candidate_is_a_witness_before_earning_rank_credit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            db, registry = root / "index.sqlite", root / "publishers.json"
            registry.write_text(json.dumps({key: {"publisher": key, "tier": "T1"} for key in ("copy", "old")}))
            with closing(OfflineIndex(db, "pretokenized")) as index:
                index.ingest([
                    {"document_id": key, "canonical_url": f"https://{key}.example/", "title": "城市轨道交通建设计划",
                     "body": CIRCULATED + suffix, "source_id": key, "source_tier": "T1",
                     "html": f'<meta name="pubdate" content="2026-10-{day}T03:00Z">', "retrieved_at": NOW}
                    for key, suffix, day in [("copy", "快讯", "13"), ("old", "", "10")]
                ], NOW)
                self.assertEqual([r["document_id"] for r in index.candidates("意见的时间快讯", NOW)], ["copy"])
            command = [sys.executable, "-B", SCRIPTS / "spec82-index-search.py", "--database", db,
                       "--publishers", registry, "--gateway", "--strict", "--han-fallback", "--now", NOW]
            report = json.loads(subprocess.check_output(command, input=json.dumps("意见的时间快讯").encode(), timeout=30))
            self.assertEqual(report["results"], [])
            self.assertEqual(report["recall_mode"], "han_fallback")
            self.assertEqual(report["counts"]["stale_count"], 1)

    def test_strict_fallback_after_stale_phrase_preserves_source_and_valid_phrase_priority(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            db, registry = root / "index.sqlite", root / "publishers.json"
            registry.write_text(json.dumps({key: {"publisher": key, "tier": "T1"} for key in ("old", "fresh")}))
            query = "satellite cloud mapping"
            documents = [
                {"document_id": key, "canonical_url": f"https://{key}.example/", "title": title,
                 "body": "Cloud data", "source_id": source, "source_tier": "T1",
                 "html": f'<meta name="pubdate" content="2026-10-{day}T03:00Z">', "retrieved_at": NOW}
                for key, title, source, day in [("archive", query, "old", "10"),
                                                ("topic", "Satellite imagery", "fresh", "13"),
                                                ("exact", query, "fresh", "13")]]
            command = [sys.executable, "-B", SCRIPTS / "spec82-index-search.py", "--database", db,
                       "--publishers", registry, "--now", NOW, "--ascii-fallback"]

            def search(*options):
                report = json.loads(subprocess.check_output([*command, *options], input=json.dumps(query).encode(), timeout=30))
                return report["recall_mode"], [row["url"] for row in report["results"]]

            with closing(OfflineIndex(db, "pretokenized")) as index:
                index.ingest(documents[:2], NOW)
                self.assertEqual(search("--query", query), ("phrase", ["https://archive.example/"]))
                self.assertEqual(search("--strict", "--gateway", "--source", "old"), ("phrase", []))
                self.assertEqual(search("--strict", "--gateway"), ("ascii_fallback", ["https://topic.example/"]))
                strict_search = runpy.run_path(str(SCRIPTS / "spec82-index-search.py"))["strict_search"]
                args = SimpleNamespace(query=query, source=None, strict=True, gateway=True, release_lookup=False,
                                       ascii_fallback=True, field_fallback=True, han_fallback=False,
                                       corpus_rank=True, window="rolling_24h", limit=20)
                with patch.object(index, "retained_documents", wraps=index.retained_documents) as scan, \
                        patch.object(subprocess, "run", wraps=subprocess.run) as bridge:
                    report = strict_search(index, args, json.loads(registry.read_text()), NOW, [query], {}, ())
                    scan.assert_called_once()
                    bridge.assert_called_once()
                    self.assertEqual(report["counts"], {"candidate_count": 2, "unknown_count": 0, "stale_count": 1})
                    self.assertEqual(report["results"][0]["url"], "https://topic.example/")
                index.ingest(documents[2:], NOW)
                self.assertEqual(search("--strict", "--gateway"), ("phrase", ["https://exact.example/"]))

    def test_strict_gateway_uses_oldest_compatible_witness_before_truncation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            db, registry = root / "index.sqlite", root / "publishers.json"
            main, alternate = "城市轨道交通建设计划正式发布", "市政年度规划审议通过并进入执行阶段"
            documents = []
            for name, title, stamp in (("copy", main, "13T03"), ("a", alternate, "13T01"), ("z", main, "10T01")):
                documents.append({"document_id": name, "canonical_url": f"https://{name}.example/news",
                                  "source_id": name, "source_tier": "T1", "title": title, "body": CIRCULATED,
                                  "html": f'<meta name="pubdate" content="2026-10-{stamp}:00:00Z">',
                                  "retrieved_at": NOW})
            documents[0].update(cluster_title=alternate, body=CIRCULATED + "快讯")
            registry.write_text(json.dumps({key: {"publisher": key, "tier": "T1"} for key in ("copy", "a", "z")}))
            command = [sys.executable, "-B", SCRIPTS / "spec82-index-search.py", "--database", db,
                       "--publishers", registry, "--gateway", "--strict", "--limit", "1", "--now", NOW]
            def search():
                return json.loads(subprocess.check_output(command, input=json.dumps("快讯").encode(), timeout=30))

            with closing(OfflineIndex(db, "pretokenized")) as index:
                index.ingest(documents[:2], NOW)
                self.assertEqual(search()["results"][0]["publisher"], "a")
                index.ingest(documents[2:], NOW)
                result = search()
                self.assertEqual(result["results"], [])
                self.assertEqual(result["counts"], {"stale_count": 1, "unknown_count": 0, "candidate_count": 1})

    def test_information_home_and_original_document_directory_require_bound_hints(self):
        home = "https://ocb.example/"
        catalog = "https://council.example/library/"
        english = "OCB official oceans and climate information"
        chinese = "海湾市发布的政策和条例到哪里查原文"
        description = '<meta property="og:site_name" content="OCB"><meta name="description" content="Oceans and climate data">'
        first = '<a href="/policy"><img aria-label="海湾市政策库"></a>'
        second = '<a href="https://search.council.example/rules"><img alt="地区条例库"></a>'
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "index.sqlite"
            registry = Path(folder) / "publishers.json"
            registry.write_text(json.dumps({s: {"publisher": s, "tier": "T3"} for s in ("city", "sea")}))

            def item(key, url, html, title="政策服务", source="city"):
                return {"document_id": key, "canonical_url": url, "title": title, "body": "Reading room",
                        "html": html, "source_id": source, "source_tier": "T3"}

            with closing(OfflineIndex(database, "pretokenized")) as index:
                index.ingest([
                    item("home", home, description, "OCB", "sea"),
                    item("directory", catalog, first + second),
                    item("foreign", "https://council.example/other/", first + second.replace("example/", "example.evil/")),
                    item("hidden", "https://council.example/archive/", first + "<div hidden>" + second + "</div>"),
                    item("style", "https://council.example/old/", first + '<div style="display:none">' + second + "</div>"),
                    item("same", "https://council.example/same/", first + '<a href="/policy#r"><img alt="地区条例库"></a>'),
                    item("article", catalog + "story/", first + second),
                    item("wrong", "https://council.example/news/", '<link rel="canonical" href="/different">' + first + second),
                    item("unrelated", "https://council.example/index/", first + second, "城市要闻"),
                    item("neighbor", "https://east.example/", first.replace("海湾市", "东海湾市") + second),
                    item("office", "https://office.example/", first.replace("海湾市", "海湾市财政局") + second),
                    item("finance", "https://finance.example/", first.replace("政策库", "财政局财政库") + second, "财政服务"),
                    item("learning", "https://learning.example/", first + second.replace("地区条例库", "非条例学习库")),
                    item("mirror", "https://mirror.example/", description, "OCB"),
                    item("conflict", "https://ocb.example.org/", description * 2, "OCB"),
                ], NOW)
                self.assertEqual(index.get("directory")["body"], "Reading room")
                for key in ("foreign", "hidden", "style", "same", "article", "wrong"):
                    self.assertNotIn("地区条例库", index.get(key).get("portal_hints", {}).get("labels", []))
                for query in (english.replace("climate", "storms"), chinese.replace("海湾市", "星光市"),
                              chinese.replace("条例", "通知"), chinese.replace("条例", "政策"),
                              chinese.replace("政策", "财政")):
                    self.assertIsNone(index.official_portal(query, NOW, {}))
                self.assertIsNone(index.official_portal(english, "2030-01-01T00:00:00Z", {}))

            def search(query, *options):
                return json.loads(subprocess.check_output([
                    sys.executable, str(SCRIPTS / "spec82-index-search.py"), "--database", str(database),
                    "--publishers", str(registry), "--now", NOW, "--query", query, *options,
                ], timeout=30))

            for phrase, expected, other in ((english, home, "city"), (chinese, catalog, "sea")):
                self.assertEqual(search(phrase, "--portal-ranking")["preferred_portal"], expected)
                for flags in ((), ("--portal-ranking", "--strict"), ("--portal-ranking", "--source", other)):
                    self.assertNotIn("preferred_portal", search(phrase, *flags))
            with closing(OfflineIndex(database, "pretokenized")) as index:
                index.ingest([item("tie", "https://ocb.example.net/", description, "OCB")], NOW)
                self.assertIsNone(index.official_portal(english, NOW, {}))

    def test_gateway_pins_documents_before_reading_registry_during_source_addition(self):
        begin = runpy.run_path(str(SCRIPTS / "spec82-index-search.py"))["begin_query"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database = root / "index.sqlite"
            registry = root / "publishers.json"
            initial = {"city": {"publisher": "city", "tier": "T1"}}
            updated = {**initial, "rail": {"publisher": "rail", "tier": "T2"}}
            registry.write_text(json.dumps(initial))
            with closing(OfflineIndex(database, "pretokenized")) as writer:
                writer.db.execute("PRAGMA journal_mode=WAL").fetchone()

                def add_source(encoding):
                    old = registry.read_text(encoding=encoding)
                    registry.write_text(json.dumps(updated))
                    writer.ingest([{"document_id": "rail", "canonical_url": "https://rail.example/news",
                                    "title": "rail", "body": "new line", "source_id": "rail", "source_tier": "T2",
                                    "registered_publisher": "rail", "html": "<main>new line</main>"}], NOW)
                    return old

                with closing(OfflineIndex(database, "pretokenized", read_only=True)) as reader:
                    self.assertEqual(begin(reader, SimpleNamespace(read_text=add_source), NOW, True), initial)
                    self.assertIsNone(reader.get("rail"))
                with closing(OfflineIndex(database, "pretokenized", read_only=True)) as reader:
                    self.assertEqual(begin(reader, registry, NOW, True), updated)
                    self.assertEqual(reader.get("rail")["registered_publisher"], "rail")

    def test_english_expansions_share_twenty_slots_by_rank_before_fusion(self):
        recall = runpy.run_path(str(SCRIPTS / "spec82-index-search.py"))["recall"]
        args = SimpleNamespace(query="原词", release_lookup=False, source=None, strict=False,
                               ascii_fallback=True, han_fallback=False)
        variants = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta"]

        def lookup(text, now, source):
            if text == args.query:
                return []
            return [{"document_id": "shared"}] + [{"document_id": f"{text}-{i}"} for i in range(19)]

        index = SimpleNamespace(candidates=lambda text, now: [], ascii_fallback=lookup)
        rows, mode = recall(index, args, [args.query, *variants], NOW)
        self.assertEqual(mode, "ascii_fallback")
        expected = ["shared", *(f"{name}-{i}" for i in range(3) for name in variants), "alpha-3"]
        self.assertEqual([row["document_id"] for row in rows], expected)

    def test_english_expansions_use_independent_ascii_fallback_and_strict_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            database = root / "index.sqlite"
            registry = root / "publishers.json"
            expansion = root / "terms.json"
            registry.write_text(json.dumps({k: {"publisher": k, "tier": "T1"} for k in ("docs", "news")}))
            expansion.write_text(json.dumps({
                "technology": {"云图观测": "cloud satellite mapping", "云层观测": "cloud satellite lunar terrain"},
                "aliases": [["星图资料", "cloud satellite mapping", "lunar atlas survey"]],
            }))
            with closing(OfflineIndex(database, "pretokenized")) as index:
                index.ingest([
                    {"document_id": key, "canonical_url": f"https://{key}.example/",
                     "title": title, "body": body, "source_id": source, "source_tier": "T1",
                     "html": f'<meta name="pubdate" content="{date}">'}
                    for key, title, body, source, date in [
                        ("cloud", "Satellite imagery", "Cloud data", "docs", "2026-10-13T03:00Z"),
                        ("moon", "Lunar terrain", "Satellite atlas imagery", "news", "2026-10-10T03:00Z"),
                        ("mixed", "Atlas software", "Cloud computing", "news", "2026-10-13T03:00Z"),
                    ]
                ], NOW)

            def search(text, *flags):
                report = json.loads(subprocess.check_output([
                    sys.executable, str(SCRIPTS / "spec82-index-search.py"), "--database", str(database),
                    "--publishers", str(registry), "--now", NOW, "--query", text,
                    "--expansion-config", str(expansion), *flags,
                ], timeout=30))
                return {row["url"] for row in report["results"]}

            cloud, moon = "https://cloud.example/", "https://moon.example/"
            self.assertEqual(search("云图观测"), set())
            self.assertEqual(search("云图观测", "--ascii-fallback"), {cloud})
            self.assertEqual(search("星图资料", "--ascii-fallback"), {cloud, moon})
            self.assertEqual(search("星图资料", "--ascii-fallback", "--strict"), {cloud})
            self.assertEqual(search("星图资料", "--ascii-fallback", "--source", "news"), {moon})
            self.assertEqual(search("星图资料使用须知", "--ascii-fallback"), set())
            # The old document clears the ASCII threshold (3/4), but only
            # the field fallback also finds today's verified document (2/4).
            self.assertEqual(search("云层观测", "--ascii-fallback", "--field-fallback", "--strict"), {cloud})

    def test_field_fallback_combines_languages_and_keeps_source_and_date_filters(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            registry = root / "publishers.json"
            database = root / "index.sqlite"
            registry.write_text(json.dumps({key: {"publisher": key, "tier": "T1"} for key in ["docs", "news"]}),
                                encoding="utf-8")
            with closing(OfflineIndex(database, "pretokenized")) as index:
                index.ingest([
                    {"document_id": name, "canonical_url": f"https://{name}.example/reference", "title": title,
                     "body": body, "source_id": source, "source_tier": "T1",
                     "html": f'<meta name="pubdate" content="{date}">'}
                    for name, title, body, source, date in [
                        ("manual", "Sable 演算手冊", "完整的參數參考。", "docs", "2026-10-13T03:00Z"),
                        ("story", "框架更新紀要", "其他框架更新與 Sable 的演算兼容狀況。", "news", "2026-10-13 03:00"),
                        ("obsolete", "Sable 演算手冊附錄", "舊版的參數。", "docs", "2026-01-01T03:00Z"),
                        ("single", "Sable 工作室", "遊戲開發團隊介紹。", "news", "2026-10-13T03:00Z"),
                    ]
                ], NOW)

            def search(query, *options):
                report = json.loads(subprocess.check_output([
                    sys.executable, str(SCRIPTS / "spec82-index-search.py"), "--database", str(database),
                    "--publishers", str(registry), "--now", NOW, "--query", query,
                    "--ascii-fallback", "--han-fallback", *options,
                ], timeout=30))
                return report["recall_mode"], [x["url"] for x in report["results"]]

            query = "在哪查 Sable 演算的文件"
            manual = "https://manual.example/reference"
            story = "https://story.example/reference"
            self.assertEqual(search(query), ("empty", []))
            self.assertEqual(search(query, "--field-fallback"), ("field_fallback", [manual, story]))
            self.assertEqual(search(query, "--field-fallback", "--strict"), ("field_fallback", [manual]))
            self.assertEqual(search(query, "--field-fallback", "--source", "news"), ("field_fallback", [story]))
            self.assertEqual(search("Sable 罕見病原史", "--field-fallback"), ("empty", []))
            self.assertEqual(search("Sable 演算手冊", "--field-fallback")[0], "phrase")

    def test_strict_ascii_recall_omits_publication_boilerplate_and_filters_by_page_date(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            registry = root / "publishers.json"
            database = root / "index.sqlite"
            registry.write_text('{"science": {"publisher": "science", "tier": "T1"}}', encoding="utf-8")
            title = "Riverside Observatory volunteers mapped Comet Sparrow"
            url = "https://science.example/observatory/comet-sparrow"
            with closing(OfflineIndex(database, "pretokenized")) as index:
                index.ingest([
                    {"document_id": label, "canonical_url": url + suffix, "title": title + suffix,
                     "body": f"Comet Sparrow {label} observation notes", "source_id": "science", "source_tier": "T1",
                     "html": f'<meta name="pubdate" content="{published}">'}
                    for label, suffix, published in [("current", "", "2026-10-13T03:00Z"),
                                                     ("old", "-archive", "2026-10-10T03:00Z"),
                                                     ("unverified", "-preview", "2026-10-13 03:00")]
                ], NOW)
            cmd = [sys.executable, str(SCRIPTS / "spec82-index-search.py"), "--database", str(database),
                   "--publishers", str(registry), "--now", NOW, "--ascii-fallback",
                   "--query=Riverside Observatory bulletin update published today on how volunteers mapped Comet Sparrow"]
            normal = json.loads(subprocess.check_output(cmd, timeout=30))
            self.assertEqual(normal["results"], [])
            strict = json.loads(subprocess.check_output(cmd + ["--strict"], timeout=30))
            self.assertEqual([(x["url"], x["status"]) for x in strict["results"]], [(url, "verified")])

    def test_portal_ranking_keeps_news_candidates_and_checks_identity_and_scope(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            registry = root / "publishers.json"
            database = root / "index.sqlite"
            insurance_home = "https://insurance.example/"
            insurance_article = "https://insurance.example/new-rules"
            insurance_query = "海湾医保局官网发布的2026年参保缴费新规原文"
            registry.write_text(json.dumps({
                "portal": {"publisher": "portal", "tier": "T3", "portal": {
                    "url": insurance_home, "title": "海湾医疗保险局", "aliases": ["海湾医保局"],
                }},
                "press": {"publisher": "press", "tier": "T1"},
            }), encoding="utf-8")
            query = "星港公共图书馆藏书查询官方网站"
            english = "Northwind Heritage Center official visitor portal"
            home = "https://library.example/web/index.shtml"
            dated_news = "https://press.example/reports/library"
            records = [
                (home, "星港公共图书馆官网", "开放时间与馆藏借阅服务。", "portal", None),
                (dated_news, f"{query}报道", "图书馆发布了年度报告。", "press", "2026-10-13T03:00Z"),
                ("https://press.example/", "中国国家历史博物馆官方网站", "展出馆藏文物。", "press", None),
                ("https://heritage.example/en/", "Northwind Heritage Center (NHC) | Welcome", "Exhibition hours.", "portal", None),
                ("https://ocb.example/", "Homepage", "The Ocean Climate Bureau maintains temperature data.", "portal", None),
                (insurance_home, "海湾医疗保险局", "参保缴费与办事指南。", "portal", None),
                (insurance_article, insurance_query, insurance_query, "portal", None),
                ("https://other.example/", "海湾医疗保险局", "东海湾医保局发布年度汇总。", "press", None),
                ("https://service.example/", "东河市政务服务入口", "办事指南。", "press", None),
                ("https://mirror-insurance.example/", "海湾医疗保险局", "海湾医保局发布参保指南。", "portal", None),
                ("https://institute.example/", "江南地理研究院", "研究资料及公开新闻。", "portal", None),
                ("https://mirror.example/", "Harbor Science Center", "Unofficial mirror.", "press", None),
                ("https://science.example/", "Harbor Science Center", "Visitor hours.", "portal", None),
                ("https://archive.example/", "Riverside Archive", "Reading room hours.", "portal", "2026-01-01T03:00Z"),
            ]
            branding = {"https://ocb.example/": '<meta property="og:site_name" content="OCB">'}
            with closing(OfflineIndex(database, "pretokenized")) as index:
                index.ingest([
                    {"document_id": str(number), "canonical_url": url, "title": title, "body": body,
                     "source_id": source, "source_tier": "T3" if source == "portal" else "T1",
                     "html": branding.get(url, "") + (f'<meta name="pubdate" content="{published}">' if published else "")}
                    for number, (url, title, body, source, published) in enumerate(records)
                ], NOW)

            def search(phrase, *options):
                return json.loads(subprocess.check_output([
                    sys.executable, str(SCRIPTS / "spec82-index-search.py"), "--database", str(database),
                    "--publishers", str(registry), "--now", NOW, "--query", phrase, *options,
                ], timeout=30))

            self.assertEqual([x["url"] for x in search(query)["results"]], [dated_news])
            ranked = search(query, "--portal-ranking")
            self.assertEqual(ranked["preferred_portal"], home)
            self.assertEqual([x["url"] for x in ranked["results"]], [home, dated_news])
            self.assertEqual(search(english, "--portal-ranking", "--limit", "1")["preferred_portal"],
                             "https://heritage.example/en/")
            for phrase in ("Ocean Climate Bureau official portal", "OCB official homepage",
                           "OCB official website information", "OCB official website and contact information",
                           "Ocean Climate Bureau official data and releases"):
                with self.subTest(phrase=phrase):
                    self.assertEqual(search(phrase, "--portal-ranking")["preferred_portal"], "https://ocb.example/")
            for phrase, expected in [("海湾医保局官方网站和办事入口", insurance_home),
                                     ("海湾医保局官方网站和政务服务入口", insurance_home),
                                     ("海湾医保局官网在哪里？", insurance_home),
                                     ("江南地理研究院科研新闻原始发布在哪里", "https://institute.example/")]:
                with self.subTest(phrase=phrase):
                    self.assertEqual(search(phrase, "--portal-ranking")["preferred_portal"], expected)
            for phrase, options in [
                (query, ("--source", "press")), (query, ("--strict",)),
                ("中国国家图书馆官方网站", ()), ("星港公共图书馆新闻", ()),
                ("Harbor Science Center official website", ()), ("Riverside Archive official portal", ()),
                ("Ocean Commerce Bureau official portal", ()), ("OCB official press release on temperatures", ()),
                ("海湾保局官网", ()), ("江南地理研究院某次会议讲话原始发布在哪里", ()),
                ("海湾医保局官方网站", ("--source", "press")),
            ]:
                with self.subTest(phrase=phrase, options=options):
                    self.assertNotIn("preferred_portal", search(phrase, "--portal-ranking", *options))
            article = search(insurance_query, "--portal-ranking")
            self.assertNotIn("preferred_portal", article)
            self.assertEqual(article["results"][0]["url"], insurance_article)
            strict = search(query, "--portal-ranking", "--strict", "--limit", "1")
            self.assertEqual([(x["url"], x["status"]) for x in strict["results"]], [(dated_news, "verified")])
            publishers = json.loads(registry.read_text(encoding="utf-8"))
            publishers["press"]["portal"] = {
                "url": "https://other.example/", "title": "海湾医疗保险局", "aliases": ["海湾医保局"],
            }
            registry.write_text(json.dumps(publishers), encoding="utf-8")
            self.assertNotIn("preferred_portal", search("海湾医保局官网", "--portal-ranking"))

    def test_exact_release_lookup_respects_tags_repository_source_and_retention(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            registry = root / "publishers.json"
            database = root / "index.sqlite"
            registry.write_text(json.dumps({key: {"publisher": key, "tier": "T1"}
                                            for key in ["upstream", "other"]}), encoding="utf-8")
            releases = [
                ("acme/tool-kit", "v1.2.3", "upstream", "2026-10-13T03:00Z"),
                ("acme/tool-kit", "tool-kit-1.2.3", "upstream", "2026-10-13T02:00Z"),
                ("acme/tool-kit", "v1.2.30", "upstream", "2026-10-13T03:00Z"),
                ("acme/tool-kit", "v1.2.3-rc.1", "upstream", "2026-10-13T03:00Z"),
                ("acme/tool-kit", "v1.2.2", "upstream", "2026-01-01T03:00Z"),
                ("elsewhere/tool-kit", "v1.2.3", "other", "2026-10-13T03:00Z"),
                ("northwind/core", "v1.2.3", "upstream", "2026-10-13T03:00Z"),
                ("northwind/side-project", "v1.2.3", "upstream", "2026-10-13T03:00Z"),
                ("acme/tool-v1.2.3", "v1.2.3", "upstream", "2026-10-13T03:00Z"),
            ]
            urls = [f"https://github.com/{repo}/releases/tag/{tag}" for repo, tag, _, _ in releases]
            titles = {"northwind/core": "Northwind release notes · northwind/core",
                      "northwind/side-project": "Side Project release notes · northwind/side-project"}
            with closing(OfflineIndex(database, "pretokenized")) as index:
                index.ingest([
                    {"document_id": str(number), "canonical_url": url,
                     "title": titles.get(repo, "Tool Kit release notes"),
                     "body": f"Details for release number {number}", "source_id": source, "source_tier": "T1",
                     "html": f'<meta name="pubdate" content="{published}">'}
                    for number, (url, (repo, _, source, published)) in enumerate(zip(urls, releases, strict=True))
                ], NOW)

            def search(query, *options):
                result = json.loads(subprocess.check_output([
                    sys.executable, str(SCRIPTS / "spec82-index-search.py"), "--database", str(database),
                    "--publishers", str(registry), "--now", NOW, "--query", query,
                    "--release-lookup", "--ascii-fallback", *options,
                ], timeout=30))
                return result["recall_mode"], {row["url"] for row in result["results"]}

            for query, options, expected in [
                ("GitHub acme/tool-kit 发布 v1.2.3", (), {urls[0], urls[1]}),
                ("tool kit GitHub release 1.2.3", ("--source", "other"), {urls[5]}),
                ("GitHub acme/tool-kit release tool-kit-1.2.3", (), {urls[1]}),
                ("GitHub acme/tool-kit release v1.2.3-rc.1", (), {urls[3]}),
                (urls[0], ("--strict",), {urls[0]}),
                ("GitHub acme/tool-kit release v1.2.3", ("--source", "other"), set()),
                ("GitHub acme/tool-kit release 1.2.2", (), set()),
                ("GitHub acme/tool-kit release 1.2.2", ("--strict", "--ascii-fallback", "--field-fallback"), set()),
                ("GitHub wrong/tool-kit release v1.2.3", (), set()),
                ("tool kit GitHub release 1.2.4", (), set()),
                ("tool kit GitHub release 1.2.3+arm64", (), set()),
                ("Northwind GitHub release 1.2.3", (), {urls[6]}),
                ("GitHub acme/tool-v1.2.3 release v1.2.3", (), {urls[8]}),
            ]:
                with self.subTest(query=query, options=options):
                    mode, found = search(query, *options)
                    self.assertEqual(mode, "github_release" if expected else "github_release_missing")
                    self.assertEqual(found, expected)
            self.assertEqual(search("tool kit release notes")[0], "phrase")
            config = root / "aliases.json"
            config.write_text(json.dumps({"github_projects": {
                "Northwind/core": ["Wind", "Wind.js", "北风"],
                "acme/tool-kit": ["Tool Kit", "工具箱", "北风专业版"],
                "northwind/side-project": ["Tool", "Release Drafter"],
            }}))
            flags = ("--expansion-config", str(config), "--field-fallback", "--han-fallback")
            self.assertEqual(search("Wind GitHub release v1.2.3")[1], set())
            for query, options, expected in [
                ("GitHub WIND v1.2.3 发版记录", ("--strict",), {urls[6]}),
                ("Wind.js GitHub release 1.2.3", (), {urls[6]}),
                ("北风官方仓库版本 v1.2.3", (), {urls[6]}),
                ("北风专业版 GitHub release v1.2.3", (), {urls[0], urls[1]}),
                ("北风扇 GitHub release v1.2.3", (), set()),
                ("超级北风 GitHub release v1.2.3", (), set()),
                ("北风更新器 GitHub release v1.2.3", (), set()),
                ("北风发布器 GitHub release v1.2.3", (), set()),
                ("北风版本库 GitHub release v1.2.3", (), set()),
                ("GitHub Release Drafter release v1.2.3", (), {urls[7]}),
                ("工具箱 1.2.3 官方仓库版本记录", (), {urls[0], urls[1]}),
                ("Tool Kit GitHub 1.2.3 release", (), {urls[0], urls[1]}),
                ("Wind GitHub release 1.2.3", ("--source", "other"), set()),
                ("工具箱 GitHub release 1.2.2", (), set()),
                ("Wind GitHub release 1.2.30", (), set()),
                ("Wind GitHub release 1.2.3-rc.1", (), set()),
                ("Wind GitHub release another-v1.2.3", (), set()),
                ("Tool Kit GitHub release tool-kit-1.2.3", (), {urls[1]}),
                ("Wind Tool Kit GitHub release 1.2.3", (), set()),
                ("Wind GitHub wrong/core release 1.2.3", (), set()),
                ("Wind GitHub elsewhere/tool-kit release 1.2.3", (), {urls[5]}),
                ("Wind " + urls[3], (), {urls[3]}),
                ("Windmill GitHub release 1.2.3", (), set()),
                ("Wind-router GitHub release 1.2.3", (), set()),
            ]:
                with self.subTest(query=query, options=options):
                    mode, found = search(query, *flags, *options)
                    self.assertEqual(mode, "github_release" if expected else "github_release_missing")
                    self.assertEqual(found, expected)
            for query in ["Wind 1.2.3 版本", "Wind GitLab 官方仓库版本 1.2.3", "Wind 官方仓库",
                          "Other 官方仓库版本 1.2.3", "Wind GitHub release 1.2.3 or 1.2.4"]:
                self.assertFalse(search(query, *flags)[0].startswith("github_release"))
            tag_url = "https://github.com/northwind/core/releases/tag/another-v1.2.3"
            with closing(OfflineIndex(database, "pretokenized")) as index:
                index.ingest([{"document_id": "special", "canonical_url": tag_url, "title": "Special build",
                               "body": "alternate build", "source_id": "upstream", "source_tier": "T1",
                               "html": '<meta name="pubdate" content="2026-10-13T02:00Z">'}], NOW)
            for project in ("Wind", "northwind/core"):
                self.assertEqual(search(f"{project} GitHub release another-v1.2.3", *flags)[1], {tag_url})
                self.assertEqual(search(f"{project} GitHub release ANOTHER-v1.2.3", *flags)[1], set())

    def test_project_aliases_reject_ambiguous_or_malformed_configuration(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "expansion.json"
            for projects in [
                [], {"wrong": ["Alpha"]}, {"owner/repo": []}, {"owner/../repo": ["Alpha"]},
                {"owner/repo": ["Alpha"], "owner/REPO": ["Beta"]},
                {"owner/repo": ["Alpha"], "other/tool": ["ALPHA"]},
                {"owner/repo": ["alias/path"]}, {"owner/repo": ["1.2.3"]},
                {"owner/repo": ["v1.2.3"]}, {"owner/repo": ["GitHub"]}, {"owner/repo": ["Release"]},
                {"owner/repo": ["GitHub Release"]},
                {"owner/repo": ["官方仓库版本记录"]}, {"owner/repo": ["GitHub 发版说明"]},
                {"owner/repo": ["v" + str(i) for i in range(7)]},
            ]:
                config.write_text(json.dumps({"github_projects": projects}))
                with self.subTest(projects=projects), self.assertRaises(ValueError):
                    query_variants("Alpha", config)
            for duplicate in ['{"github_projects":{"a/b":["Alpha"]},"github_projects":{"b/c":["Alpha"]}}',
                              '{"github_projects":{"a/b":["Alpha"],"a/b":["Beta"]}}']:
                config.write_text(duplicate)
                with self.assertRaisesRegex(ValueError, "duplicate"):
                    query_variants("Alpha", config)

    def test_strict_corpus_rank_prefers_distinctive_han_pairs_within_the_shortlist(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "index.sqlite"
            registry = Path(folder) / "publishers.json"
            registry.write_text(json.dumps({"alerts": {"publisher": "alerts", "tier": "T1"}}))
            query = "海港气象台今天发布的暴雨预警"
            prefix = "海港气象台今天发布的"
            topics = ["天气月报", "潮汐预报", "风力汇总", "气温记录", "云图分析", "天气周刊"]
            titles = [prefix + topic for topic in topics] + ["城区暴雨预警", "暴雨预警信号"]
            with closing(OfflineIndex(database, "pretokenized")) as index:
                index.ingest([
                    {"document_id": str(i), "canonical_url": f"https://alerts.example/{i}", "title": title,
                     "body": title, "source_id": "alerts", "source_tier": "T1",
                     "html": '<meta name="pubdate" content="2026-10-13T02:00:00Z">' if i in (0, 6) else ""}
                    for i, title in enumerate(titles)
                ], NOW)

            def search(*options):
                result = json.loads(subprocess.check_output([
                    sys.executable, str(SCRIPTS / "spec82-index-search.py"), "--database", str(database),
                    "--publishers", str(registry), "--now", NOW, "--query", query, "--han-fallback", *options,
                ], timeout=30))
                self.assertEqual(result["recall_mode"], "han_fallback")
                return [row["url"].split("/")[-1] for row in result["results"]]

            self.assertEqual(search("--strict"), ["0", "6"])
            self.assertEqual(search("--strict", "--corpus-rank"), ["6", "0"])
            self.assertEqual(search("--strict", "--corpus-rank", "--limit", "1"), ["6"])
            self.assertEqual(search("--corpus-rank"), search())

    def test_full_index_search_applies_cluster_publication_before_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sources = {}
            documents = []

            def snapshot(doc_id, title, body, html):
                url = f"https://{doc_id}.example/article"
                content = html.encode()
                filename = f"{doc_id}.html"
                (root / filename).write_bytes(content)
                documents.append({
                    "document_id": doc_id, "canonical_url": url, "title": title, "body": body,
                    "source_id": doc_id, "source_tier": "T1", "snapshot": filename,
                    "sha256": hashlib.sha256(content).hexdigest(), "retrieved_at": NOW,
                })
                sources[doc_id] = {"publisher": doc_id, "tier": "T1"}

            name = "城市轨道交通建设计划"
            snapshot("old", name, CIRCULATED, '<meta name="pubdate" content="2026-10-10T04:00Z">')
            snapshot("copy", name, CIRCULATED + "快讯", '<meta name="pubdate" content="2026-10-13T03:00Z">')
            fresh_body = "市区公园公布美术展览计划。展览包括雕塑、绘画和建筑模型，共四个展厅，活动期间面向公众开放，并安排定时导览。"
            snapshot("fresh", "城市展览计划", fresh_body + "快讯 art exhibition",
                     '<script type="application/ld+json">{"@type":"NewsArticle",'
                     '"mainEntityOfPage":"https://fresh.example/article","datePublished":"2026-10-13T03:00Z"}</script>')
            snapshot("foreign", "城市健康服务升级", "医疗机构公开义诊预约细则。",
                     '<script type="application/ld+json">{"@type":"NewsArticle",'
                     '"mainEntityOfPage":"https://unrelated.example/article","datePublished":"2026-10-13T03:00Z"}</script>')
            manifest = root / "batch.json"
            registry = root / "publishers.json"
            database = root / "index.sqlite"
            manifest.write_text(json.dumps({"version": 1, "documents": documents}), encoding="utf-8")
            registry.write_text(json.dumps(sources), encoding="utf-8")
            subprocess.run([sys.executable, str(SCRIPTS / "spec82-index-ingest.py"), "--manifest", str(manifest),
                            "--database", str(database), "--now", NOW], capture_output=True, check=True, timeout=30)
            digest = hashlib.sha256(database.read_bytes()).hexdigest()
            query = [sys.executable, str(SCRIPTS / "spec82-index-search.py"), "--database", str(database),
                     "--publishers", str(registry), "--query", "城市", "--now", NOW]
            all_rows = json.loads(subprocess.check_output(query, timeout=30))["results"]
            cluster = next(row for row in all_rows if row["reprint_count"])
            self.assertEqual(cluster["url"], "https://old.example/article")
            self.assertEqual(cluster["status"], "out_of_window")
            self.assertEqual({member["url"] for member in cluster["members"]},
                             {"https://old.example/article", "https://copy.example/article"})
            strict = json.loads(subprocess.check_output(query + ["--strict", "--limit", "1"], timeout=30))["results"]
            self.assertEqual([row["url"] for row in strict], ["https://fresh.example/article"])
            self.assertEqual(strict[0]["status"], "verified")
            synonym_query = [*query]
            synonym_query[synonym_query.index("--query") + 1] = "快讯"
            matching_only = json.loads(subprocess.check_output(synonym_query, timeout=30))["results"]
            self.assertIn("https://copy.example/article", [row["url"] for row in matching_only])
            self.assertNotIn("https://old.example/article", [row["url"] for row in matching_only])
            strict_synonym = json.loads(subprocess.check_output(synonym_query + ["--strict"], timeout=30))["results"]
            self.assertEqual([row["url"] for row in strict_synonym], ["https://fresh.example/article"])

            expansion = root / "expansion.json"
            expansion.write_text(json.dumps({
                "aliases": [["城市简报", "快讯"], ["城展", "城市展览"]],
                "technology": {"科技展讯": "art exhibition"},
            }), encoding="utf-8")
            for expression in ("城市简报", "城展计划", "科技展讯"):
                with self.subTest(query=expression):
                    expanded_query = [*query]
                    expanded_query[expanded_query.index("--query") + 1] = expression
                    original_only = json.loads(subprocess.check_output(expanded_query, timeout=30))["results"]
                    self.assertEqual(original_only, [])
                    expanded = json.loads(subprocess.check_output(expanded_query + [
                        "--expansion-config", str(expansion), "--strict",
                    ], timeout=30))["results"]
                    self.assertEqual([(row["url"], row["status"]) for row in expanded],
                                     [("https://fresh.example/article", "verified")])
            scoped = json.loads(subprocess.check_output(synonym_query + ["--source", "copy"], timeout=30))["results"]
            self.assertEqual([row["url"] for row in scoped], ["https://copy.example/article"])
            scoped_strict = json.loads(subprocess.check_output(synonym_query + ["--source", "copy", "--strict"],
                                                            timeout=30))["results"]
            self.assertEqual(scoped_strict, [], "out-of-scope original may constrain the copy without receiving rank credit")
            fallback_query = [*query]
            fallback_query[fallback_query.index("--query") + 1] = "城市大型艺术展览"
            self.assertEqual(json.loads(subprocess.check_output(fallback_query, timeout=30))["results"], [])
            recovered = json.loads(subprocess.check_output(fallback_query + ["--han-fallback", "--strict"], timeout=30))
            self.assertEqual(recovered["recall_mode"], "han_fallback")
            self.assertEqual([(row["url"], row["status"]) for row in recovered["results"]],
                             [("https://fresh.example/article", "verified")])
            wrong_source = json.loads(subprocess.check_output(fallback_query + ["--han-fallback", "--source", "old"],
                                                              timeout=30))
            self.assertEqual(wrong_source["results"], [])
            self.assertEqual(wrong_source["recall_mode"], "empty")
            exact = json.loads(subprocess.check_output(query + ["--han-fallback"], timeout=30))
            self.assertEqual(exact["results"], all_rows)
            self.assertEqual(exact["recall_mode"], "phrase")
            english = [*query]
            english[english.index("--query") + 1] = "where can I see exhibition of art"
            self.assertEqual(json.loads(subprocess.check_output(english, timeout=30))["results"], [])
            recovered = json.loads(subprocess.check_output(english + ["--ascii-fallback", "--strict"], timeout=30))
            self.assertEqual(recovered["recall_mode"], "ascii_fallback")
            self.assertEqual([(row["url"], row["status"]) for row in recovered["results"]],
                             [("https://fresh.example/article", "verified")])
            scoped_ascii = json.loads(subprocess.check_output(english + ["--ascii-fallback", "--source", "copy"],
                                                              timeout=30))
            self.assertEqual(scoped_ascii["results"], [])
            english[english.index("--query") + 1] = "art artificial"
            single_match = json.loads(subprocess.check_output(english + ["--ascii-fallback"], timeout=30))
            self.assertEqual(single_match["recall_mode"], "empty")
            english[english.index("--query") + 1] = "art exhibition lunar postage tracker"
            weak_match = json.loads(subprocess.check_output(english + ["--ascii-fallback"], timeout=30))
            self.assertEqual(weak_match["results"], [])
            fallback_query[fallback_query.index("--query") + 1] = "城市高端健康"
            no_proof = json.loads(subprocess.check_output(fallback_query + ["--han-fallback", "--strict"], timeout=30))
            self.assertEqual(no_proof["recall_mode"], "han_fallback")
            self.assertEqual(no_proof["results"], [])

            plan = root / "acceptance.json"
            plan.write_text(json.dumps({"queries": [
                {"id": "general", "query": "城市", "category": "general", "language": "zh",
                 "expected": [{"url": "https://old.example/article"}], "reprints": [
                    {"left": "https://old.example/article", "right": "https://copy.example/article", "together": True},
                    {"left": "https://old.example/article", "right": "https://fresh.example/article", "together": False},
                    {"left": "https://old.example/article", "right": "https://absent.example/article", "together": False},
                 ]},
                {"id": "strict", "query": "城市简报", "category": "strict_day", "language": "zh",
                 "window": "calendar_today", "reference_clock": "2026-10-13T23:30:00+08:00",
                 "expected": [{"url": "https://fresh.example/article", "published_on": "2026-10-13"}]},
                {"id": "negative", "query": "城市简报", "category": "strict_day", "language": "zh",
                 "expected": [], "source": "copy"},
                {"id": "fallback", "query": "城市大型艺术展览", "category": "long_tail", "language": "zh",
                 "expected": [{"url": "https://fresh.example/article"}, {"url": "https://missing.example/article"}]},
            ]}), encoding="utf-8")
            assessment = json.loads(subprocess.check_output([
                sys.executable, str(SCRIPTS / "spec82-index-acceptance.py"), "--plan", str(plan),
                "--database", str(database), "--publishers", str(registry), "--now", "2026-10-12T04:00:00Z",
                "--expansion-config", str(expansion), "--han-fallback", "--ascii-fallback", "--corpus-rank",
            ], timeout=30))
            self.assertEqual(assessment["expansion_config_sha256"], hashlib.sha256(expansion.read_bytes()).hexdigest())
            self.assertTrue(assessment["han_fallback"])
            self.assertTrue(assessment["ascii_fallback"])
            self.assertTrue(assessment["corpus_rank"])
            summary = assessment["summary"]
            self.assertAlmostEqual(summary["mean_recall_at_10"], 5 / 6)
            self.assertEqual(summary["mean_recall_at_10_when_retained"], 1.0)
            self.assertEqual(summary["queries_with_retained_expected"], 3)
            self.assertEqual(summary["expected_retained_urls"], 3)
            self.assertEqual(summary["first_relevant_rate"], 1.0)
            self.assertEqual(summary["strict_with_verified"], 1)
            self.assertEqual(summary["strict_reference_dates_correct"], 1)
            self.assertEqual(summary["strict_nonverified_results"], 0)
            self.assertEqual(summary["negative_queries_with_results"], 0)
            self.assertEqual(summary["reprint_correct"], 2)
            self.assertEqual(summary["reprint_unobserved"], 1)
            self.assertEqual(summary["query_statuses"], {"completed": 4})
            self.assertEqual(summary["queries_with_labelled_reprints_in_top10"], 1)
            self.assertEqual(summary["queries_over_labelled_reprint_top10_cap"], 0)
            self.assertEqual(assessment["outcomes"][0]["top10_labelled_reprint_max"], 1)
            self.assertEqual(assessment["outcomes"][0]["evaluated_at"], "2026-10-12T04:00:00.000Z")
            self.assertEqual(assessment["outcomes"][1]["evaluated_at"], "2026-10-13T15:30:00.000Z")
            self.assertEqual(assessment["outcomes"][3]["expected_indexed_count"], 1)
            self.assertEqual(assessment["outcomes"][3]["expected_retained_count"], 1)
            self.assertNotIn(CIRCULATED, json.dumps(all_rows, ensure_ascii=False))
            self.assertEqual(hashlib.sha256(database.read_bytes()).hexdigest(), digest)

    def test_golden_v2_changes_only_the_leap_year_reference(self):
        directory = SCRIPTS.parent / "eval"
        original = (directory / "spec82-golden-v1.json").read_bytes()
        self.assertEqual(hashlib.sha256(original).hexdigest(),
                         "e733411fac394e5848ce70e2fe864693110e13e19b0c6a6d98b12a941358cf95")
        expected = json.loads(original)
        expected["version"] = 2
        row, = (item for item in expected["queries"] if item["id"] == "long_tail-zh-02")
        url = "https://www.hko.gov.hk/tc/gts/time/basicterms-leapyear.htm"
        self.assertFalse(any(target["url"] == url for item in expected["queries"] for target in item["expected"]))
        row["expected"] = [{"url": url}]
        row["reference"] = {"kind": "publisher_page", "title": "閏年"}
        revised = (directory / "spec82-golden-v2.json").read_bytes()
        self.assertEqual(json.loads(revised), expected)
        self.assertEqual(hashlib.sha256(revised).hexdigest(),
                         "a3b082c2b36045ff79ca05485157dab8147a0cc32aac3910d4b3e0bc9bfcfcfc")

    def test_golden_plan_keeps_its_coverage_and_citable_labels(self):
        scorer = runpy.run_path(str(SCRIPTS / "spec82-index-acceptance.py"))
        root = SCRIPTS.parent
        plan = json.loads((root / "eval/spec82-golden-v1.json").read_text(encoding="utf-8"))
        self.assertEqual(plan["version"], 1)
        rows = plan["queries"]
        scorer["validate_plan"](rows)
        self.assertEqual(Counter((row["category"], row["language"]) for row in rows), {
            (category, language): count
            for category in scorer["CATEGORIES"]
            for language, count in [("zh", 21), ("en", 9)]
        })
        urls = set()
        for row in rows:
            with self.subTest(id=row["id"]):
                self.assertEqual(len(row["expected"]), 1)
                url = row["expected"][0]["url"]
                self.assertNotIn(url, urls)
                urls.add(url)
                reference = row["reference"]
                self.assertTrue(reference["title"].strip())
                if reference["kind"] == "archived_attribution":
                    self.assertIn(url, (root / reference["source"]).read_text(encoding="utf-8"))
                elif reference["kind"] in {"publisher_listing", "release_feed"}:
                    self.assertTrue(scorer["is_http_url"](reference["source"]))
                else:
                    self.assertEqual(reference["kind"], "publisher_page")
                if row["category"] == "strict_day":
                    evidence = reference["publication_evidence"]
                    self.assertTrue(evidence["field"].strip())
                    self.assertEqual(evidence["value"][:10].replace("/", "-"), row["expected"][0]["published_on"])
                    self.assertTrue(row["reference_clock"])
        strict = next(row for row in rows if row["category"] == "strict_day")
        for changed in [{"window": "rolling_24h"}, {"reference_clock": "2026-01-01T23:59:59+08:00"},
                        {"reference_clock": "2026-11-16T23:59:59"}]:
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                scorer["validate_plan"]([{**strict, **changed}])

    def test_product_glossary_requires_two_distinct_nonoverlapping_terms_and_one_product(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "terms.json"
            config = {"glossaries": {"Wind": {"数据": "data", "数据库": "database", "表格": "tables"},
                                     "Breeze": {"表格": "tables"}}}
            path.write_text(json.dumps(config))
            for query in ("Wind 数据库", "Wind 表格表格", "Windy 数据库 表格", "Wind Breeze 数据库 表格"):
                self.assertEqual(query_variants(query, path), [query])
            query = "WIND 的数据库和表格如何使用"
            self.assertEqual(query_variants(query, path), [query, "wind database tables"])
            config["technology"] = {query: "specific full translation"}
            path.write_text(json.dumps(config))
            self.assertEqual(query_variants(query, path), [query, "specific full translation"])
            for bad in ([], {"Wind": {}}, {"Wind": {"表格": 42}}, {"Wind": {"表格": "unbounded; text"}},
                        {"Wind": {"表格": "tables"}, "wind": {"数据": "data"}}, {"Wind": {".*": "any"}}):
                path.write_text(json.dumps({"glossaries": bad}))
                with self.assertRaises(ValueError):
                    query_variants(query, path)

    def test_qualified_project_alias_can_span_a_version_without_losing_the_owner(self):
        from spec82_index import github_release_request
        projects = {"wind 北方": ("north", "wind"), "wind 南方": ("south", "wind")}
        self.assertEqual(github_release_request("Wind 2.5.1 北方官方仓库版本", projects),
                         ("2.5.1", ("north", "wind"), False))
        self.assertIsNone(github_release_request("Wind 2.5.1 官方仓库版本", projects))
        self.assertIsNone(github_release_request("Wind 2.5.1 其它北方官方仓库版本", projects))

    def test_expansion_deduplicates_bounds_and_matches_complete_ascii_tokens(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "expansion.json"
            path.write_text(json.dumps({
                "aliases": [["CAT", "Cat Ltd", "CAT-A", "CAT-B", "CAT-C", "CAT-D", "CAT-E"]],
                "technology": {"电池 CAT": "battery guide"},
            }), encoding="utf-8")
            self.assertEqual(query_variants("CATL", path), ["CATL"])
            variants = query_variants("电池 CAT", path)
            self.assertEqual(variants[:3], ["电池 CAT", "battery guide", "电 池 cat ltd"])
            self.assertEqual(len(variants), 7)
            with self.assertRaises(ValueError):
                query_variants("x" * 257, path)
            path.write_text('{"aliases":[["CAT", "猫"], ["cat", "狗"]]}', encoding="utf-8")
            with self.assertRaises(ValueError):
                query_variants("CAT", path)

    def test_han_recall_keeps_conversions_independent_of_aliases_and_each_other(self):
        search = runpy.run_path(str(SCRIPTS / "spec82-index-search.py"))
        original, converted = "观测闰年规则", "觀測閏年規則"
        args = SimpleNamespace(query=original, release_lookup=False, source=None, strict=False,
                               ascii_fallback=False, han_fallback=True, corpus_rank=True)
        fake = SimpleNamespace(OpenCC=lambda name: SimpleNamespace(
            convert=lambda text: converted if name == "s2t.json" else text))
        with tempfile.TemporaryDirectory() as folder, closing(OfflineIndex(Path(folder) / "index.sqlite", "pretokenized")) as index:
            config = Path(folder) / "aliases.json"
            config.write_text(json.dumps({"aliases": [["观测", "研究"]]}))
            with patch.dict(sys.modules, {"opencc": fake}):
                queries, projects, conversions = search["expand_query_forms"](original, config, convert_chinese=True)
            self.assertGreater(len(queries), 2)
            self.assertEqual(conversions, [converted])
            index.ingest([
                {"document_id": key, "canonical_url": f"https://{key}.example/", "title": title,
                 "body": body, "source_id": key, "source_tier": "T1", "html": ""}
                for key, title, body in [("original", "观测", "制定规则"), ("converted", "閏年", "置閏規則"),
                                          ("mixed", "观测", "規則")]
            ], NOW)

            def ids(forms):
                rows, mode = search["recall"](index, args, queries, NOW, projects, forms)
                self.assertEqual(mode, "han_fallback")
                return [row["document_id"] for row in rows]

            self.assertEqual(ids([]), ["original"])
            self.assertEqual(ids(conversions), ["original", "converted"])
            args.source = "converted"
            self.assertEqual(ids(conversions), ["converted"])
            args.source, args.strict = None, True
            self.assertEqual(ids(conversions), ["original"])

    def test_han_conversions_use_only_spare_scan_slots(self):
        with tempfile.TemporaryDirectory() as folder, closing(OfflineIndex(Path(folder) / "index.sqlite", "pretokenized")) as index:
            rows = [{"document_id": str(i), "title": "观测", "body": "规则"} for i in range(80)]
            for count in (0, 73, 80):
                limits = []

                def scan(match, now, source, scan_limit):
                    limits.append(scan_limit)
                    if len(limits) == 1:
                        return rows[:count]
                    return [{"document_id": f"t{i}", "title": "觀測", "body": "規則"} for i in range(scan_limit)]

                with patch.object(index, "_match_candidates", scan):
                    ranked = index.han_fallback("观测规则", NOW, conversions=["觀測規則"])
                self.assertEqual(limits, [80, 80 - count] if count < 80 else [80])
                self.assertEqual(len({row["document_id"] for row in ranked}), 20)
                self.assertEqual(ranked[0]["document_id"], "0" if count else "t0")
                if count == 73:
                    self.assertEqual(ranked[1]["document_id"], "t0")

    def test_converted_forms_preserve_phrase_spans_for_field_recall(self):
        original = "查询观测 月蚀怎样预测"
        converted = "查詢觀測 月蝕怎樣預測"
        fake_opencc = SimpleNamespace(OpenCC=lambda name: SimpleNamespace(
            convert=lambda text: converted if name == "s2t.json" else text))
        with patch.dict(sys.modules, {"opencc": fake_opencc}):
            forms = query_variants(original, convert_chinese=True)
        self.assertEqual(forms, [original, converted])
        with tempfile.TemporaryDirectory() as folder, closing(OfflineIndex(Path(folder) / "index.sqlite", "pretokenized")) as index:
            index.ingest([
                {"document_id": key, "canonical_url": f"https://{key}.example/", "title": title, "body": body,
                 "source_id": "sky", "source_tier": "T1", "html": ""}
                for key, title, body in [("full", "觀測日誌", "觀測月蝕的資料。"),
                                          ("one", "觀測日誌", "只有星象。"),
                                          ("mixed", "观测日誌", "只有月蝕。")]
            ], NOW)
            self.assertEqual(index.field_fallback(original, NOW), [])
            self.assertEqual([x["document_id"] for x in index.field_fallback(original, NOW, variants=forms[1:])], ["full"])

    def test_reporting_period_requires_unique_title_and_independent_topic_evidence(self):
        refine = runpy.run_path(str(SCRIPTS / "spec82-index-search.py"))["refine_field_recall"]
        query = "2025年3月沿海港口吞吐量TEU数据"
        hit = dict(document_id="current", canonical_url="https://port.example/current", raw_score=-7,
                   title="2025年3月航运报告", body="沿海地区集装箱吞吐量（TEU）创新高")
        old = dict(hit, document_id="old", canonical_url="https://port.example/old", raw_score=-6,
                   title="2025年2月沿海港口统计")

        def check(text=query, winner=hit, other=old, *, strict=False, alias=False, missing=False, field_only=None):
            args = SimpleNamespace(query=text, field_fallback=True, strict=strict, source=None)
            fields = [winner, other] + ([field_only] if field_only else [])
            index = SimpleNamespace(field_fallback=lambda *a, **kw: fields)
            rows = [other] if missing else [other, winner]
            forms = [text, "港口简报"] if alias else [text]
            ranked, mode, preferred = refine(index, args, forms, rows, "han_fallback", NOW)
            self.assertIs(ranked, rows)
            self.assertEqual(mode, "han_fallback")
            return preferred

        self.assertEqual(check(), hit["canonical_url"])
        self.assertEqual(check("03月下旬沿海港口吞吐量 2025", dict(hit, title="2025年3月下旬港口报告")),
                         hit["canonical_url"])
        for text in ("3月沿海港口吞吐量", "2025年13月沿海港口吞吐量", "2025年3月15日沿海港口吞吐量",
                     "2025年3月与4月沿海港口吞吐量", "2025年3月上旬沿海港口吞吐量",
                     "2025年3月十五日沿海港口吞吐量", "2025年3月上旬至下旬沿海港口吞吐量",
                     "2025年3月沿海", "2024年3月沿海港口吞吐量", "2025年3月沿海港口吞吐量FEU"):
            with self.subTest(text=text):
                self.assertIsNone(check(text))
        for changed in (dict(title="2025年3月下旬港口报告"), dict(title="2025年3月2日港口报告"),
                        dict(title="2025年1至3月航运报告"), dict(title="12025年3月航运报告"),
                        dict(title="2025年3月至4月航运报告"), dict(title="2025年3月十五日港口简报"),
                        dict(body="沿海 TEU"), dict(body="沿海吞吐量TEUs")):
            self.assertIsNone(check(winner=dict(hit, **changed)))
        second = dict(old, title="2025年3月营运月报")
        self.assertIsNone(check(other=second))
        self.assertIsNone(check(field_only=second))
        self.assertIsNone(check(missing=True))
        self.assertIsNone(check(strict=True))
        self.assertIsNone(check(alias=True))
        self.assertIsNone(check(winner=old, other=hit))

    def test_monthly_report_preference_reaches_fusion_without_changing_coverage(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            db, registry = root / "index.sqlite", root / "publishers.json"
            registry.write_text(json.dumps({"port": {"publisher": "port", "tier": "T1"}}))
            documents = [
                ("old", "2025年2月港口数据", "本月沿海港口物流吞吐量报告"),
                ("new", "2025年3月沿海港口TEU统计", "集装箱吞吐量以TEU计量。"),
                ("shipping", "上海航运总结", "港口船舶数据统计"),
                ("road", "公路运输", "跨陆桥通道"),
                ("annual", "港口年报", "集装箱吞吐量与海洋运输"),
                ("coast", "沿海港口", "吞吐量"),
                ("weather", "天气", "云量"),
                ("flight", "航空", "航班"),
            ]
            with closing(OfflineIndex(db, "pretokenized")) as index:
                index.ingest([
                    {"document_id": key, "canonical_url": "https://port.example/" + key,
                     "title": title, "body": body, "source_id": "port", "source_tier": "T1", "html": ""}
                    for key, title, body in documents
                ], NOW)
            command = [sys.executable, "-B", SCRIPTS / "spec82-index-search.py", "--database", db,
                       "--publishers", registry, "--query", "2025年3月沿海港口吞吐量TEU数据",
                       "--now", NOW, "--han-fallback", "--corpus-rank"]

            def search(*options):
                return json.loads(subprocess.check_output([*command, *options], timeout=30))["results"]

            original, ranked = search(), search("--field-fallback")
            self.assertEqual(original[0]["url"], "https://port.example/old")
            self.assertEqual(ranked[0]["url"], "https://port.example/new")
            self.assertEqual(ranked, [original[1], original[0], *original[2:]])
            self.assertEqual(search("--field-fallback", "--strict"), [])

    def test_script_title_preference_requires_independent_uncontested_evidence(self):
        refine = runpy.run_path(str(SCRIPTS / "spec82-index-search.py"))["refine_field_recall"]
        original, converted = "观测规则", "觀測規則"
        args = SimpleNamespace(field_fallback=True, strict=False, source=None, query=original)

        def document(name, title, body, score):
            return {"document_id": name, "canonical_url": f"https://{name}.example/",
                    "title": title, "body": body, "raw_score": score}

        plain = document("plain", "普通资料", "观测资料和规则", -6)
        hit = document("hit", "觀測台", "相关規則", -7)
        other = document("other", "规则公告", "观测工作", -6)
        # The same shortlist can be compared across writing systems, but
        # aliases and partial phrases may not earn a preferred URL.
        def check(best, rival=plain, *, query=original, variant=converted, extra=(), shortlist=None):
            args.query = query
            fields = [best, rival]
            index = SimpleNamespace(field_fallback=lambda q, now, source, variants=(): fields if variants else [rival])
            rows = [rival, best] if shortlist is None else shortlist
            result, mode, preferred = refine(index, args, [query, variant, *extra], rows,
                                             "han_fallback", NOW, conversions=[variant])
            self.assertIs(result, rows)
            self.assertEqual(mode, "han_fallback")
            return preferred

        self.assertEqual(check(hit), hit["canonical_url"])
        self.assertEqual(check(other, query=converted, variant=original), other["canonical_url"])
        self.assertIsNone(check(hit, rival=other))
        self.assertIsNone(check(hit, extra=["觀測方法"]))
        self.assertIsNone(check(hit, query="观测规则 v2", variant="觀測規則 v2"))
        self.assertIsNone(check(hit, shortlist=[plain]))
        self.assertIsNone(check({**hit, "body": "规则"}))
        self.assertIsNone(check({**hit, "body": "測規"}))
        self.assertIsNone(check({**hit, "body": "觀測"}))
        self.assertIsNone(check({**hit, "title": "资料", "body": "觀測規則"}))
        args.strict = True
        self.assertIsNone(check(hit))

    def test_script_preference_preserves_han_recall_and_reaches_fusion(self):
        search = runpy.run_path(str(SCRIPTS / "spec82-index-search.py"))
        query, converted = "风暴预警如何观测", "風暴預警如何觀測"
        args = SimpleNamespace(query=query, strict=False, gateway=False, release_lookup=False,
                               field_fallback=True, han_fallback=True, ascii_fallback=False, source=None,
                               corpus_rank=True, window="rolling_24h", limit=10)
        with tempfile.TemporaryDirectory() as folder, closing(OfflineIndex(
                Path(folder) / "index.sqlite", "pretokenized")) as index:
            registry = {name: {"publisher": name, "tier": "T1"} for name in ("local", "station")}
            index.ingest([
                {"document_id": name, "canonical_url": f"https://{name}.example/", "source_id": name,
                 "title": title, "body": body, "source_tier": "T1", "html": ""}
                for name, title, body in [("local", "综合通告", "风暴季节注意安全，如何准备预警。"),
                                          ("station", "風暴中心", "氣象觀測資料，發布預警。")]
            ], NOW)
            queries = [query, converted]
            rows, mode = search["recall"](index, args, queries, NOW, conversions=[converted])
            self.assertEqual([row["document_id"] for row in rows], ["local", "station"])
            fields = index.field_fallback(query, NOW, variants=[converted])
            self.assertFalse(search["dominant_field_match"](fields))
            refined, mode, preferred = search["refine_field_recall"](
                index, args, queries, rows, mode, NOW, conversions=[converted])
            self.assertEqual(preferred, "https://station.example/")
            self.assertIs(refined, rows)
            report = search["evaluate_candidates"](index, args, registry, NOW, refined, mode, preferred)
            self.assertEqual([row["url"] for row in report["results"]],
                             ["https://station.example/", "https://local.example/"])

    def test_a_shared_field_winner_keeps_its_clear_original_lead(self):
        refine = runpy.run_path(str(SCRIPTS / "spec82-index-search.py"))["refine_field_recall"]
        args = SimpleNamespace(field_fallback=True, strict=False, query="original", source=None)
        winner = {"document_id": "a", "canonical_url": "https://a.example/", "raw_score": -9}
        competitor = {"document_id": "b", "canonical_url": "https://b.example/", "raw_score": -3}
        expanded_competitor = {**competitor, "raw_score": -6}

        def field_fallback(query, now, source, variants=()):
            return [winner, expanded_competitor] if variants else [winner, competitor]

        index = SimpleNamespace(field_fallback=field_fallback)
        _, mode, preferred = refine(
            index, args, ["original", "variant"], [competitor], "han_fallback", NOW)
        self.assertEqual((mode, preferred), ("field_fallback", winner["canonical_url"]))


    def test_acceptance_keeps_real_ranks_and_counts_labelled_reprints_as_one_source(self):
        scorer = runpy.run_path(str(SCRIPTS / "spec82-index-acceptance.py"))
        original, copy, copy_two, independent, absent = [
            f"https://{host}.example/article" for host in ("original", "copy", "copy-two", "independent", "absent")
        ]

        def result(url, publisher, members):
            return {"url": url, "representative_publisher": publisher, "status": "unknown",
                    "members": [{"url": member} for member in members]}

        query = {"id": "reprints", "query": "城市", "category": "general", "language": "zh",
                 "expected": [{"url": independent}], "reprints": [
                    {"left": original, "right": copy, "together": True},
                    {"left": copy, "right": copy_two, "together": True},
                    {"left": original, "right": absent, "together": False},
                 ]}
        scorer["validate_plan"]([query])
        displayed = [
            result(original, "publisher-a", [original, copy]),
            result(original, "publisher-a", [original]),
            result(copy, "publisher-b", [copy]),
            result(copy_two, "publisher-c", [copy_two]),
            result(independent, "publisher-d", [independent]),
        ]
        row = scorer["score_query"](query, displayed, "completed")
        self.assertEqual(row["recall_at_10"], 1)
        self.assertEqual(row["reciprocal_rank_at_10"], 1 / 5)
        self.assertEqual(row["returned_top10"], [original, original, copy, copy_two, independent])
        self.assertEqual(row["top10_distinct_representative_publishers"], 2)
        self.assertEqual(row["top10_labelled_reprint_max"], 4)
        self.assertIsNone(row["reprints"][0]["observed_together"], "ambiguous membership is unobserved")
        self.assertIsNone(row["reprints"][2]["observed_together"], "missing members are unobserved")
        self.assertEqual(scorer["summarize"]([row])["queries_over_labelled_reprint_top10_cap"], 1)
        query["reprints"].append({"left": original, "right": copy_two, "together": False})
        with self.assertRaisesRegex(ValueError, "contradictory reprint labels"):
            scorer["validate_plan"]([query])

    def test_invalid_index_response_keeps_the_query_in_the_denominator(self):
        scorer = runpy.run_path(str(SCRIPTS / "spec82-index-acceptance.py"))
        query = {"id": "result", "query": "城市", "category": "long_tail", "language": "zh",
                 "expected": [{"url": "https://expected.example/article"}]}
        for output in (b"not JSON", b'{"results":[{"url":"https://expected.example/article"}]}'):
            with self.subTest(output=output), patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, output)):
                results, status = scorer["run_query"](query, Path("index.db"), Path("publishers.json"), NOW, [])
                self.assertEqual((results, status), ([], "invalid_response"))
                summary = scorer["summarize"]([scorer["score_query"](query, results, status)])
                self.assertEqual(summary["queries"], 1)
                self.assertEqual(summary["positive_queries"], 1)
                self.assertEqual(summary["mean_recall_at_10"], 0)
                self.assertEqual(summary["query_statuses"], {"invalid_response": 1})


if __name__ == "__main__":
    unittest.main()
