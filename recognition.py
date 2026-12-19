"""Local comic OCR. No network access or file writes during recognition."""

from __future__ import annotations

import os
import re
from collections.abc import Callable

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


def _detect(model, image):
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


def _horizontal_lines(crop, mask, rows):
    """Find boundaries between CTD line centers where the fewest letters touch."""
    # Dense lettering can have overlapping low-probability line margins.
    # Look for the inner stripe first and fall back for low-contrast scans.
    for level in (202, 92):
        row_strength = (rows > level).sum(axis=1)
        centers = [(a + b) // 2 for a, b in _spans(row_strength >= max(2, .035 * rows.shape[1]))
                   if b - a >= 2]
        if centers:
            break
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
        yield crop[start + max(0, y - pad):min(end, start + y + h + pad),
                   max(0, x - pad):x + w + pad]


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


class Recognizer:
    """One instance per worker. Models stay in memory across pages."""

    def __init__(self):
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
            dense = strip.shape[1] > 7 * strip.shape[0]
            text, score = _read_line(model, letters, strip, 1.4 if dense else 1)
            if score < .93:
                gray = cv2.cvtColor(strip, cv2.COLOR_RGB2GRAY)
                gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
                sharp = cv2.addWeighted(gray, 1.8, cv2.GaussianBlur(gray, (0, 0), 1), -.8, 0)
                retry = _read_line(model, letters, cv2.cvtColor(sharp, cv2.COLOR_GRAY2RGB))
                if retry[1] > score:
                    text, score = retry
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
        regions = []
        boxes = _detect(self._detector, image)
        if language != "ja":
            boxes = [part for item in boxes for part in _separate_columns(item)]
        for box, detection, mask, rows in boxes:
            if cancelled():
                return []
            crop = image.crop(box)
            if language == "ja":
                text, confidence = self._read_japanese(crop, cancelled)
            else:
                text, confidence = self._read_horizontal(crop, mask, rows, language, cancelled)
            if text and confidence >= .60:
                regions.append({
                    "box": box, "source": text, "mask": mask,
                    "confidence": round(min(detection, confidence), 3),
                })
        regions.sort(key=lambda r: (r["box"][1], -r["box"][2] if language == "ja" else r["box"][0]))
        return regions if not cancelled() else []
