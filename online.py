"""Opt-in anonymous MyMemory lookups. No uploads to the translation memory."""
from contextlib import closing
import html
from http.client import HTTPException, HTTPSConnection
import json
import re
import sqlite3
import time
from urllib.parse import urlencode

from contextual import Stopped, format_uk, plausible
from series import _library

HOST = "api.mymemory.translated.net"
MAX_DAILY = 5000
MAX_BYTES = 500


def reserve(count, root):
    """Count characters across queue workers, without logging any query text."""
    root.mkdir(exist_ok=True, parents=True)
    with closing(sqlite3.connect(root / "online_usage.sqlite3")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS usage (at INTEGER, amount INTEGER)")
        now = int(time.time())
        db.execute("DELETE FROM usage WHERE at <= ?", (now - 86400,))
        used, = db.execute("SELECT COALESCE(SUM(amount),0) FROM usage").fetchone()
        if used + count > MAX_DAILY:
            return False
        db.execute("INSERT INTO usage VALUES(?,?)", (now, count))
    return True


def request(text, language):
    query = urlencode({"q": text, "langpair": language+"|uk", "mt": 1})
    with closing(HTTPSConnection(HOST, timeout=8)) as conn:
        conn.request("GET", "/get?"+query, headers={
            "User-Agent": "MovaManga/1.0", "Accept": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            return {"responseStatus": response.status}
        payload = response.read(256 * 1024 + 1)
        if len(payload) > 256 * 1024:
            raise ValueError("Oversized response")
        return json.loads(payload)


class MyMemory:
    def __init__(self, cancelled, root=None):
        self.cancelled = cancelled
        self.root = root or _library()
        self.cache = {}
        self.reason = ""
        self.accepted = self.skipped = self.sent = 0
        self.next_request = 0.

    def lookup(self, text, language):
        if self.cancelled():
            raise Stopped
        text = text.strip()
        key = (language, text)
        if key in self.cache:
            return self.cache[key]
        if (self.reason or language not in ("en", "ja", "ru") or not text
                or len(text.encode("utf-8")) > MAX_BYTES or "\n" in text or "\r" in text
                or not any(c.isalpha() for c in text)
                or re.search(r"https?://|\S+@\S+|(?:\d[ -]?){10}", text, re.I)):
            self.skipped += 1
            return ""
        while time.monotonic() < self.next_request:
            if self.cancelled():
                raise Stopped
            time.sleep(.05)
        try:
            if not reserve(len(text), self.root):
                self.reason = "Вичерпано ліміт MyMemory"
                self.skipped += 1
                return ""
            self.sent += 1
            self.next_request = time.monotonic() + 1
            data = request(text, language)
            if self.cancelled():
                raise Stopped
            status = int(data.get("responseStatus", 0))
            if status == 429 or data.get("quotaFinished") in (True, "true", 1):
                self.reason = "Вичерпано ліміт MyMemory"
            elif status != 200:
                self.reason = "MyMemory не відповідає"
            else:
                raw = data["responseData"]["translatedText"]
                if isinstance(raw, str):
                    value = format_uk(html.unescape(raw))
                    if (plausible(text, value, language) and not re.search(
                            r"<[^>]*>|MYMEMORY|https?://|[\x00-\x1f]", value, re.I)):
                        self.cache[key] = value
                        self.accepted += 1
                        return value
        except (OSError, sqlite3.Error, HTTPException, ValueError, TypeError, KeyError, AttributeError):
            self.reason = "Немає зв’язку з MyMemory"
        self.skipped += 1
        self.cache[key] = ""
        return ""
