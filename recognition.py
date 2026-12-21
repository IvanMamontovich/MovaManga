"""Local comic OCR. No network access or file writes during recognition."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from functools import lru_cache

import cv2
import numpy as np
import onnxruntime as ort
from PIL import Image

from get_ocr import FILES, MODEL_DIR

_DETECTOR = "comic-text-detector.onnx"
_REQUIRED = {
    "en": (_DETECTOR, "en_ppocr.onnx", "en_dict.txt"),
    "ru": (_DETECTOR, "ru_ppocr.onnx", "ru_dict.txt"),
    "ja": (_DETECTOR, "encoder_int8.onnx", "decoder_int8.onnx", "vocab.txt"),
}
_SIZE = 1024
_RU_LETTER = re.compile("[А-Яа-яЁё]")
_HOMOGLYPHS = str.maketrans("ABCEHKMOPTXacekmoptxy", "АВСЕНКМОРТХасекмортху")


def missing_models(language: str) -> list[str]:
    if language not in _REQUIRED:
        raise ValueError(f"Непідтримувана мова OCR: {language}")
    return [
        name for name in _REQUIRED[language]
        if not (MODEL_DIR / name).is_file()
        or (MODEL_DIR / name).stat().st_size != FILES[name][1]
    ]


def _session(name):
    ort.disable_telemetry_events()
    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 1)
    options.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(str(MODEL_DIR / name), options, providers=["CPUExecutionProvider"])


def _boxes(pred, scale_x, scale_y):
    """Decode CTD's center-based YOLO output. Both language classes can overlap."""
    scores = pred[:, 4] * pred[:, 5:].max(axis=1)
    selected = scores > .38
    scores, boxes = scores[selected], pred[selected, :4].copy()
    boxes[:, :2] -= boxes[:, 2:] / 2
    keep = cv2.dnn.NMSBoxes(boxes.tolist(), scores.tolist(), .38, .35)
    for i in keep:
        x, y, w, h = boxes[i].tolist()
        pad = max(1.5, min(5, min(w, h) * .06))
        yield (
            round((x - pad) * scale_x), round((y - pad) * scale_y),
            round((x + w + pad) * scale_x), round((y + h + pad) * scale_y),
        ), float(scores[i])


def _unboxed_lines(ink, lines, regions):
    """Recover horizontal dialogue missed by CTD's block head from its other two maps."""
    height, width = lines.shape
    available = (lines > 145).astype(np.uint8)
    for (x, y, a, b), *_ in regions:
        available[y:b, x:a] = 0
    contours, _ = cv2.findContours(available, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    groups = []
    for x, y, w, h in sorted(map(cv2.boundingRect, contours), key=lambda r: r[1]):
        if h < 4 or w < 1.5 * h or h > height * .06 or w > width * .4:
            continue
        # A mask-only blob is often a drawing. A line-only blob is often a rule.
        if (lines[y:y+h, x:x+w].max() < 215 or
                np.mean(ink[y:y+h, x:x+w] > 115) < .45):
            continue
        for g in reversed(groups):
            left, top, right, bottom, size = g
            overlap = min(x+w, right) - max(x, left)
            if (0 <= y-bottom <= 2 * h and .5 * size <= h <= 2 * size and
                    overlap > .55 * min(w, right-left)):
                g[:] = [min(x, left), top, max(x+w, right), y+h, max(size, h)]
                break
        else:
            groups.append([x, y, x+w, y+h, h])
    for x, y, a, b, h in groups:
        x, y = max(0, x-h), max(0, y-round(.7*h))
        a, b = min(width, a+h), min(height, b+round(.7*h))
        if any(x < s and y < t and a > l and b > u for (l, u, s, t), *_ in regions):
            continue
        yield ([x, y, a, b], None, ink[y:b, x:a].copy(), lines[y:b, x:a].copy())


def _detect(model, image, recover=False):
    """Run one pass for a page or a full spread. Keep masks in page coordinates."""
    width, height = image.size
    scale = _SIZE / max(width, height)
    w, h = max(1, round(width * scale)), max(1, round(height * scale))
    canvas = np.full((_SIZE, _SIZE, 3), 114, dtype=np.uint8)
    canvas[:h, :w] = image.resize((w, h), Image.Resampling.BILINEAR)
    pixels = canvas.transpose(2, 0, 1)[None].astype(np.float32) / 255
    pred, ink_map, line_map = model.run(["blk", "seg", "det"], {"images": pixels})
    ink, lines = (
        cv2.resize((m[0, 0, :h, :w] * 255).astype(np.uint8), image.size)
        for m in (ink_map, line_map)
    )
    regions = []
    for (x1, y1, x2, y2), score in _boxes(pred[0], width / w, height / h):
        x1, y1, x2, y2 = max(x1, 0), max(y1, 0), min(x2, width), min(y2, height)
        if x2 - x1 < 6 or y2 - y1 < 6:
            continue
        mask = ink[y1:y2, x1:x2]
        rows = lines[y1:y2, x1:x2]
        # A label without any matching ink may be part of the drawing. Blank
        # crops can make Manga OCR invent plausible-looking Japanese phrases.
        if np.mean(mask > 96) < .018 or rows.max() < 90:
            continue
        regions.append(([x1, y1, x2, y2], score, mask.copy(), rows.copy()))
    if recover:
        regions.extend(_unboxed_lines(ink, lines, regions))
    return regions


def _spans(on):
    edges = np.diff(on.astype(np.int8), prepend=0, append=0)
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))


def _separate_columns(region):
    """Split adjacent, staggered balloons when a detector returns one wide block."""
    box, score, mask, rows = region
    h, w = mask.shape
    if min(h, w) >= 55:
        ink = mask > 110
        gaps = _spans(ink.sum(axis=0) < 2)
        for start, end in sorted(gaps, key=lambda gap: gap[0] - gap[1]):
            if min(start, w-end) < w*.26 or end-start < max(7, w*.04):
                continue
            left, right = np.split(ink, [(start+end)//2], axis=1)
            lines = [np.where(side.sum(axis=1) > 2)[0] for side in (left, right)]
            if min(map(len, lines)) < 10:
                continue
            (a, b), (c, d) = [(int(v[0]), int(v[-1])) for v in lines]
            if abs((a+b)-(c+d)) < .55*h or min(b-a, d-c) < .20*h:
                continue
            pieces = []
            mid = int((start+end)//2)
            for x1, x2, y1, y2 in [(0, mid, a, b), (mid, w, c, d)]:
                col = np.where(ink[:,x1:x2].sum(axis=0)>1)[0]
                if not col.size:
                    break
                l = max(x1, x1+int(col[0])-6)
                r = min(x2, x1+int(col[-1])+7)
                t, bottom = max(0, y1-6), min(h, y2+7)
                bounds = [box[0]+l, box[1]+t, box[0]+r, box[1]+bottom]
                pieces.append((bounds, score, mask[t:bottom,l:r], rows[t:bottom,l:r]))
            if len(pieces) == 2:
                return pieces
    return [region]


def _row_centers(mask, rows):
    """Keep faint rows when line and ink predictions agree on a separate band."""
    width = rows.shape[1]
    for level in (202, 92):
        strong = (rows > level).sum(axis=1) >= max(2, .035 * width)
        centers = [(a + b) // 2 for a, b in _spans(strong) if b - a >= 2]
        if centers:
            break
    # A single confident row should not swallow an adjacent low-contrast line.
    # Don't split a detached accent, exclamation mark or line of dots.
    ink = (mask > 125).sum(axis=1) >= max(2, .05 * width)
    separation = max(6, np.median(np.diff(centers)) * .6) if len(centers) >= 3 else 6
    for a, b in _spans(ink):
        middle = (a + b) // 2
        if b - a < 5 or any(a <= c < b or abs(c-middle) < separation for c in centers):
            continue
        supported = (rows[a:b] > 65).sum(axis=1) >= max(2, .035 * width)
        if supported.sum() >= 2:
            centers.append(middle)
    return sorted(centers)


def _colour_bounds(strip, mask, left, right):
    """Recover clipped letters and dashes in brightly coloured lettering."""
    inside, outside = mask > 160, mask < 70
    if inside.sum() < 12 or outside.sum() < 12:
        return left, right
    fg = np.median(strip[inside], axis=0)
    if np.ptp(fg) < 70:
        return left, right
    contrast = np.linalg.norm(np.median(strip[outside], axis=0) - fg)
    if contrast < 120:
        return left, right
    match = np.linalg.norm(strip - fg, axis=2) < min(110, .46 * contrast)
    x, _, w, _ = cv2.boundingRect(match.astype(np.uint8))
    if not w:
        return left, right
    # Only adjust the crop used for reading. Never enlarge the cleanup mask.
    h = strip.shape[0]
    pad = max(2, round(.10 * h))
    return (min(left, max(0, left - h, x - pad)),
            max(right, min(right + h, x + w + pad)))


def _horizontal_lines(crop, mask, rows):
    """Find boundaries between CTD line centers where the fewest letters touch."""
    centers = _row_centers(mask, rows)
    density = np.sum(mask.astype(np.float32) / 255, axis=1)
    cuts = [0]
    for first, last in zip(centers, centers[1:]):
        half = (last - first) / 2
        offset = np.arange(-int(.45 * half), int(.45 * half) + 1)
        band = (last + first) // 2 + offset
        costs = density[band] + np.abs(offset) / half * density.max() * .28
        cuts.append(int(band[costs.argmin()]))
    cuts.append(mask.shape[0])
    for start, end in zip(cuts, cuts[1:]):
        inner = mask[start:end]
        x, y, w, h = cv2.boundingRect((inner > 95).astype(np.uint8))
        if min(w, h) < 3:
            continue
        pad = max(2, round(.12 * h))
        band = slice(start + max(0, y - pad), min(end, start + y + h + pad))
        left, right = _colour_bounds(crop[band], mask[band], max(0, x - pad), x + w + pad)
        yield crop[band, left:right]


def _read_line(model, dictionary, crop, stretch=1):
    # PP-OCRv5 expects normalized RGB in a 48px strip, with zero padding.
    h, w = crop.shape[:2]
    width = max(8, min(1920, round(48 * stretch * w / h)))
    pixels = cv2.resize(crop, (width, 48)).astype(np.float32) / 127.5 - 1
    inputs = np.zeros((1, 3, 48, max(320, width)), dtype=np.float32)
    inputs[0, :, :, :width] = pixels.transpose(2, 0, 1)
    probs = model.run(None, {"x": inputs})[0][0]
    symbols = probs.argmax(axis=1)
    # CTC removes consecutive repeats before stripping the blank symbol.
    keep = (symbols != 0) & (np.diff(symbols, prepend=-1) != 0)
    text = "".join(dictionary[i] for i in symbols[keep]).strip()
    confidence = float(probs.max(axis=1)[keep].mean()) if text else 0
    return text, confidence


def _russian_words(text):
    """Fix look-alikes inside Cyrillic words without transliterating names."""
    def fix(match):
        word = match.group()
        if _RU_LETTER.search(word):
            candidate = word.translate(_HOMOGLYPHS)
            if not re.search("[A-Za-z]", candidate):
                return candidate
        return word
    return re.sub("[A-Za-zА-Яа-яЁё]+", fix, text)


def _stacked(region):
    """Split two stacked speech balloons joined by a single detector box."""
    box, score, mask, rows = region
    centers = _row_centers(mask, rows)
    if len(centers) < 5:
        return [region]
    gap = np.diff(centers)
    step = np.median(gap)
    split = int(gap.argmax())
    if gap[split] < 2.3 * step or split < 1 or split >= len(centers) - 2:
        return [region]
    mid = int((centers[split] + centers[split + 1]) // 2)
    pad = max(2, round(step * .3))
    if np.mean(mask[mid-pad:mid+pad] > 100) > .03:
        return [region]
    parts = []
    for a, b in ((0, mid), (mid, len(mask))):
        x, y, w, h = cv2.boundingRect((mask[a:b] > 100).astype(np.uint8))
        if min(w, h) < 6:
            return [region]
        l, r = max(0, x-pad), min(mask.shape[1], x+w+pad)
        t, d = max(a, a+y-pad), min(b, a+y+h+pad)
        bounds = [box[0]+l, box[1]+t, box[0]+r, box[1]+d]
        parts.append((bounds, score, mask[t:d,l:r].copy(), rows[t:d,l:r].copy()))
    return parts


def _tiles(width, height):
    """Overlapping crops. Let each detector see past the central seam."""
    xs = [(0, width)]
    ys = [(0, height)]
    if width >= .88 * height:
        xs = [(0, width*56//100), (width*44//100, width)]
    if height >= .88 * width:
        ys = [(0, height*56//100), (height*44//100, height)]
    return [(x,y,r,d) for x,r in xs for y,d in ys]


def _overlap(first, second):
    x, y, a, b = first["box"]
    l, t, r, d = second["box"]
    common = max(0, min(a,r)-max(x,l)) * max(0, min(b,d)-max(y,t))
    return common / min((a-x)*(b-y), (r-l)*(d-t))


@lru_cache(maxsize=1)
def _vocabulary():
    # Optional tie-breaker for readings with very similar OCR confidence.
    # Use the local tokenizer only; no neural translation is run here.
    try:
        import sentencepiece
        from get_translation import DIRECTORY
        return sentencepiece.SentencePieceProcessor(
            model_proto=(DIRECTORY / "sentencepiece.bpe.model").read_bytes())
    except (ImportError, OSError, RuntimeError):
        return None


def _readability(text):
    tokens = _vocabulary()
    if tokens is None:
        return 0
    words = re.findall(r"[^\W\d_]{4,}", text.casefold())
    return sum(len(tokens.encode(w)) - 1 for w in words)


def _digits(text, alternate=""):
    # Limit O/0 recovery to numerical contexts, not product IDs or names.
    def fix(m):
        value = m[0]
        return value.replace("O", "0") if re.search("[1-9]", value) else value
    if alternate:
        # A stylised digit can look like a letter in one of two readings.
        # Require the second view to confirm the same ordinal suffix.
        words, other = text.split(), alternate.split()
        if len(words) == len(other):
            for i, token in enumerate(other):
                glyphs = {"1":"IL", "2":"Z", "3":"B", "5":"S", "6":"G", "8":"B", "9":"Q"}
                if (re.fullmatch(r"\d(?:ST|ND|RD|TH)", token) and words[i][1:] == token[1:]
                        and words[i][0] in glyphs.get(token[0], "")):
                    words[i] = token
            text = " ".join(words)
    return re.sub(r"(?<!\w)\d[\dO]*(?:[.,][\dO]+)*(?=(?:KM|TH|ST|ND|RD)?\b)", fix, text)


def _reread(first, other, language):
    """Choose one reading of a block; retain the alternate for visual review."""
    a, b = first["source"], other["source"]
    if a.casefold() == b.casefold():
        return
    delta = other["confidence"] - first["confidence"]
    # A full-page line-only detection can cover just the last row of a
    # balloon. A matching larger crop must also replace its cleanup mask.
    if (language != "ja" and first["confidence"] <= .65 and delta >= -.025
            and _overlap(first, other) >= .9 and other.get("mask") is not None):
        x,y,r,d = first["box"]
        l,t,u,v = other["box"]
        area_ratio = (u-l)*(v-t) / ((r-x)*(d-y))
        short = re.sub(r"\W+", " ", a.casefold()).strip()
        long = re.sub(r"\W+", " ", b.casefold()).strip()
        if (1.3 <= area_ratio <= 6 and len(short) >= 3 and len(long) > len(short)
                and f" {short} " in f" {long} " and other["mask"].shape == (v-t,u-l)):
            first.update(other, ocr_alternative=a, recovered=True)
            return
    use_other = False
    if re.sub(r"\W", "", a.casefold()) == re.sub(r"\W", "", b.casefold()):
        # A crop may lose dots, hyphens or spaces in coloured text.
        use_other = "'" in b and "'" not in a and delta >= -.04
    elif language == "ja":
        use_other = delta >= .06
    elif delta >= -.025:
        # Don't replace a full sentence by text clipped at a panel boundary.
        penalty = _readability(b) - _readability(a)
        use_other = len(b) >= .9 * len(a) and (penalty < 0 or penalty == 0 and delta >= .04)
    if use_other:
        first["source"] = b
        first["confidence"] = other["confidence"]
    first["ocr_alternative"] = a if use_other else b


def _combine(full, tiles, language):
    """Preserve page geometry on matches; accept new isolated detections only."""
    chosen = []
    for item in sorted(full, key=lambda x: -x["confidence"]):
        if not any(_overlap(item, prev) >= .75 for prev in chosen):
            chosen.append(item)
    for extra in sorted(tiles, key=lambda x: -x["confidence"]):
        matches = [r for r in chosen if _overlap(r, extra) > .25]
        if not matches:
            if extra["confidence"] >= .72:
                extra["recovered"] = True
                chosen.append(extra)
        elif len(matches) == 1 and _overlap(matches[0], extra) > .70:
            # A tile can merge multiple balloons; in that case never replace
            # their separate text or their masks with a combined reading.
            _reread(matches[0], extra, language)
    if language == "en":
        for item in chosen:
            item["source"] = _digits(item["source"], item.get("ocr_alternative", ""))
    return chosen


class Recognizer:
    """One instance per worker. Models stay in memory across pages."""

    def __init__(self, multipass=False):
        self.multipass = multipass
        self._detector = self._encoder = self._decoder = None
        self._readers = {}

    def _read_horizontal(self, crop, mask, rows, language, cancelled):
        if language not in self._readers:
            _, weights, dictionary = _REQUIRED[language]
            letters = (MODEL_DIR / dictionary).read_text(encoding="utf-8").splitlines()
            self._readers[language] = _session(weights), ["", *letters, " "]
        model, letters = self._readers[language]
        parts, scores = [], []
        for strip in _horizontal_lines(np.asarray(crop), mask, rows):
            if cancelled():
                return "", 0
            # Narrow type in long captions otherwise runs out of CTC positions.
            dense = strip.shape[1] > 8 * strip.shape[0]
            text, score = _read_line(model, letters, strip, 1.4 if dense else 1)
            if score < .93:
                gray = cv2.cvtColor(strip, cv2.COLOR_RGB2GRAY)
                gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
                sharp = cv2.addWeighted(gray, 1.8, cv2.GaussianBlur(gray, (0, 0), 1), -.8, 0)
                retry = _read_line(model, letters, cv2.cvtColor(sharp, cv2.COLOR_GRAY2RGB))
                if retry[1] > score:
                    text, score = retry
            # A wider line can collapse all word spaces while the individual
            # letters still score highly. Ask again at a different aspect ratio
            # and accept extra spaces only if the underlying spelling agrees.
            if (not dense and " " not in text and len(text) >= 7 and
                    strip.shape[1] > 4 * strip.shape[0]):
                spaced, quality = _read_line(model, letters, strip, .75)
                if quality >= .9 and " " in spaced and spaced.replace(" ", "") == text:
                    text = spaced
            if language == "ru":
                # Short all-Latin readings can be misclassified handwritten
                # Cyrillic. Accept an alternate crop only when the glyphs agree.
                if score < .93 and text.islower() and not _RU_LETTER.search(text):
                    alt, _ = _read_line(model, letters, strip, .8)
                    if _RU_LETTER.search(alt) and alt.translate(_HOMOGLYPHS) == text.translate(_HOMOGLYPHS):
                        text = alt
                text = _russian_words(text)
            if text:
                parts.append(text)
            scores.append(score)
        text = " ".join(parts)
        if language == "en":
            text = re.sub(r"(?<=[a-zA-Z])[-‐] (?=[a-zA-Z])", "", text)
        text = re.sub(r"\s+([,.!?])", r"\1", text)
        if not (_RU_LETTER.search(text) if language == "ru" else re.search("[a-zA-Z]", text)):
            return "", 0
        return text, float(np.mean(scores)) if scores else 0

    def _read_japanese(self, crop, cancelled):
        if self._encoder is None:
            self._decoder = _session("decoder_int8.onnx")
            self._tokens = (MODEL_DIR / "vocab.txt").read_text(encoding="utf-8").splitlines()
            self._encoder = _session("encoder_int8.onnx")
        # Manga OCR reads a whole dialogue block, including right-to-left columns.
        gray = crop.convert("L").resize((224, 224), Image.Resampling.BILINEAR)
        pixels = np.asarray(gray.convert("RGB"), np.float32) / 127.5 - 1
        hidden = self._encoder.run(None, {"pixel_values": pixels.transpose(2, 0, 1)[None]})[0]
        ids, scores = [2], []
        for _ in range(128):
            if cancelled():
                return "", 0
            logits = self._decoder.run(None, {
                "input_ids": np.asarray([ids], np.int64),
                "encoder_hidden_states": hidden,
            })[0][0, -1]
            symbol = int(logits.argmax())
            if symbol == 3:
                break
            ids.append(symbol)
            if symbol >= 15:
                scores.append(1.0 / float(np.exp(logits - logits[symbol]).sum()))
        else:
            return "", 0  # Repetitive/noisy decode. Leave the source untouched.
        text = "".join(self._tokens[i] for i in ids if i >= 15)
        if not re.search(r"[ぁ-ヿ一-鿿々]", text):
            return "", 0
        return text, float(np.mean(scores))

    def recognize(self, image: Image.Image, language: str,
                  cancelled: Callable[[], bool] = lambda: False) -> list[dict]:
        if cancelled():
            return []
        missing = missing_models(language)
        if missing:
            raise FileNotFoundError("Бракує файлів OCR: " + ", ".join(missing))
        if self._detector is None:
            self._detector = _session(_DETECTOR)
        if image.mode != "RGB":
            image = image.convert("RGB")
        regions = self._scan(image, language, cancelled)
        if self.multipass and max(image.size) >= _SIZE:
            tiled = []
            for x, y, r, d in _tiles(*image.size):
                if cancelled():
                    return []
                for item in self._scan(image.crop((x,y,r,d)), language, cancelled):
                    l, t, a, b = item["box"]
                    if ((x and l <= 4) or (y and t <= 4) or
                            (r < image.width and x+a >= r-4) or (d < image.height and y+b >= d-4)):
                        continue
                    item["box"] = [x+l, y+t, x+a, y+b]
                    tiled.append(item)
            regions = _combine(regions, tiled, language)
        regions.sort(key=lambda r: (r["box"][1], -r["box"][2] if language == "ja" else r["box"][0]))
        return regions if not cancelled() else []

    def _scan(self, image, language, cancelled):
        regions = []
        boxes = _detect(self._detector, image, recover=language != "ja")
        if language != "ja":
            boxes = [part for item in boxes for part in _separate_columns(item)]
            if self.multipass:
                boxes = [part for item in boxes for part in _stacked(item)]
        for box, detection, mask, rows in boxes:
            if cancelled():
                return []
            crop = image.crop(box)
            if language == "ja":
                text, confidence = self._read_japanese(crop, cancelled)
            else:
                text, confidence = self._read_horizontal(crop, mask, rows, language, cancelled)
            if detection is None:
                # Extra candidates lack a confirmed block. Only keep convincing
                # readings in the requested script, never isolated art symbols.
                script = _RU_LETTER if language == "ru" else re.compile("[a-zA-Z]")
                if confidence < .88 or len(script.findall(text)) < 3:
                    continue
                detection = .60
            if text and confidence >= .60:
                regions.append({
                    "box": box, "source": text, "mask": mask,
                    "confidence": round(min(detection, confidence), 3),
                })
        return regions if not cancelled() else []
