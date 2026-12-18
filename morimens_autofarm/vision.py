from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from PIL import Image

from morimens_autofarm.config import TemplateSpec


@dataclass(frozen=True)
class MatchResult:
    name: str
    score: float
    color_diff: float
    bbox: tuple[int, int, int, int]
    click_xy: tuple[int, int]


class TemplateLibrary:
    def __init__(self, templates_dir: Path, specs: dict[str, TemplateSpec]) -> None:
        self._dir = templates_dir
        self._specs = specs
        self._cache: dict[str, np.ndarray] = {}

    def get_spec(self, name: str) -> TemplateSpec | None:
        return self._specs.get(name)

    def names(self) -> list[str]:
        return list(self._specs.keys())

    def load_rgb(self, name: str) -> np.ndarray | None:
        if name in self._cache:
            return self._cache[name]
        spec = self._specs.get(name)
        if spec is None:
            return None
        path = self._dir / spec.filename
        if not path.exists():
            return None
        arr = np.asarray(Image.open(path).convert("RGB"), dtype=np.uint8)
        self._cache[name] = arr
        return arr

    def invalidate(self, name: str | None = None) -> None:
        if name is None:
            self._cache.clear()
        else:
            self._cache.pop(name, None)


def _to_gray(rgb: np.ndarray) -> np.ndarray:
    arr = rgb.astype(np.float64, copy=False)
    return 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]


def _next_fft_size(n: int) -> int:
    size = 1
    while size < n:
        size <<= 1
    return size


def match_template_zncc(haystack_gray: np.ndarray, needle_gray: np.ndarray) -> np.ndarray:
    """Compute zero-mean normalized cross-correlation map in [-1.0, 1.0]."""
    h_img = np.asarray(haystack_gray, dtype=np.float64)
    n_img = np.asarray(needle_gray, dtype=np.float64)
    H, W = h_img.shape
    h, w = n_img.shape
    if h == 0 or w == 0 or h > H or w > W:
        return np.empty((0, 0), dtype=np.float32)

    n_mean = float(n_img.mean())
    n_zero = n_img - n_mean
    n_energy = float(np.sum(n_zero * n_zero))
    if n_energy < 1e-6:
        return np.zeros((H - h + 1, W - w + 1), dtype=np.float32)

    # Cross-correlation via FFT (flip needle for convolution)
    fft_h = _next_fft_size(H + h - 1)
    fft_w = _next_fft_size(W + w - 1)
    n_flipped = n_zero[::-1, ::-1]
    corr_full = np.fft.irfft2(
        np.fft.rfft2(h_img, (fft_h, fft_w)) * np.fft.rfft2(n_flipped, (fft_h, fft_w)),
        (fft_h, fft_w),
    )
    numerator = corr_full[h - 1 : H, w - 1 : W]

    # Integral images for local sum and local sum-of-squares
    pad_sum = np.zeros((H + 1, W + 1), dtype=np.float64)
    pad_sum[1:, 1:] = np.cumsum(np.cumsum(h_img, axis=0), axis=1)
    win_sum = pad_sum[h:, w:] - pad_sum[:-h, w:] - pad_sum[h:, :-w] + pad_sum[:-h, :-w]

    pad_sq = np.zeros((H + 1, W + 1), dtype=np.float64)
    pad_sq[1:, 1:] = np.cumsum(np.cumsum(h_img * h_img, axis=0), axis=1)
    win_sq = pad_sq[h:, w:] - pad_sq[:-h, w:] - pad_sq[h:, :-w] + pad_sq[:-h, :-w]

    area = float(h * w)
    local_energy = win_sq - (win_sum * win_sum) / area
    local_energy = np.maximum(local_energy, 0.0)
    denom = np.sqrt(local_energy * n_energy)

    scores = np.zeros_like(numerator, dtype=np.float64)
    valid = denom > 1e-6
    scores[valid] = numerator[valid] / denom[valid]
    np.clip(scores, -1.0, 1.0, out=scores)
    return scores.astype(np.float32)


def _rescale_template(template_rgb: np.ndarray, spec: TemplateSpec, frame_w: int, frame_h: int) -> np.ndarray:
    if spec.ref_width <= 0 or spec.ref_height <= 0:
        return template_rgb
    if frame_w == spec.ref_width and frame_h == spec.ref_height:
        return template_rgb
    scale_x = frame_w / float(spec.ref_width)
    scale_y = frame_h / float(spec.ref_height)
    new_w = max(2, int(round(template_rgb.shape[1] * scale_x)))
    new_h = max(2, int(round(template_rgb.shape[0] * scale_y)))
    return np.asarray(Image.fromarray(template_rgb).resize((new_w, new_h), Image.Resampling.BICUBIC), dtype=np.uint8)


def _compute_color_diff(patch_rgb: np.ndarray, template_rgb: np.ndarray) -> float:
    """Foreground-weighted RGB and chroma difference so dark UI backgrounds do not dilute dimmed/greyed mismatches."""
    p = patch_rgb.astype(np.float32)
    t = template_rgb.astype(np.float32)
    p_chroma = np.max(p, axis=2) - np.min(p, axis=2)
    t_chroma = np.max(t, axis=2) - np.min(t, axis=2)
    t_val = np.max(t, axis=2)

    # Focus on salient foreground pixels (bright or colorful regions of the template)
    salience = 0.5 * t_val + 0.5 * t_chroma
    cutoff = float(np.percentile(salience, 70))
    fg_mask = salience >= max(cutoff, 40.0)
    if int(np.count_nonzero(fg_mask)) >= max(8, int(0.05 * salience.size)):
        rgb_diff = float(np.mean(np.abs(p[fg_mask] - t[fg_mask])))
        chroma_diff = float(np.mean(np.abs(p_chroma[fg_mask] - t_chroma[fg_mask])))
    else:
        rgb_diff = float(np.mean(np.abs(p - t)))
        chroma_diff = float(np.mean(np.abs(p_chroma - t_chroma)))
    return 0.5 * rgb_diff + 0.5 * chroma_diff


def find_all_matches(
    frame_rgb: np.ndarray,
    template_rgb: np.ndarray,
    spec: TemplateSpec,
    max_results: int = 5,
) -> list[MatchResult]:
    frame_h, frame_w = frame_rgb.shape[:2]
    rx1, ry1, rx2, ry2 = spec.search_roi.to_pixels(frame_w, frame_h)
    roi_rgb = frame_rgb[ry1:ry2, rx1:rx2]
    tpl_rgb = _rescale_template(template_rgb, spec, frame_w, frame_h)
    th, tw = tpl_rgb.shape[:2]
    if th > roi_rgb.shape[0] or tw > roi_rgb.shape[1]:
        return []

    scores = match_template_zncc(_to_gray(roi_rgb), _to_gray(tpl_rgb))
    if scores.size == 0:
        return []

    work = scores.copy()
    matches: list[MatchResult] = []
    suppress_y = max(1, th // 2)
    suppress_x = max(1, tw // 2)
    max_attempts = max_results * 6

    for _ in range(max_attempts):
        if len(matches) >= max_results:
            break
        flat_idx = int(np.argmax(work))
        best_score = float(work.flat[flat_idx])
        if best_score < spec.threshold:
            break
        py, px = divmod(flat_idx, work.shape[1])

        # Suppress neighborhood before continuing so rejected candidates do not loop
        sy1 = max(0, py - suppress_y)
        sy2 = min(work.shape[0], py + suppress_y + 1)
        sx1 = max(0, px - suppress_x)
        sx2 = min(work.shape[1], px + suppress_x + 1)
        work[sy1:sy2, sx1:sx2] = -1.0

        patch_rgb = roi_rgb[py : py + th, px : px + tw]
        color_diff = _compute_color_diff(patch_rgb, tpl_rgb)
        if spec.color_check and color_diff > spec.max_color_diff:
            continue

        x1 = rx1 + px
        y1 = ry1 + py
        x2 = x1 + tw
        y2 = y1 + th
        if spec.click_point is not None:
            click_xy = spec.click_point.to_pixels(frame_w, frame_h)
        else:
            click_xy = ((x1 + x2) // 2, (y1 + y2) // 2)

        matches.append(
            MatchResult(
                name=spec.name,
                score=best_score,
                color_diff=color_diff,
                bbox=(x1, y1, x2, y2),
                click_xy=click_xy,
            )
        )

    return matches


def find_template(
    frame_rgb: np.ndarray,
    template_rgb: np.ndarray,
    spec: TemplateSpec,
) -> MatchResult | None:
    matches = find_all_matches(frame_rgb, template_rgb, spec, max_results=1)
    if not matches and spec.ref_width > 0 and spec.ref_height > 0:
        # A maximized window can lose height to the title bar and taskbar.
        # Try uniform UI scaling within the same ROI, keeping both thresholds.
        h, w = frame_rgb.shape[:2]
        sx, sy = w / spec.ref_width, h / spec.ref_height
        if 1.02 <= max(sx, sy) / min(sx, sy) <= 1.10:
            scale = min(sx, sy)
            uniform = replace(spec, ref_width=round(w / scale), ref_height=round(h / scale))
            matches = find_all_matches(frame_rgb, template_rgb, uniform, max_results=1)
    return matches[0] if matches else None


def _matched_gray(tpl: np.ndarray, w: int, h: int) -> np.ndarray:
    return _to_gray(np.asarray(Image.fromarray(tpl).resize((w, h), Image.Resampling.BICUBIC)))


def _stroke_response(gray: np.ndarray) -> np.ndarray:
    # A two-pixel Laplacian suppresses slow background gradients around the letters.
    return (4 * gray[2:-2, 2:-2] - gray[:-4, 2:-2] - gray[4:, 2:-2]
            - gray[2:-2, :-4] - gray[2:-2, 4:])


def find_auto_off_candidate(frame: np.ndarray, library: TemplateLibrary) -> MatchResult | None:
    """Propose a dim AUTO only when its lettering survives a background change."""
    spec = library.get_spec("auto_off")
    tpl = library.load_rgb("auto_off")
    if spec is None or tpl is None or not spec.color_check:
        return None
    candidate = find_template(frame, tpl, replace(spec, threshold=0.65))
    if candidate is None or candidate.score >= spec.threshold:
        return None
    x1, y1, x2, y2 = candidate.bbox
    patch = _to_gray(frame[y1:y2, x1:x2])
    if min(patch.shape) < 10:
        return None
    ref = _matched_gray(tpl, x2 - x1, y2 - y1)
    if abs(np.percentile(patch, 96) - np.percentile(ref, 96)) > 22:
        return None
    score = match_template_zncc(_stroke_response(patch), _stroke_response(ref))[0, 0]
    return candidate if score >= 0.87 else None


def find_lit_auto_candidate(
    frame: np.ndarray, library: TemplateLibrary, clicked: MatchResult
) -> MatchResult | None:
    """Look for brightened lettering at the last OFF hit. Never a click target."""
    tpl = library.load_rgb("auto_off")
    x1, y1, x2, y2 = clicked.bbox
    w, h = x2 - x1, y2 - y1
    if tpl is None or min(w, h) < 10:
        return None
    ref = _matched_gray(tpl, w, h)
    ink = ref >= 120
    if np.count_nonzero(ink) < 32:
        return None
    # The enabled label can shift slightly when the glow appears.
    left, top = max(0, x1 - 3), max(0, y1 - 3)
    area = _to_gray(frame[top:y2 + 3, left:x2 + 3])
    # Suppress background pixels separately for the dim and illuminated text.
    # The shipped OFF strokes peak near 143 and the ON strokes near 254.
    scores = match_template_zncc(np.clip(area - 185, 0, 55), np.clip(ref - 95, 0, 45))
    if not scores.size or scores.max() < 0.85:
        return None
    dy, dx = np.unravel_index(scores.argmax(), scores.shape)
    patch = area[dy:dy + h, dx:dx + w]
    bright = float(np.median(patch[ink]))
    if bright < 205 or bright - np.median(ref[ink]) < 55 or bright - np.median(patch) < 65:
        return None
    x, y = left + int(dx), top + int(dy)
    return replace(clicked, name="auto_on", score=float(scores.max()), bbox=(x, y, x + w, y + h))
