"""Offline tests for the capped publisher reads and the diagnostic receipt."""
import json
from pathlib import Path
import socket
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import yicai


class ReaderTests(unittest.TestCase):
    def reader(self, **kwargs):
        events = [{"binding": {}, "type": "start"}]
        return yicai.Reader(SimpleNamespace(events=events, append=events.append), yicai.pipe.ORIGIN,
                            dict(yicai.probe.POLICY, max_requests=4, max_redirects=0), **kwargs)

    def test_fixed_query_and_no_dynamic_targets(self):
        reader = self.reader()
        for target in yicai.TARGETS.values():
            index = yicai.BASE + target.split("?")[0]
            self.assertEqual(reader.page_target(urlsplit(index)), target)
        for url in ("https://other.example/news/1.html", "http://www.yicai.com/news/1.html",
                    yicai.BASE + "/news/1.html?other=1", yicai.BASE + "/api/ajax/other"):
            with self.assertRaises(ValueError):
                reader.page_target(urlsplit(url))

    def test_unknown_path_rejected_before_dns(self):
        resolve = Mock()
        reader = self.reader(resolve=resolve)
        with self.assertRaisesRegex(ValueError, "publisher_not_admitted"):
            reader.fetch(yicai.BASE + "/api/ajax/other", "page", "invalid")
        resolve.assert_not_called()
        self.assertEqual(reader.last_phase, "validation")

    def test_invalid_list_never_selects_pages(self):
        entry = {"url": "/news/1.html"}
        for data in ([], [entry] * 2, [entry] * 4, [{"url": "//other.example/news/2.html"}],
                     [{"url": "/vip/news/1.html"}], [dict(entry, AppID=0)], [entry, {"url": "/news/../1.html"}]):
            http = Mock()
            http.fetch.return_value = dict(final_url=yicai.BASE + "/api/ajax/getlatest",
                                          content_type="application/json", body=json.dumps(data).encode(),
                                          retrieved_at="2026-12-31T00:00:00Z", sha256="a" * 64)
            with self.assertRaises(ValueError):
                yicai.observe("latest", http, {"reads": []})
            self.assertEqual(http.fetch.call_count, 1)

    def test_timeout_location_and_no_retries(self):
        for phase in ("connect", "tls", "request", "headers", "body"):
            context = Mock(check_hostname=True, verify_mode=yicai.probe.ssl.CERT_REQUIRED)
            connection, sock = Mock(), Mock()
            context.wrap_socket.return_value = sock
            response = connection.getresponse.return_value
            response.status = 200
            response.getheader.side_effect = lambda name, default=None: default
            response.getheaders.return_value = []
            connect = Mock(return_value=sock)
            action = {"connect": connect, "tls": context.wrap_socket, "request": connection.request,
                      "headers": connection.getresponse, "body": response.read}[phase]
            action.side_effect = socket.timeout()
            reader = self.reader(resolve=lambda *_: ["1.1.1.1"], connect=connect, context=context)
            with patch.object(yicai.probe.http.client, "HTTPConnection", return_value=connection):
                with self.assertRaisesRegex(ValueError, "timeout"):
                    yicai.observe("brief", reader, {"reads": []})
            self.assertEqual(reader.last_phase, phase)
            self.assertEqual(connect.call_count, 1)
            self.assertEqual(action.call_count, 1)


if __name__ == "__main__":
    unittest.main()
