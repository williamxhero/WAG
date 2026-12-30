"""Durable suppression for admitted subscriptions. No network or scheduling."""
import hashlib
import os
from pathlib import Path
import sqlite3
import stat
import time

from spec82_snapshot_batch import private_directory


def identity(route, source):
    return hashlib.sha256("\0".join((route, source["host"], source["publisher"])).encode()).hexdigest()


class SubscriptionHealth:
    def __init__(self, directory, *, clock=time.time, readonly=False):
        directory = Path(directory)
        private_directory(directory)
        path = directory / "subscription-health.sqlite"
        self.clock = clock
        created = False
        if not readonly:
            try:
                os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                created = True
            except FileExistsError:
                pass
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.geteuid()
                or info.st_mode & 0o077):
            raise ValueError("unsafe health ledger")
        mode = "ro" if readonly else "rw"
        self.db = sqlite3.connect(path.absolute().as_uri() + "?mode=" + mode, uri=True, timeout=0)
        try:
            if created:
                self.db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE sources(id TEXT PRIMARY KEY, binding TEXT NOT NULL, disabled TEXT, reason TEXT);
                    CREATE TABLE links(id TEXT, digest BLOB, PRIMARY KEY(id,digest)) WITHOUT ROWID;
                    CREATE TABLE days(id TEXT, day INTEGER, result INTEGER, PRIMARY KEY(id,day)) WITHOUT ROWID;
                    PRAGMA user_version=1;
                    COMMIT;
                """)
            if self.db.execute("PRAGMA user_version").fetchone() != (1,):
                raise ValueError("invalid health ledger")
        except Exception:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def check(self, route, source, urls=None):
        """None checks admission, an empty list records an actual failed/empty fetch."""
        name = source["source_id"]
        binding = identity(route, source)
        with self.db as db:
            db.execute("BEGIN IMMEDIATE")
            day = int(self.clock() // 86400)
            db.execute("INSERT OR IGNORE INTO sources(id,binding) VALUES(?,?)", (name, binding))
            stored, disabled = db.execute("SELECT binding,disabled FROM sources WHERE id=?", (name,)).fetchone()
            if binding != stored:
                raise ValueError("subscription identity changed")
            if disabled:
                return False
            latest, = db.execute("SELECT max(day) FROM days WHERE id=?", (name,)).fetchone()
            if latest is not None and latest > day:
                raise ValueError("subscription clock rollback")
            # A late next run must not lose a streak already complete before the gap.
            end = min(day, latest + 1) if latest is not None else day
            count, maximum = db.execute(
                "SELECT count(*),max(result) FROM days WHERE id=? AND day>=? AND day<?",
                (name, end - 30, end)).fetchone()
            if urls is None and count == 30 and maximum < 2:
                reason = "fetch_failed" if maximum == 0 else "no_new_content"
                db.execute("UPDATE sources SET disabled=date(?,'unixepoch'),reason=? WHERE id=?",
                           (day * 86400, reason, name))
                return False
            if urls is not None:
                result = int(bool(urls))
                for url in urls:
                    key = hashlib.sha256(url.encode()).digest()
                    if db.execute("INSERT OR IGNORE INTO links VALUES(?,?)", (name, key)).rowcount:
                        result = 2
                db.execute("""INSERT INTO days VALUES(?,?,?) ON CONFLICT(id,day)
                              DO UPDATE SET result=max(result,excluded.result)""", (name, day, result))
                db.execute("DELETE FROM days WHERE id=? AND day<?", (name, day - 30))
            return True

    def monthly(self, month):
        return [{"source_id": name, "disabled_on": day, "reason": reason}
                for name, day, reason in self.db.execute(
                    "SELECT id,disabled,reason FROM sources WHERE substr(disabled,1,7)=? ORDER BY id", (month,))]
