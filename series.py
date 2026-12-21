"""Local library of series, glossaries and previously translated pages."""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import re
import sqlite3
import unicodedata


LIBRARY = Path(__file__).resolve().parent / "library"
_DB = "series.sqlite3"
_MARKER = re.compile(
    r"(?:^|[\s.\-–—(\[])(?:chapter|chap|ch|c|volume|vol|v|book|том|т|глава|гл|розділ|"
    r"розд|частина|часть|випуск|выпуск)[\s.#:\-]*(?:No\.?\s*)?\d+|"
    r"第?\s*[0-9一二三四五六七八九十百]+\s*[巻卷話话章]",
    re.I,
)


def clean(name: str) -> str:
    """Produce one safe Windows directory component for a category."""
    name = unicodedata.normalize("NFKC", name)
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]|\.\.+', " ", name)
    name = " ".join(name.split()).strip(" .")[:80].rstrip(" .")
    if re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|CLOCK\$|(?:COM|LPT)\d",
                    name.partition(".")[0].strip(), re.I):
        name = "_" + name[:79].rstrip(" .")
    return name or "Без назви"


def guess(path: Path) -> str:
    """Group chapter numbers, translated copies, page ranges and volume suffixes."""
    path = Path(path)
    title = unicodedata.normalize("NFKC", path.stem)
    title = re.sub(r"_uk(?:_edit|_clean)?(?: \(\d+\))?$", "", title, flags=re.I)
    title = title.replace("_", " ")
    marker = _MARKER.search(title)
    if marker:
        title = title[:marker.start()]
    else:
        title = re.sub(r"(?:^|[\s.#\-–—]+)\d+(?:[.,]\d+)?(?:\s*[-–—]\s*\d+)?$", "", title)
    return clean(title.strip(" .-–—") or path.parent.name or path.stem)


@contextmanager
def _write(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        # Serialize read/modify/write even when a worker finishes during a GUI edit.
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS series (
            key TEXT PRIMARY KEY, name TEXT, notes TEXT DEFAULT '',
            glossary TEXT DEFAULT '{}', removed TEXT DEFAULT '[]')""")
        db.execute("""CREATE TABLE IF NOT EXISTS chapters (
            id INTEGER PRIMARY KEY, key TEXT, digest TEXT, filename TEXT, summary TEXT,
            UNIQUE(key, digest))""")
        db.execute("CREATE INDEX IF NOT EXISTS chapter_order ON chapters(key, id)")
        db.execute("""CREATE TABLE IF NOT EXISTS pages (
            chapter INTEGER, page INTEGER, pairs TEXT, PRIMARY KEY(chapter, page))""")
        db.execute("""CREATE TABLE IF NOT EXISTS examples (
            key TEXT, language TEXT, original TEXT, source TEXT, target TEXT,
            PRIMARY KEY(key, language, original))""")
        yield db


def _library() -> Path:
    # Test workers inherit the same isolated library as the desktop process.
    return Path(os.environ.get("MOVAMANGA_LIBRARY") or LIBRARY)


def names() -> list[str]:
    path = _library() / _DB
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path)) as db:
        return [r[0] for r in db.execute("SELECT name FROM series ORDER BY key")]


def _terms(glossary):
    return {s.strip().casefold(): (s.strip(), t.strip()) for s, t in glossary.items()
            if s.strip() and t.strip()}


class Memory:
    def __init__(self, name: str, root: Path | None = None):
        self.path = (root or _library()) / _DB
        self.name = clean(name)
        self.key = self.name.casefold()
        self.notes = ""
        self.glossary = {}
        self._known_keys = set()
        self.chapters = []
        if self.path.is_file():
            with closing(sqlite3.connect(self.path)) as db:
                self._load(db)

    def _load(self, db):
        row = db.execute("SELECT name, notes, glossary FROM series WHERE key=?", (self.key,)).fetchone()
        if row:
            self.name, self.notes, terms = row
            self.glossary = json.loads(terms)
            self._known_keys = set(_terms(self.glossary))
            self.chapters = db.execute("SELECT filename, summary FROM chapters WHERE key=? ORDER BY id",
                                       (self.key,)).fetchall()

    def _merge(self, db, terms, notes=None):
        db.execute("INSERT OR IGNORE INTO series(key, name) VALUES (?, ?)", (self.key, self.name))
        existing, removed = db.execute("SELECT glossary, removed FROM series WHERE key=?",
                                       (self.key,)).fetchone()
        known = _terms(json.loads(existing))
        blocked = set(json.loads(removed))
        incoming = _terms(terms)
        if notes is not None:
            # Deleting a bad suggestion should survive the next model response.
            blocked.update(self._known_keys - incoming.keys())
            blocked.difference_update(incoming)
            known.update(incoming)
            db.execute("UPDATE series SET notes=? WHERE key=?", (notes, self.key))
        else:
            for key, pair in incoming.items():
                known.setdefault(key, pair)
        glossary = dict(pair for key, pair in known.items() if key not in blocked)
        db.execute("UPDATE series SET glossary=?, removed=? WHERE key=?",
                   (json.dumps(glossary, ensure_ascii=False), json.dumps(sorted(blocked)), self.key))

    def samples(self, language):
        if not self.path.is_file():
            return []
        with closing(sqlite3.connect(self.path)) as db:
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='examples'").fetchone():
                return []
            return db.execute("""SELECT source,target FROM examples WHERE key=? AND language=?
                              ORDER BY rowid DESC LIMIT 3000""", (self.key, language)).fetchall()

    def _learn(self, db, language, pairs):
        if language not in ("en", "ja", "ru"):
            raise ValueError("Невідома мова прикладів.")
        values = []
        for src, dst in pairs:
            if not isinstance(src, str) or not isinstance(dst, str):
                raise ValueError("Приклад повинен містити дві текстові репліки.")
            src, dst = " ".join(src.split()), " ".join(dst.split())
            if (not src or not dst or max(len(src), len(dst)) > 1500
                    or not re.search("[а-яА-ЯіІїЇєЄґҐ]", dst)):
                raise ValueError("Перевірте текст оригіналу та українського перекладу.")
            values.append((self.key, language, src.casefold(), src, dst))
        db.executemany("INSERT OR REPLACE INTO examples VALUES (?,?,?,?,?)", values)

    def learn(self, language, pairs):
        with _write(self.path) as db:
            self._merge(db, {})
            self._learn(db, language, pairs)

    def configure(self, notes: str, glossary: dict[str, str], *, language="en", examples=()):
        with _write(self.path) as db:
            self._merge(db, glossary, notes)
            self._learn(db, language, examples)
            self._load(db)

    def commit(self, digest: str, filename: str, pages: dict[int, list[tuple[str, str]]],
               terms: dict[str, str], summary: str):
        """Publish only the pages that were successfully written to this PDF."""
        with _write(self.path) as db:
            self._merge(db, terms)
            chapter, = db.execute("""
                INSERT INTO chapters(key,digest,filename,summary) VALUES (?,?,?,?)
                ON CONFLICT(key,digest) DO UPDATE SET filename=excluded.filename,
                    summary=COALESCE(NULLIF(excluded.summary, ''), chapters.summary)
                RETURNING id""", (self.key, digest, Path(filename).name, summary.strip())).fetchone()
            db.executemany("INSERT OR REPLACE INTO pages(chapter,page,pairs) VALUES (?,?,?)",
                           ((chapter, i, json.dumps(pairs, ensure_ascii=False))
                            for i, pairs in pages.items()))
            self._load(db)

    def history(self, digest: str, page: int) -> str:
        """Bounded context in reading order. Never use a later scene on a rerun."""
        if not self.path.is_file():
            return ""
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT id FROM chapters WHERE key=? AND digest=?",
                             (self.key, digest)).fetchone()
            end = row[0] if row else 2**63 - 1
            summaries = db.execute("""
                SELECT summary FROM chapters WHERE key=? AND id<? AND summary!=''
                ORDER BY id DESC LIMIT 3""", (self.key, end)).fetchall()
            story = "\n".join(s[-220:] for s, in reversed(summaries))
            # Read backwards to avoid loading an entire volume into the prompt.
            recent = []
            remaining = 1400 - len(story)
            rows = db.execute("""
                SELECT pairs FROM chapters c JOIN pages p ON p.chapter=c.id
                WHERE c.key=? AND (c.id<? OR (c.id=? AND p.page<?))
                ORDER BY c.id DESC, p.page DESC""", (self.key, end, end, page))
            for pairs, in rows:
                for src, dst in reversed(json.loads(pairs)):
                    if not dst.strip():
                        continue
                    line = f"{src[:280]} → {dst[:320]}"
                    if len(line) + 1 > remaining:
                        remaining = 0
                        break
                    recent.append(line)
                    remaining -= len(line) + 1
                if remaining <= 0:
                    break
            return "\n".join(([story] if story else []) + recent[::-1])
