"""One networkless RSSHub policy route. Only SafeHTTP can contact the publisher."""
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading

from spec82_snapshot_batch import unique_fields

MODE = "isolated_gov_v1"
ORIGIN = "http://127.0.0.1:18081"
ROUTE = "/gov/zhengce/zuixin"
FEED = ORIGIN + ROUTE + "?sorted=false&limit=3"
IMAGE = "ghcr.io/diygod/rsshub@sha256:f22e220382555e9963dea224b7e70c80e0ca73dce26dc5c6ea1705a976113efa"
BRIDGE = Path(__file__).resolve().parents[1] / "runtime/rsshub/government-bridge.mjs"
BASE = "https://www.gov.cn"
INDEX = BASE + "/zhengce/zuixin/"
# These checks guard against policy drift. Operator approval is still required.
REVIEWS = {
    BASE + "/robots.txt": "5291b88da747d0481465f4c92e13eb5dbc8dccb981bcb47ab7f2db66275bd375",
    BASE + "/home/2014-02/23/content_5046258.htm": "35a655fb198ed41eb643c2c25ec6fbdd45943e637bba662dbcffea0b176733d4",
}
MAX_BYTES = 1048576
MAX_LINE = 4 * ((MAX_BYTES + 2) // 3) + 64


def sha(data):
    return hashlib.sha256(data).hexdigest()


def options(routes, retain, origin, image):
    fields = {"source_id", "publisher", "tier", "host", "robots_terms_approved",
              "rsshub_article_limit", "rsshub_transport"}
    source = routes.get(ROUTE, {})
    if (retain or set(routes) != {ROUTE} or set(source) != fields or origin != ORIGIN
            or image != IMAGE or source["rsshub_transport"] != MODE
            or source["host"] != "www.gov.cn" or source["tier"] != "T1"
            or source["robots_terms_approved"] is not True
            or type(source["rsshub_article_limit"]) is not int or source["rsshub_article_limit"] != 3):
        raise ValueError("unsupported RSSHub transport")
    return {"mode": MODE, "image": IMAGE, "bridge_sha256": sha(BRIDGE.read_bytes()),
            "reader_sha256": sha(Path(__file__).read_bytes()), "review_sha256": dict(REVIEWS),
            "max_review_reads": 2, "max_discovery_reads": 3, "max_article_reads": 3,
            "max_redirects": 0, "max_requests_including_loopback": 9}


class Publisher:
    """Enforce the pinned handler's phases and reuse its exact article bytes."""
    def __init__(self, http, source):
        self.http = http
        self.source = source
        self.directory = None
        self.listed = False
        self.articles = {}
        self.reviewed = False

    def read(self, url):
        response = self.http.fetch(url, "page", "upstream:" + sha(url.encode()), publisher=self.source)
        if response["final_url"] != url:
            raise ValueError("publisher_not_admitted")
        return response

    def review(self):
        for url, expected in REVIEWS.items():
            if self.read(url)["sha256"] != expected:
                raise ValueError("publisher_policy_changed")
        self.reviewed = True

    def request(self, url, kind):
        if not self.reviewed or not isinstance(url, str) or len(url) > 2048:
            raise ValueError("publisher_not_admitted")
        if self.directory is None and kind == "html" and url == INDEX:
            self.directory = INDEX
        elif (self.directory == INDEX and not self.listed and not self.articles
              and kind == "html" and re.fullmatch(re.escape(INDEX) + r"[a-zA-Z0-9_-]{1,64}/", url)):
            self.directory = url
        elif (self.directory and not self.listed and not self.articles and kind == "json"
              and re.fullmatch(re.escape(self.directory) + r"[a-zA-Z0-9_-]{1,96}\.json", url)):
            self.listed = True
        elif (self.directory and kind == "html" and len(self.articles) < 3 and url not in self.articles
              and re.fullmatch(re.escape(BASE) + r"/zhengce/(?:content/)?[0-9]{6}/content_[0-9]{1,16}\.htm", url)):
            self.articles[url] = self.read(url)
            return self.articles[url]["body"]
        else:
            raise ValueError("publisher_not_admitted")
        return self.read(url)["body"]


def docker_command(config, expected):
    source = BRIDGE.read_bytes()
    if sha(source) != expected:
        raise ValueError("bridge_changed")
    return ["docker", "--config", config, "run", "--rm", "-i", "--pull", "never",
            "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--log-driver", "none", "--user", "65534:65534", "--pids-limit", "128", "--memory", "768m",
            "--env", "PORT=18081", "--env", "LISTEN_INADDR_ANY=false", "--env", "CACHE_TYPE=memory",
            "--entrypoint", "node", IMAGE, "--input-type=module", "-e", source.decode("utf-8")]


def exchange(reader, writer, start, request):
    def receive(limit):
        line = reader.readline(limit + 1)
        if not line.endswith(b"\n") or len(line) > limit:
            raise ValueError("invalid_bridge_message")
        message = json.loads(line, object_pairs_hook=unique_fields)
        if not isinstance(message, dict):
            raise ValueError("invalid_bridge_message")
        return message

    message = receive(64)
    if set(message) != {"ready"} or message["ready"] is not True:
        raise ValueError("invalid_bridge_message")
    start()
    writer.write(b"start\n")
    writer.flush()
    # One index, one optional subdirectory, one optional JSON, three articles.
    for turn in range(7):
        message = receive(MAX_LINE)
        if set(message) == {"feed", "status"}:
            if type(message["status"]) is not int or not 100 <= message["status"] <= 599:
                raise ValueError("invalid_bridge_message")
            if not isinstance(message["feed"], str):
                raise ValueError("invalid_bridge_message")
            data = base64.b64decode(message["feed"], validate=True)
            if len(data) > MAX_BYTES:
                raise ValueError("byte_cap")
            return message["status"], data
        if turn >= 6 or set(message) != {"get", "kind"}:
            raise ValueError("invalid_bridge_message")
        body = request(message["get"], message["kind"])
        if len(body) > MAX_BYTES:
            raise ValueError("byte_cap")
        writer.write(base64.b64encode(body) + b"\n")
        writer.flush()
    raise ValueError("invalid_bridge_message")


def isolated_feed(expected, start, request):
    # A private empty client config also prevents Docker's automatic proxy injection.
    with tempfile.TemporaryDirectory(prefix="wag141-docker-") as config:
        command = docker_command(config, expected)
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as child:
            timer = threading.Timer(185, child.kill)
            timer.daemon = True
            timer.start()
            try:
                result = exchange(child.stdout, child.stdin, start, request)
                if child.stdout.read(1) or child.wait(timeout=5) != 0:
                    raise ValueError("invalid_bridge_message")
                return result
            finally:
                timer.cancel()
                child.stdin.close()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
