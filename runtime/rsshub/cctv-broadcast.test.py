"""Check the calendar boundary before any daily page is read."""
import importlib
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
broadcast = importlib.import_module("cctv-broadcast")
LINKS = [broadcast.INDEX + "day/" + date + ".shtml" for date in ("20270101", "20261231", "20261230")]


def rss(links):
    return dict(format="rss", pubdate_items=3, items=[dict(page_url=link) for link in links])


class BroadcastTests(unittest.TestCase):
    def test_only_consecutive_dates_on_fixed_host(self):
        self.assertEqual(broadcast.validate(rss(LINKS)), LINKS)
        for link in (LINKS[1], LINKS[0] + "?x=1", LINKS[0].replace("tv.cctv.com", "other.example.org"),
                     LINKS[0].replace("20270101", "20270231"), LINKS[0].replace("20270101", "20270102")):
            reader = Mock(return_value="calendar")
            with patch.object(broadcast, "render_fixture", return_value=rss([link, *LINKS[1:]])):
                with self.assertRaises(ValueError):
                    broadcast.sample(reader)
            reader.assert_called_once_with(broadcast.INDEX)

    def test_invalid_first_day_stops_sample(self):
        reader = Mock(side_effect=["calendar", "<li><a href='/'>No title</a></li>"])
        with patch.object(broadcast, "render_fixture", return_value=rss(LINKS)) as handler:
            with self.assertRaisesRegex(ValueError, "invalid_feed"):
                broadcast.sample(reader)
        self.assertEqual(reader.call_count, 2)
        self.assertEqual(handler.call_count, 1)

    def test_preview_alone_never_completes_a_sample(self):
        reader = Mock(return_value="<li><a href='/' title='News'>News</a></li>")
        with patch.object(broadcast, "render_fixture", side_effect=[rss(LINKS), rss(LINKS[:2])]):
            with self.assertRaisesRegex(ValueError, "invalid_feed"):
                broadcast.sample(reader)
        self.assertEqual(reader.call_count, 4)


if __name__ == "__main__":
    unittest.main()
