"""Editable local sessions. A .mova archive contains text, boxes and masks, no PDFs."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from engine import SOURCE_SCRIPTS, available_path, open_pdf


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(work, source, output, font, series_name=""):
    path = available_path(output.with_suffix(".mova"))
    identity = json.loads((work / "identity.json").read_text())
    if digest(source) != identity[0]:
        raise ValueError("Оригінал змінився. Перевірте файл.")
    info = {"version": 1, "source": source.name, "output": output.name,
            "result_hash": digest(output), "font": font, "identity": identity, "series": series_name}
    with ZipFile(path, "x", ZIP_DEFLATED, compresslevel=2) as z:
        z.writestr("session.json", json.dumps(info, ensure_ascii=False))
        for page in work.glob("*.json"):
            if page.stem.isdecimal():
                z.write(page, page.name)
    return path


def restore(path, work, choose):
    def locate(name, signature, title):
        if not isinstance(name, str) or not name.lower().endswith(".pdf") or any(c in name for c in "/\\:"):
            raise ValueError("Некоректна назва PDF у проєкті.")
        for folder in (path.parent, path.parent.parent, Path(__file__).resolve().parent):
            candidate = folder / name
            if candidate.is_file() and digest(candidate) == signature:
                return candidate
        selected = choose(title + " — " + name)
        if not selected:
            raise InterruptedError
        if digest(Path(selected)) != signature:
            raise ValueError(f"Цей проєкт потребує іншого файлу — {name}.")
        return Path(selected)

    with ZipFile(path) as z:
        if z.getinfo("session.json").file_size > 16384:
            raise ValueError("Пошкоджені параметри проєкту.")
        info = json.loads(z.read("session.json"))
        sha, lang, edge, pages = info["identity"]
        if (info["version"] != 1 or lang not in SOURCE_SCRIPTS or edge not in (1600,2000,3200)
                or info["font"] not in ("auto","comic","sans","print","serif")):
            raise ValueError("Формат проєкту не підтримується.")
        source = locate(info["source"], sha, "Знайдіть оригінал")
        output = locate(info["output"], info["result_hash"], "Знайдіть переклад")
        with open_pdf(source) as doc, open_pdf(output) as translated:
            if len(translated) != len(doc) or (pages is not None and
                    (len(pages) != 1 or type(pages[0]) is not int or not 0 <= pages[0] < len(doc))):
                raise ValueError("Невірна кількість сторінок.")
            count = empty = 0
            for i in range(len(doc)) if pages is None else pages:
                name = f"{i}.json"
                if z.getinfo(name).file_size > 48_000_000:
                    raise ValueError("Завелика сторінка проєкту.")
                content = z.read(name)
                data = json.loads(content)
                w, h = data["size"]
                if min(w,h) <= 0 or max(w,h) not in (edge, edge+1) or len(data["regions"]) > 3000:
                    raise ValueError("Пошкоджена розмітка.")
                active = 0
                for item in data["regions"]:
                    x, y, a, b = item["box"]
                    if not (0 <= x < a <= w and 0 <= y < b <= h and
                            len(item["source"]) < 65536 and len(item["translation"]) < 65536):
                        raise ValueError("Помилка в координатах або тексті.")
                    if item.get("enabled", True) and item["translation"].strip() not in ("", item["source"]):
                        active += 1
                count += active
                empty += int(active == 0)
                (work / name).write_bytes(content)
        (work / "identity.json").write_text(json.dumps(info["identity"]))
        if isinstance(info.get("series"), str) and info["series"]:
            (work / "series.txt").write_text(info["series"], "utf-8")
        return source, output, lang, edge, pages, info["font"], count, empty
