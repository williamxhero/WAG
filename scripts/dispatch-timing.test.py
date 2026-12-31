from contextlib import closing
from pathlib import Path
import runpy
import sqlite3
import tempfile
import unittest

report = runpy.run_path(str(Path(__file__).with_name("dispatch-timing.py")))["report"]


class TimingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "ledger #1.sqlite"
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE attempts(dispatch_id,attempt_id,engine,phase,outcome,account_boot,
                                      reserved_mono,finished_mono,elapsed);
                INSERT INTO attempts VALUES
                ('historic',1,'a','legacy','ok','old',NULL,NULL,NULL),
                ('direct',2,'b','engine_http','ok','boot',3,4,1),
                ('connect',3,'c','proxy_connect','timeout','boot',5,7,2),
                ('private',4,'d','proxy_connect','timeout','boot',8,10.33,2.33),
                ('private',5,'d','engine_http','timeout','boot',10,10.33,2.33);
            """)

    def test_limit_counts_dispatches_and_does_not_sum_duplicate_durations(self):
        before = self.path.read_bytes()
        self.assertEqual(report(self.path, 1), [dict(engine="d", last_attempt=5, reservations=2,
            phases=["proxy_connect", "engine_http"], outcome="timeout", elapsed_ms=2330,
            before_http_reservation_ms=2000, after_http_reservation_ms=330)])
        self.assertEqual(self.path.read_bytes(), before)

    def test_single_phase_and_history(self):
        _, connect, direct, historic = report(self.path, 20)
        self.assertNotIn("after_http_reservation_ms", connect)
        self.assertEqual(direct["after_http_reservation_ms"], 1000)
        self.assertNotIn("elapsed_ms", historic)

    def test_pending_has_no_duration_and_invalid_clock_is_rejected(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE attempts SET outcome=NULL WHERE attempt_id=5")
            db.commit()
            self.assertEqual(report(self.path, 1)[0]["outcome"], "pending")
            db.execute("UPDATE attempts SET outcome='timeout', reserved_mono=12 WHERE attempt_id=5")
            db.commit()
            with self.assertRaises(ValueError):
                report(self.path, 1)


if __name__ == "__main__":
    unittest.main()
