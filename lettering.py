"""Reletter PDF page renders in pixel coordinates. No file or network output."""

from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re
import textwrap

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont
import inpainting


_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
# Regular, bold, italic, bold italic. Segoe Print has no italic cut.
_FACES = {
    "comic": ("comic", "comicbd", "comici", "comicz"),
    "print": ("segoepr", "segoeprb", "segoepr", "segoeprb"),
    "sans": ("arial", "arialbd", "ariali", "arialbi"),
    "serif": ("times", "timesbd", "timesi", "timesbi"),
    "georgia": ("georgia", "georgiab", "georgiai", "georgiaz"),
    "calibri": ("calibri", "calibrib", "calibrii", "calibriz"),
    "courier": ("cour", "courbd", "couri", "courbi"),
    "impact": ("impact",) * 4,
}


@lru_cache(maxsize=64)
def _supports_uk(path):
    try:
        font = ImageFont.truetype(path, 40)
        missing = bytes(font.getmask("\u0378"))
        return all(bytes(font.getmask(c)) != missing for c in "ҐґЄєІіЇїЮя")
    except (OSError, ValueError):
        return False


def _name(value):
    return re.sub(r"[\W_]", "", value.lower())


@lru_cache(maxsize=1)
def _installed():
    # Match PDF font names to trusted installed files, never to paths from a PDF.
    faces = {}
    for path in _FONTS.glob("*.ttf"):
        try:
            family, style = ImageFont.truetype(str(path), 20).getname()
        except (OSError, ValueError):
            continue
        faces[_name(family), _name(style)] = str(path)
    return faces


def _face(choice, region, heavy):
    family = (region.get("family") or "").lower().split("+")[-1]
    bold = region.get("bold", heavy) or re.search("bold|black|heavy", family)
    italic = region.get("italic") or re.search("italic|oblique", family)
    style = int(bool(bold)) + 2 * int(bool(italic))
    if choice == "auto":
        if family:
            name = re.sub(r"(ps|mt|regular|bold|italic|oblique)+$", "", _name(family))
            key = ("regular", "bold", "italic", "bolditalic")[style]
            path = _installed().get((name, key))
            if path and _supports_uk(path):
                return path
        choice = "comic"
        for key, pattern in (
            ("print", "print|hand|script"),
            ("comic", "comic|manga|anime|letter"),
            ("impact", "impact"),
            ("georgia", "georgia"),
            ("calibri", "calibri"),
            ("courier", "courier|mono"),
            ("sans", "sans|arial|helvetica|gothic|roboto|segoe"),
            ("serif", "times|serif|garamond|roman|mincho"),
        ):
            if re.search(pattern, family):
                choice = key
                break
    elif choice not in _FACES and Path(choice).is_file() and _supports_uk(choice):
        return choice
    for key in (choice, "comic", "sans", "serif"):
        if key in _FACES:
            path = str(_FONTS / (_FACES[key][style] + ".ttf"))
            if _supports_uk(path):
                return path
    raise OSError("Не знайдено шрифту з українськими літерами. Виберіть файл TTF.")


def _diff(pixels, color):
    return np.max(np.abs(pixels.astype(np.int16) - color), axis=2)


def _background(pixels):
    # Quantize first so JPEG noise and anti-aliasing do not dominate the mode.
    sample = pixels[:: max(1, pixels.shape[0] // 160), :: max(1, pixels.shape[1] // 160)]
    r, g, b = np.moveaxis(sample >> 4, 2, 0).astype(np.int32)
    bins = r * 256 + g * 16 + b
    mode = np.bincount(bins.ravel()).argmax()
    return np.median(sample[bins == mode], axis=0).astype(np.int16)


def _clean(page, box, raw_mask):
    """Keep connected outlines intact, even if the detector box grazes them."""
    x, y, x2, y2 = box
    w, h = x2 - x, y2 - y
    pad = max(4, min(32, round(min(w, h) * .17)))
    left, top = max(x - pad, 0), max(y - pad, 0)
    area = page[top:y2 + pad, left:x2 + pad]
    inner = np.s_[y - top:y2 - top, x - left:x2 - left]
    bg = _background(area)
    diff = _diff(area, bg)
    flat = np.mean(diff[inner] < 19) > .53 or np.mean(diff[inner] < 42) > .65
    edge = int(np.clip(np.percentile(diff[inner], 55) * 1.5 + 7, 30, 55)) if flat else 76
    ink = np.zeros(diff.shape, np.uint8)
    raw = None
    if raw_mask is not None:
        mask = np.asarray(raw_mask)
        if mask.ndim == 2 and mask.size:
            raw = cv2.resize(mask.astype(np.float32), (w, h), interpolation=cv2.INTER_LINEAR)
            if raw.max() > 1:
                raw /= 255
            ink[inner] = raw > .39
            if np.mean(ink[inner]) < .8:
                colored = inpainting.colour_paper(area, inner, raw)
                if colored is not None:
                    color, bold = colored
                    # A gradient has no single background colour. Measure its
                    # paper row by row when finding the inside of the bubble.
                    return None, color, False, bold, min(w,h)*.6

    # Component filtering can recover small punctuation and gaps in a text mask.
    # On a textured background prefer the detector instead of erasing artwork.
    if np.mean(ink[inner]) > .8:
        ink.fill(0)  # A solid detection rectangle is not a glyph mask.
    detected = np.any(ink)
    if flat or not detected:
        _, labels, stats, _ = cv2.connectedComponentsWithStats(
            (diff > edge).astype(np.uint8)
        )
        lx, ly, lw, lh, count = stats.T
        inside = np.bincount(labels[inner].ravel(), minlength=len(stats))
        keep = (inside > count * .55) & (lx > 0) & (ly > 0)
        keep &= (lx + lw < area.shape[1]) & (ly + lh < area.shape[0])
        keep &= ~((lw > .78 * w) & (lh > .78 * h) & (count < .16 * w * h))
        if detected:
            # A mask may deliberately omit art, e.g. a face next to a caption.
            cover = np.bincount(labels[ink > 0], minlength=len(stats))
            keep &= (cover > count * .04) | (count < .095 * w * h)
        keep[0] = False
        if any(keep):
            recovered = keep[labels]
            if detected:
                # Permit masked portions of a glyph touching a nearby outline.
                recovered |= (ink > 0) & (diff > edge * .75)
            ink = recovered.astype(np.uint8)

    # Sample the cores of the strokes rather than the lighter antialiased edges.
    contrast = diff[ink > 0]
    threshold = max(90, np.percentile(contrast, 71)) if contrast.size else 90
    values = area[(ink > 0) & (diff >= threshold)]
    fg = np.median(values, axis=0) if len(values) else bg
    if abs((fg - bg) @ [.299, .587, .114]) < 88:
        fg = [15] * 3 if bg.mean() > 127 else [250] * 3
    fg = tuple(map(int, fg))
    density = np.mean((diff[inner] > 92) & (ink[inner] > 0))
    _, _, stats, _ = cv2.connectedComponentsWithStats(ink)
    heights = stats[1:, cv2.CC_STAT_HEIGHT]
    heights = heights[heights >= max(3, min(w, h) * .08)]
    letter = np.percentile(heights, 72) if len(heights) else min(w, h) * .6
    radius = max(1, min(4, round(letter * .048)))
    erase = cv2.dilate(ink, np.ones((radius * 2 + 1,) * 2, np.uint8))
    if flat and np.any(erase):
        # A "white" bubble in a scan can have subtle colour gradients. Fill
        # holes from nearby paper, excluding other dark art from the average.
        paper = ((erase == 0) & (diff <= edge)).astype(np.float32)
        sigma = max(2, 2 * radius)
        weight = cv2.GaussianBlur(paper, (0, 0), sigma)
        samples = cv2.GaussianBlur(area * paper[:, :, None], (0, 0), sigma)
        fill = (samples + .01 * bg) / (weight[:, :, None] + .01)
        area[erase > 0] = np.rint(fill[erase > 0]).astype(np.uint8)
    elif np.any(erase):
        if detected and raw is not None and np.mean(raw > .39) > .055:
            # Expand through halos before inpainting. Reconstruct paper locally
            # on quiet backgrounds and use LaMa only when there is actual art.
            padding = max(2, min(10, round(min(.19*letter, .04*min(w,h)))))
            soft = np.zeros_like(ink, dtype=np.float32)
            soft[inner] = raw
            erase = inpainting.textured_mask(soft, padding)
            clear = area[inner][raw < .09]
            varied = len(clear) < 10 or np.max(np.std(clear, axis=0)) > 29
            if varied:
                inpainting.restore(page, left, top, erase)
                return bg, fg, flat, density > .275, letter
        area[:] = cv2.inpaint(area, erase, max(2, radius + 1), cv2.INPAINT_NS)
    return bg, fg, flat, density > .275, letter


def _free(box, occupied):
    """Reserve each drawn area for one translation only."""
    x, y, x2, y2 = box
    for a, b, c, d in occupied:
        if x < c and y < d and x2 > a and y2 > b:
            x, y, x2, y2 = max(
                ((x, y, a, y2), (c, y, x2, y2), (x, y, x2, b), (x, d, x2, y2)),
                key=lambda r: (r[2] - r[0]) * (r[3] - r[1]),
            )
    return x, y, x2, y2


def _spaces(page, box, bg, flat, occupied):
    """Find several rectangles inscribed in the bubble, from wide to tall."""
    x, y, x2, y2 = box
    w, h = x2 - x, y2 - y
    if flat or bg is None:
        cx, cy = x + w // 2, y + h // 2
        rx = min(cx, page.shape[1] - cx, max(w, h))
        ry = min(cy, page.shape[0] - cy, max(h, round(.7 * w)))
        if bg is None:
            # Only the detected area was checked for a continuous colour ramp.
            rx, ry = w // 2, h // 2
        crop = page[cy - ry:cy + ry, cx - rx:cx + rx]
        if bg is None:
            inset = rx // 2
            bg = np.median(crop[:, inset:2*rx-inset], axis=1, keepdims=True)
        blocked = _diff(crop, bg) > 61
        for a, b, c, d in occupied:
            if a < cx + rx and b < cy + ry and c > cx - rx and d > cy - ry:
                blocked[max(0, b - cy + ry):d - cy + ry, max(0, a - cx + rx):c - cx + rx] = True
        # Fold vertically. Measure both sides separately, as adjoining bubbles
        # often have a slanted divider cutting through the detector rectangle.
        def limits(rows):
            return np.minimum.accumulate(np.where(rows.any(axis=1), rows.argmax(axis=1), rx))

        shift = round(.62 * w)
        spaces = []
        delta = min(ry - 1, round(.15 * h))
        for offset in (0, -delta, delta):
            mid = ry + offset
            half = ry - abs(offset)
            folded = blocked[mid - half:mid][::-1] | blocked[mid:mid + half]
            left = limits(folded[:, :rx][:, ::-1])
            right = limits(folded[:, rx:])
            height = np.count_nonzero(np.maximum(left, right))
            if not height:
                continue
            pad = max(2, round(min(height, (left[0] + right[0]) / 2) * (.11 if flat else .075)))
            for i in np.unique(np.linspace(0, height - 1, 21, dtype=int)):
                a = cx - min(left[i], right[i] + shift) + pad
                b = cx + min(right[i], left[i] + shift) - pad
                rh = i + 1 - pad
                if b - a > 4 and rh > 2 and 2 * (b - a) * rh >= .24 * w * h:
                    spaces.append((a, cy + offset - rh, b, cy + offset + rh))
            if not offset and any((c-a) * (d-b) > .65 * w * h for a, b, c, d in spaces):
                break
        if spaces:
            return spaces
    margin = max(0, min(6, round(min(w,h)*.045))) if not flat else 0
    return [_free((x+margin, y+margin, x2-margin, y2-margin), occupied)]


def _hyphens(text):
    """Conservative Ukrainian syllable boundaries, expressed as text offsets."""
    for match in re.finditer(r"[а-яіїєґ](?:['’ʼ]?[а-яіїєґ]){5,}", text, re.IGNORECASE):
        word = match.group().lower()
        vowels = [i for i, c in enumerate(word) if c in "аеєиіїоуюя"]
        previous = 0
        for left, right in zip(vowels, vowels[1:]):
            cut = right
            # Keep ь, й and the apostrophe with the preceding letter, but
            # never separate йо or split a дж / дз digraph.
            if right > left + 1 and (word[right-1] not in "ьй'’ʼ" or word[right-1:right+1] == "йо"):
                cut -= 1
                if word[cut-1:cut+1] in ("дж", "дз", "ст", "ск", "сп", "шк") or (
                        word[cut] in "рл" and word[cut-1] in "бвгґдкптфх"):
                    cut -= 1
            if cut - previous >= 2 and len(word) - cut >= 2:
                yield match.start() + cut
                previous = cut


def _breaks(text, font, hyphenate=False):
    """Balance lines by measured width and keep prepositions beside their noun."""
    text = re.sub(r"(?<!\S)([аівзйуо—]) ", r"\1" + "\u00a0", text, flags=re.IGNORECASE)
    if text.count(" ") >= 75:
        # Bound work for long pasted paragraphs.
        if not hyphenate:
            for width in np.geomspace(8, len(text), 18):
                yield textwrap.wrap(text, int(width), break_long_words=False)
        return
    stops = [0] + [i + 1 for i, c in enumerate(text) if c == " "] + [len(text)]
    optional = set()
    if hyphenate:
        optional = set(_hyphens(text))
        compounds = [m.end() for m in re.finditer(r"(?<=[а-яіїєґ])-(?=[а-яіїєґ])", text, re.I)]
        if not (optional or compounds) or len(stops) + len(optional) + len(compounds) > 100:
            return
        stops = sorted(stops + list(optional) + compounds)
    space, dash = font.getlength(" "), font.getlength("-")
    widths = [0.]
    for a, b in zip(stops, stops[1:]):
        widths.append(widths[-1] + font.getlength(text[a:b]))
    # For each line count keep the best partition of every prefix. Minimizing
    # the sum of squared lengths minimizes line-width variance for that count.
    n = len(stops) - 1
    best = [0.] + [float("inf")] * n
    breaks = [[] for _ in best]
    for count in range(1, min(n, 30) + 1):
        for j in range(n, count - 1, -1):
            end = stops[j]
            last = widths[j] + (dash if end in optional else 0)
            if text[end - 1] == " ":
                last -= space
            best[j], start = min(
                (best[i] + (last - widths[i]) ** 2, i)
                for i in range(count - 1, j)
            )
            line = text[stops[start]:end].rstrip() + ("-" if end in optional else "")
            breaks[j] = breaks[start] + [line]
        yield breaks[n]


def _fit(text, face, spaces, cap, outlined=False, readable=28.):
    sample = ImageFont.truetype(face, 64)
    stroke = round(.06 * sample.size) if outlined else 0
    best = None
    metrics = {}
    tallest = max(d - b for _, b, _, d in spaces)
    for hyphenate in (False, True):
        # Whole words come first. Try splitting only if it can make a
        # meaningful improvement over the best whole-word layout.
        if best and (best[0] * 1.14 >= cap or best[1] >= readable):
            break
        for lines in _breaks(text, sample, hyphenate):
            for line in lines:
                if line not in metrics:
                    metrics[line] = sample.getbbox(line, stroke_width=stroke)
            boxes = [metrics[line] for line in lines]
            step = max(1.13 * sample.size, max(d - b for _, b, _, d in boxes) + 1)
            width = max(1, max(c - a for a, _, c, _ in boxes)) / sample.size
            height = max(1, boxes[-1][3] - boxes[0][1] + step * (len(lines) - 1)) / sample.size
            splits = sum(line.endswith("-") for line in lines)
            # Avoid spelling a word syllable by syllable down a tall balloon.
            repeated = sum(a.endswith("-") and b.endswith("-") and " " not in b
                           for a, b in zip(lines, lines[1:]))
            cost = 1 + .024 * len(lines) + .14 * (splits + repeated)
            for rect in spaces:
                x, y, x2, y2 = rect
                size = min((x2 - x) / width, (y2 - y) / height, cap)
                score = size / cost
                if best is None or score > best[0]:
                    best = (score, size, lines, rect)
            if len(lines) * 1.1 * best[0] > tallest:
                break
    return best[1:]


def _draw(result, text, face, spaces, cap, fg, flat):
    size, lines, rect = _fit(text, face, spaces, cap, outlined=not flat,
                             readable=max(18., max(result.size) * .014))
    x, y, x2, y2 = map(int, rect)
    # Supersampling makes small letters legible without trusting font metrics
    # for the final fit. Include accent marks, italic overhangs and descenders.
    font = ImageFont.truetype(face, max(8, min(512, round(2 * size))))
    stroke = 0 if flat else max(1, round(.06 * font.size))
    boxes = [font.getbbox(line, stroke_width=stroke) for line in lines]
    step = max(round(font.size * 1.13), max(d - b for _, b, _, d in boxes) + 1)
    top = min(b + i * step for i, (_, b, _, _) in enumerate(boxes))
    bottom = max(d + i * step for i, (_, _, _, d) in enumerate(boxes))
    width = max(c - a for a, _, c, _ in boxes)
    if width <= 0 or bottom <= top:
        return rect
    patch = Image.new("RGBA", (width, bottom - top))
    draw = ImageDraw.Draw(patch)
    outline = "white" if sum(fg) < 384 else "black"
    for i, (line, (a, _, c, _)) in enumerate(zip(lines, boxes)):
        draw.text(((width - a - c) // 2, i * step - top), line, font=font, fill=fg,
                  stroke_width=stroke, stroke_fill=outline)
    scale = min((x2 - x) / patch.width, (y2 - y) / patch.height, size / font.size)
    w, h = max(1, round(patch.width * scale)), max(1, round(patch.height * scale))
    pos = ((x + x2 - w) // 2, (y + y2 - h) // 2)
    patch = patch.resize((w, h), Image.Resampling.LANCZOS)
    result.paste(patch, pos, patch)
    return pos[0], pos[1], pos[0] + w, pos[1] + h


def _pad_line(page, region, box, occupied):
    """Line-only OCR may enclose just the middle of short, bold capitals."""
    mask = region.get("mask")
    x, y, r, d = box
    h, w = d-y, r-x
    if (mask is None or region.get("confidence") != .60 or not 2.5*h <= w <= 12*h
            or h < 8 or np.shape(mask) != (h,w) or np.mean(mask > 96) < .44):
        return box, mask
    margin = round(.55*h)
    larger = (x-margin, y-margin, r+margin, d+margin)
    if (x < margin or y < margin or r+margin > page.shape[1] or d+margin > page.shape[0]
            or _free(larger,occupied) != larger):
        return box, mask
    # Require white paper on both sides of the glyphs. Do not extend
    # the detector mask onto nearby artwork or the balloon outline.
    for band in (page[y-margin:y, x:r], page[d:d+margin, x:r][::-1]):
        white = np.min(band,axis=2) > 215
        if np.mean(white[:3]) < .91 or np.mean(white) < .55:
            return box, mask
    return larger, np.pad(mask,margin)


def typeset(image: Image.Image, regions: list[dict], font: str = "auto") -> Image.Image:
    """Render enabled translations on a new RGB page, leaving the source intact.

    Boxes use (left, top, right, bottom) with exclusive bottom/right coordinates.
    Optional masks are local to the box, with high values marking original ink.
    """
    page = np.array(image.convert("RGB"), copy=True)
    boxes = {}
    jobs = {}
    for i, region in enumerate(regions):
        x, y, x2, y2 = map(round, region["box"])
        box = max(x, 0), max(y, 0), min(x2, image.width), min(y2, image.height)
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            continue
        boxes[i] = box
        text = " ".join((region.get("translation") or "").split())
        if region.get("enabled", True) and text and text != " ".join((region.get("source") or "").split()):
            jobs[i] = text

    # Complete cleanup before writing, so inpainting never samples new ink.
    styles = {}
    for i in jobs:
        occupied = [b for j,b in boxes.items() if i != j]
        boxes[i], mask = _pad_line(page, regions[i], boxes[i], occupied)
        styles[i] = _clean(page, boxes[i], mask)
    result = Image.fromarray(page)
    for i, text in jobs.items():
        bg, fg, flat, heavy, letter = styles[i]
        occupied = [b for j, b in boxes.items() if i != j]
        spaces = _spaces(page, boxes[i], bg, flat, occupied)
        if not any(c > a and d > b for a, b, c, d in spaces):
            continue
        face = _face(str(font), regions[i], heavy)
        # Broken OCR strokes can make a full-size letter look like a tiny
        # speck. Also derive a readable target from the usable bubble area.
        area = max((c - a) * (d - b) for a, b, c, d in spaces)
        target = min(.5 * area ** .5, max(32., max(image.size) * .021))
        cap = max(13., letter * 1.65, target)
        boxes[i] = _draw(result, text, face, spaces, cap, fg, flat)
    return result
