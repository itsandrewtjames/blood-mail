"""Local-only mail preferences. No background daemon or Gmail label edits."""

import sqlite3
import time
from datetime import UTC, datetime


class LocalStore:
    def __init__(self, db, account):
        self.account = account
        # Only the single HTTP service thread accesses the connection after setup.
        self.db = sqlite3.connect(db, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS snoozed(
                account TEXT, thread TEXT, due REAL, PRIMARY KEY(account,thread));
            CREATE TABLE IF NOT EXISTS snippets(
                account TEXT, shortcut TEXT COLLATE NOCASE, content TEXT,
                PRIMARY KEY(account,shortcut));
        """)

    def reminders(self):
        with self.db:
            self.db.execute(
                "DELETE FROM snoozed WHERE account=? AND due<=?",
                (self.account, time.time()),
            )
            return dict(
                self.db.execute(
                    "SELECT thread,due FROM snoozed WHERE account=? ORDER BY due",
                    (self.account,),
                )
            )

    def snooze(self, threads, due):
        if not threads or len(threads) > 100 or due <= time.time():
            raise ValueError("Choose a future time and up to 100 conversations")
        with self.db:
            self.db.executemany(
                "INSERT OR REPLACE INTO snoozed VALUES(?,?,?)",
                [(self.account, t, due) for t in threads],
            )

    def wake(self, verb, data):
        if verb == "GET":
            return {
                "threads": [
                    {
                        "threadId": k,
                        "scheduledFor": datetime.fromtimestamp(v, UTC)
                        .isoformat(timespec="milliseconds")
                        .replace("+00:00", "Z"),
                        "status": "PENDING",
                    }
                    for k, v in self.reminders().items()
                ]
            }
        threads = data["threadIds"]
        if verb == "DELETE":
            with self.db:
                self.db.executemany(
                    "DELETE FROM snoozed WHERE account=? AND thread=?",
                    [(self.account, t) for t in threads],
                )
            return {"unsnoozedThreadIds": threads}
        if verb == "POST":
            self.snooze(
                threads, datetime.fromisoformat(data["snoozedUntil"]).timestamp()
            )
            return {"succeededThreadIds": threads}
        raise ValueError("Unknown reminder command")

    def snippets(self, verb, data):
        if verb == "GET":
            return {
                "snippets": [
                    {"shortcut": k, "content": v}
                    for k, v in self.db.execute(
                        "SELECT shortcut,content FROM snippets WHERE account=? ORDER BY shortcut",
                        (self.account,),
                    )
                ]
            }
        if verb != "POST" or not data["shortcut"] or not data["content"]:
            raise ValueError("Missing snippet")
        with self.db:
            self.db.execute(
                "INSERT INTO snippets VALUES(?,?,?)",
                (self.account, data["shortcut"], data["content"]),
            )
        return {"snippet": data}
