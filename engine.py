"""PDF pipeline. OCR and rendering stay local in every mode."""
from __future__ import annotations

import base64
from contextlib import ExitStack
import hashlib
import io
import json
import math
import os
import re
import tempfile
from pathlib import Path

import pymupdf as pdf
from PIL import Image, ImageChops
from adaptive import ADAPTIVE, MODES

SOURCE_SCRIPTS = {
    "en": re.compile(r"[A-Za-z]"),
    "ja": re.compile(r"[\u3040-\u30ff\u3400-\u9fff]"),
    "ru": re.compile(r"[А-Яа-яЁё]"),
}


class Cancelled(Exception):
    pass


def open_pdf(filename):
    doc = pdf.open(filename)
    if doc.needs_pass or not doc.is_pdf or not doc.page_count:
        doc.close()
        raise ValueError("Потрібен непорожній PDF без пароля.")
    return doc


def render(page, edge):
    rect = page.rect
    if rect.is_empty or rect.is_infinite:
        raise ValueError(f"Хибний розмір сторінки {page.number + 1}")
    scale = edge / max(rect.width, rect.height)
    pix = page.get_pixmap(matrix=pdf.Matrix(scale, scale), colorspace=pdf.csRGB,
                          alpha=False, annots=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def embedded(page, size, language):
    """Use visible digital text, rejecting empty OCR layers on scans."""
    width, height = size
    sx, sy = width / page.rect.width, height / page.rect.height
    rot = page.rotation_matrix
    result = []
    source_script = SOURCE_SCRIPTS[language]
    for block in page.get_text("dict", flags=pdf.TEXT_PRESERVE_LIGATURES |
                              pdf.TEXT_PRESERVE_WHITESPACE)["blocks"]:
        lines = []
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s.get("alpha", 255)
                     and "glyphless" not in s["font"].lower()
                     and s.get("char_flags", 8) & (8 | 16) and s["text"].strip()]
            if not spans:
                continue
            text = "".join(s["text"] for s in spans).strip()
            if "\ufffd" in text:
                continue
            b = pdf.Rect(line["bbox"]) * rot
            lines.append((b, text, max(spans, key=lambda s: len(s["text"]))))
        if not lines:
            continue
        # A PDF block can contain two distant bubbles on the same baseline.
        groups = []
        for box, text, face in lines:
            for group in groups:
                other = group["rect"]
                dx = max(0, other.x0-box.x1, box.x0-other.x1)
                dy = max(0, other.y0-box.y1, box.y0-other.y1)
                if dx < face["size"] * 0.85 and dy < face["size"] * 0.7:
                    group["rect"] = other | box
                    group["parts"].append(text)
                    break
            else:
                groups.append(dict(rect=box, parts=[text], face=face))
        for group in groups:
            face, box = group["face"], group["rect"]
            text = ("" if language == "ja" else " ").join(group["parts"])
            if not source_script.search(text):
                continue
            r = [max(0, math.floor(box.x0*sx)), max(0, math.floor(box.y0*sy)),
                 min(width, math.ceil(box.x1*sx)), min(height, math.ceil(box.y1*sy))]
            if r[2] - r[0] > 4 and r[3] - r[1] > 4:
                result.append(dict(box=r, source=text, family=face["font"],
                                   bold=bool(face["flags"] & 16), italic=bool(face["flags"] & 2)))
    return result


def detect(page, image, language, recognizer, cancelled):
    native = embedded(page, image.size, language)
    # Hybrid PDFs can have a digital heading above a scanned comic.
    if native and not any(pdf.Rect(info["bbox"]).get_area() > page.rect.get_area() * .28
                          for info in page.get_image_info()):
        return native
    for scan in recognizer.recognize(image, language, cancelled=cancelled):
        box = pdf.Rect(scan["box"])
        if any((box & pdf.Rect(n["box"])).get_area() >
               .35 * min(box.get_area(), pdf.Rect(n["box"]).get_area()) for n in native):
            continue
        native.append(scan)
    return native


def save_page(path, image_size, regions):
    """Serialize review data without copying page images or using pickle."""
    packed = []
    for r in regions:
        item = {k: r[k] for k in ("source", "translation", "family", "bold", "italic", "enabled",
                                 "needs_review", "ocr_alternative")
                if k in r}
        item["box"] = list(map(int, r["box"]))
        if "confidence" in r:
            item["confidence"] = float(r["confidence"])
        if r.get("mask") is not None:
            buffer = io.BytesIO()
            Image.fromarray(r["mask"]).save(buffer, format="PNG")
            item["png"] = base64.b64encode(buffer.getvalue()).decode("ascii")
        packed.append(item)
    temp = path.with_suffix(".writing")
    temp.write_text(json.dumps(dict(size=image_size, regions=packed), ensure_ascii=False), "utf-8")
    temp.replace(path)


def load_page(path, masks=True):
    data = json.loads(path.read_text("utf-8"))
    for item in data["regions"]:
        png = item.pop("png", None)
        if masks and png:
            import numpy as np
            with Image.open(io.BytesIO(base64.b64decode(png))) as im:
                item["mask"] = np.asarray(im.convert("L"))
    return tuple(data["size"]), data["regions"]


def overlay(page, original, result):
    """Only store the altered portions. Original images are never recompressed."""
    import cv2
    import numpy as np
    diff = ImageChops.difference(original, result)
    if not diff.getbbox():
        return
    # Merge glyphs in a coarse binary grid, then recover tight pixel bounds.
    step = 18
    w, h = original.size
    delta = np.asarray(diff.convert("L").point(lambda x: 255 if x else 0))
    pad = np.pad(delta, ((0, -h % step), (0, -w % step)))
    grid = pad.reshape(pad.shape[0]//step, step, -1, step).max(axis=(1, 3))
    grid = cv2.dilate(grid, np.ones((3, 3), np.uint8))
    clusters, _ = cv2.findContours(grid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    sx, sy = page.rect.width / w, page.rect.height / h
    page.wrap_contents()
    for cluster in clusters:
        x, y, a, b = cv2.boundingRect(cluster)
        roi = (x*step, y*step, min(w, (x+a)*step), min(h, (y+b)*step))
        tight = diff.crop(roi).getbbox()
        if not tight:
            continue
        l, t, r, d = (max(0, tight[0]+roi[0]-2), max(0, tight[1]+roi[1]-2),
                      min(w, tight[2]+roi[0]+2), min(h, tight[3]+roi[1]+2))
        rect = pdf.Rect(l*sx, t*sy, r*sx, d*sy) * page.derotation_matrix
        buf = io.BytesIO()
        result.crop((l, t, r, d)).save(buf, "PNG", compress_level=1)
        page.insert_image(rect, stream=buf.getvalue(), rotate=page.rotation,
                          overlay=True, keep_proportion=False)


def available_path(path):
    if not path.exists():
        return path
    for n in range(2, 100000):
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(path)


def publish(doc, destination, stop):
    """Save beside the destination, validate, then commit with no replacement."""
    destination = Path(destination)
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".mova-", suffix=".tmp",
                                     delete=False) as handle:
        tmp = Path(handle.name)
    try:
        doc.save(tmp, deflate=True, garbage=1)
        with open_pdf(tmp) as check:
            if len(check) != len(doc):
                raise ValueError("Після запису змінилася кількість сторінок.")
        if stop():
            raise Cancelled
        while True:
            path = available_path(destination)
            try:
                if os.name == "nt":
                    tmp.rename(path)  # On Windows rename fails if the target already exists.
                else:
                    os.link(tmp, path)
                return path
            except FileExistsError:
                continue
    finally:
        tmp.unlink(missing_ok=True)


def _prepare_quality(doc, numbers, work, language, edge, recognizer, adaptive, report, cancelled):
    """Keep only dialogue in RAM. Reuse masks from disk for final lettering."""
    from contextual import Stopped
    groups = {}
    positions = {pg:i for i,pg in enumerate(numbers)}
    def progress(pg, step, label):
        if cancelled():
            raise Cancelled
        report(page=pg+1,current=positions[pg],total=len(numbers),translated=0,
               phase=step,phases=6,stage=f"{step+1}/6 · {label}")
    for pg in numbers:
        progress(pg, 0, "Розпізнаю текст")
        if (work / f"{pg}.json").exists():
            continue
        image = render(doc[pg], edge)
        regions = detect(doc[pg], image, language, recognizer, cancelled)
        if cancelled():
            raise Cancelled
        save_page(work / f"{pg}.ocr", image.size, regions)
        groups[pg] = [r["source"] for r in regions]
    try:
        completed = adaptive.quality(groups, progress)
    except Stopped:
        raise Cancelled from None
    for pg, results in completed.items():
        if cancelled():
            raise Cancelled
        path = work / f"{pg}.ocr"
        size, regions = load_page(path)
        for index,(region,text) in enumerate(zip(regions,results,strict=True)):
            region["translation"] = text
            if index in adaptive.flags.get(pg, ()):
                region["needs_review"] = True
        save_page(work / f"{pg}.json",size,regions)
        path.unlink()


def process(source, destination, work, language="en", edge=2000, font="auto",
            pages=None, report=lambda **kw: None, cancelled=lambda: False, review=False,
            mode="fast", series_name=""):
    from lettering import typeset
    from recognition import Recognizer, missing_models
    from translation import Translator, missing_models as missing_translation
    import cv2

    cv2.setNumThreads(2)
    if mode not in MODES or language not in SOURCE_SCRIPTS or edge not in (1600, 2000, 2800, 3200):
        raise ValueError("Невідомі параметри перекладу.")
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    identity = work / "identity.json"
    with Path(source).open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    signature = json.dumps([digest, language, edge, pages])
    if identity.exists() and identity.read_text() != signature:
        raise ValueError("Оригінал або параметри змінилися. Відкрийте PDF ще раз.")
    identity.write_text(signature)
    if not review:
        mode_file = work / "mode.txt"
        if mode_file.exists() and mode_file.read_text("utf8") != mode:
            raise ValueError("Для іншого режиму перекладу відкрийте PDF ще раз.")
        mode_file.write_text(mode, "utf8")
        absent = missing_models(language) + missing_translation()
        if absent:
            raise FileNotFoundError("Немає локальних моделей. Виконайте Setup.ps1.\n" + ", ".join(absent))
        recognizer, translator = Recognizer(multipass=mode in ADAPTIVE), Translator()
    found = translated = 0
    blank = []
    memory = contextual = None
    records = {}
    with ExitStack() as stack:
        doc = stack.enter_context(open_pdf(source))
        if series_name or (mode != "fast" and not review):
            from series import Memory, guess
            memory = Memory(series_name or guess(Path(source)))
        if mode != "fast" and not review:
            from contextual import ContextTranslator, Stopped
            if mode in ADAPTIVE:
                from adaptive import Adaptive
                contextual = Adaptive(mode, memory, digest, language, cancelled)
            else:
                contextual = ContextTranslator(memory, digest, cancelled)
            stack.callback(contextual.close)
        numbers = range(len(doc)) if pages is None else pages
        quality = mode == "quality" and not review
        if quality:
            _prepare_quality(doc,numbers,work,language,edge,recognizer,contextual,report,cancelled)
        for position, i in enumerate(numbers):
            if cancelled():
                raise Cancelled
            def stage(label):
                report(page=i+1, current=position, total=len(numbers),
                       stage=f"6/6 · {label}" if quality else label, translated=translated,
                       **({"phase":5,"phases":6} if quality else {}))
            stage("Відкриваю сторінку")
            page = doc[i]
            image = render(page, edge)
            cache = work / f"{i}.json"
            if cache.exists():
                size, regions = load_page(cache)
                if size != image.size:
                    raise ValueError("Розмір сторінки змінився.")
            elif review:
                raise ValueError("Немає даних для редагування сторінки.")
            else:
                stage("Розпізнаю текст")
                regions = detect(page, image, language, recognizer, cancelled)
                if cancelled():
                    raise Cancelled
                if regions:
                    originals = [r["source"] for r in regions]
                    if contextual:
                        try:
                            texts = contextual.translate(originals, language, i, stage)
                        except Stopped:
                            raise Cancelled from None
                    else:
                        stage("Перекладаю українською")
                        texts = translator.translate(originals, language, cancelled=cancelled)
                    if cancelled():
                        raise Cancelled
                    for index, (region, text) in enumerate(zip(regions, texts, strict=True)):
                        region["translation"] = text.strip() if text else ""
                        if mode in ADAPTIVE and index in contextual.flags.get(i, ()):
                            region["needs_review"] = True
                save_page(cache, image.size, regions)
            found += len(regions)
            active = [r for r in regions if r.get("enabled", True) and r["translation"].strip()
                      and r["translation"].strip() != r["source"].strip()]
            records[i] = [(r["source"], r["translation"]) for r in active]
            if active:
                stage("Вписую репліки")
                result = typeset(image, regions, font=font)
                overlay(page, image, result)
                translated += len(active)
            else:
                blank.append(i+1)
            if position % 10 == 9:
                pdf.TOOLS.store_shrink(70)
        if cancelled():
            raise Cancelled
        report(stage="Записую PDF", current=len(numbers), total=len(numbers),
               translated=translated)
        destination = Path(destination)
        destination.parent.mkdir(exist_ok=True, parents=True)
        path = publish(doc, destination, cancelled)
    stats = dict(output=str(path), found=found, translated=translated, blank=blank)
    if contextual:
        stats.update(fallback=contextual.fallback, unresolved=contextual.unresolved,
                     model_error=contextual.model_error)
        if mode in ADAPTIVE:
            stats.update(contextual.stats())
    if memory:
        try:
            memory.commit(digest, Path(source).name, records,
                          contextual.terms if contextual else {},
                          " ".join(contextual.summaries)[-900:] if contextual else "")
        except Exception as exc:
            stats["memory_error"] = str(exc)
    return stats
