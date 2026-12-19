"""Restore colour ramps and textured art behind dialogue with local models only."""
from functools import lru_cache
import os
from pathlib import Path

import cv2
import numpy as np


MODEL = Path(__file__).resolve().parent / "models" / "cleanup" / "lama_fp32.onnx"


def colour_paper(area, inner, raw):
    """Estimate a smooth paper colour by row, even across a yellow/white fade.

    A detector trained on black lettering misses parts of saturated glyphs.
    Use its strongest strokes to find the ink colour, then include all mixtures
    of that ink and the estimated paper, including antialiasing and JPEG halos.
    """
    patch = area[inner]
    peaks = patch[raw > .55]
    if len(peaks) < 10:
        return None
    chroma = np.ptp(peaks, axis=1)
    if np.mean(chroma > 70) < .24:
        return None
    ink = np.median(peaks[chroma >= max(70, np.percentile(chroma, 60))], axis=0)
    h, w = patch.shape[:2]
    rgb = patch.astype(np.float32)
    # Discard both the saturated ink and dark boundary strokes when sampling.
    paper = ((np.max(abs(rgb-ink), axis=2) > 102) & (raw < .28) &
             (np.sum(rgb, axis=2) > 440) & (np.max(rgb, axis=2) > 204))
    if paper.mean() < .13:
        return None
    rows = np.flatnonzero(paper.sum(axis=1) >= max(3, .075*w))
    if len(rows) < .36*h:
        return None
    # Antialiased ink darkens partially covered rows. Prefer the lighter
    # samples and smooth out isolated discoloured rows from the scan.
    colors = np.array([np.percentile(rgb[y, paper[y]], 80, axis=0) for y in rows])
    ramp = np.stack([np.interp(np.arange(h), rows, col) for col in colors.T], axis=1)
    ramp = cv2.GaussianBlur(ramp[:, None, :], (1, 0), max(2.0, .050*h))
    vector = ink-ramp
    # Solid lettering can be more common than any bin of the shaded paper.
    # Compare against paper samples, not the global colour mode.
    if np.median(np.max(abs(vector), axis=2)) < 75:
        return None
    delta = rgb-ramp
    amount = (delta*vector).sum(axis=2) / ((vector*vector).sum(axis=2)+1)
    error = np.max(abs(delta-np.clip(amount, 0, 1)[:, :, None]*vector),axis=2)
    if np.mean(error < 46) < .73 or np.mean(error[raw > .55] < 48) < .60:
        return None
    seed = (amount > .23) & (error < 65)
    if np.mean(seed) < .025 or np.mean(seed) > .73:
        return None
    # Keep narrow outlines and neighbouring figures outside the paper model.
    radius = max(1, min(5, round(min(h,w)*.037)))
    near = cv2.dilate(seed.astype(np.uint8), np.ones((2*radius+1,)*2,np.uint8)) > 0
    erase = near & ((error < 60) | ((error < 100) & (raw > .23)))
    # Fill pinholes inside glyphs without growing into the enclosing line.
    closed = cv2.morphologyEx(erase.astype(np.uint8), cv2.MORPH_CLOSE,
                              np.ones((5,5), np.uint8), borderType=cv2.BORDER_CONSTANT,
                              borderValue=0)
    erase |= (closed > 0) & (error < 105)
    patch[erase] = np.broadcast_to(np.rint(ramp), rgb.shape)[erase].astype(np.uint8)
    return tuple(map(int,ink)), seed.mean() > .245


def textured_mask(raw, radius):
    """Cover both the centre and the outer keyline of outlined glyphs."""
    soft = (raw > .18).astype(np.uint8)
    # Do not let a weak isolated detection remove details unrelated to type.
    _, labels = cv2.connectedComponents(soft)
    good = np.bincount(labels[raw > .45], minlength=int(labels.max()) + 1) > 0
    good[0] = False
    soft = good[labels].astype(np.uint8)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2*radius+1,)*2)
    soft = cv2.dilate(soft, k)
    return cv2.morphologyEx(soft, cv2.MORPH_CLOSE, k)


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort
    ort.disable_telemetry_events()
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = min(6, max(1, (os.cpu_count() or 2)//2))
    opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return ort.InferenceSession(str(MODEL), sess_options=opt, providers=["CPUExecutionProvider"])


@lru_cache(maxsize=12)
def _infer(pixels, mask):
    # The cache is process-local and avoids repeated inference while editing text.
    rgb = np.frombuffer(pixels, np.uint8).reshape((512,512,3))
    erase = np.frombuffer(mask, np.uint8).reshape((1,1,512,512))
    restored = _session().run(None, {
        "image": rgb.transpose(2,0,1)[None].astype(np.float32)/255,
        "mask": erase.astype(np.float32),
    })[0][0]
    return np.clip(restored.transpose(1,2,0), 0, 255).astype(np.uint8)


def restore(page, left, top, mask):
    """Run LaMa on a context window. Write back only masked pixels at native size."""
    x,y,w,h = cv2.boundingRect(mask)
    if not w or not h:
        return
    if not MODEL.is_file():
        area = page[top:top+mask.shape[0], left:left+mask.shape[1]]
        area[:] = cv2.inpaint(area,mask,5,cv2.INPAINT_NS)
        return
    height,width = page.shape[:2]
    side = max(288, int(1.54*max(w,h)))
    l = max(0, min(width-side, left+x+(w-side)//2))
    t = max(0, min(height-side, top+y+(h-side)//2))
    region = page[t:t+side,l:l+side]
    damage = np.zeros(region.shape[:2], np.uint8)
    u,v = left+x-l,top+y-t
    damage[v:v+h,u:u+w] = mask[y:y+h,x:x+w]
    pixels = cv2.resize(region, (512,512), interpolation=cv2.INTER_LINEAR)
    scaled = cv2.resize(damage, (512,512), interpolation=cv2.INTER_NEAREST)
    result = _infer(pixels.tobytes(),scaled.tobytes())
    result = cv2.resize(result, (region.shape[1],region.shape[0]), interpolation=cv2.INTER_CUBIC)
    region[damage > 0] = result[damage > 0]
