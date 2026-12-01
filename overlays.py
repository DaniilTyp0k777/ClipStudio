"""Геометрия кадра, проверки правил и слои поверх видео (баннеры, промокод BigBalls, стикеры).

Pillow-часть (кадры, текст, хромакей) общая для превью и рендера, поэтому превью
совпадает с итоговым видео по положению и размеру каждого слоя.
"""
from __future__ import annotations

import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFont

import config
from config import (
    CANVAS_H,
    CANVAS_W,
    IMAGE_EXTS,
    ChromaSettings,
    OverlayPlacement,
    ProjectSettings,
    PromoSettings,
)

# ---------------------------------------------------------------------------
# Геометрия
# ---------------------------------------------------------------------------
Box = tuple[int, int, int, int]  # x1, y1, x2, y2


def cover_crop_box(src_w: int, src_h: int, dst_w: int, dst_h: int, focus_x: float = 0.5, focus_y: float = 0.5) -> Box:
    """Область исходника, которая после масштабирования заполнит dst без полей (режим cover)."""
    scale = max(dst_w / src_w, dst_h / src_h)
    crop_w = min(src_w, dst_w / scale)
    crop_h = min(src_h, dst_h / scale)
    x1 = (src_w - crop_w) * min(max(focus_x, 0.0), 1.0)
    y1 = (src_h - crop_h) * min(max(focus_y, 0.0), 1.0)
    return int(round(x1)), int(round(y1)), int(round(x1 + crop_w)), int(round(y1 + crop_h))


@dataclass
class Layout:
    main: Box  # основное видео (или сайт в BigBalls)
    secondary: Box | None  # геймплей или вебка
    secondary_kind: str | None  # "gameplay" | "webcam"
    seam_y: int | None  # стык двух областей (центр промокода)


def compute_layout(s: ProjectSettings) -> Layout:
    if s.template == "bigballs":
        seam = _even(CANVAS_H * s.split_ratio)
        return Layout((0, 0, CANVAS_W, seam), (0, seam, CANVAS_W, CANVAS_H), "webcam", seam)
    if s.uses_gameplay:
        seam = _even(CANVAS_H * config.GAMEPLAY_MAIN_RATIO)
        return Layout((0, 0, CANVAS_W, seam), (0, seam, CANVAS_W, CANVAS_H), "gameplay", seam)
    return Layout((0, 0, CANVAS_W, CANVAS_H), None, None, None)


def _even(v: float) -> int:
    return int(round(v / 2.0)) * 2


def box_size(b: Box) -> tuple[int, int]:
    return b[2] - b[0], b[3] - b[1]


def overlay_box(p: OverlayPlacement, aspect: float) -> Box:
    """Прямоугольник слоя в пикселях кадра. aspect = ширина / высота исходника."""
    w = max(2, _even(CANVAS_W * p.width_frac))
    h = max(2, _even(w / max(aspect, 1e-6)))
    cx, cy = CANVAS_W * p.center_x, CANVAS_H * p.center_y
    x1, y1 = int(round(cx - w / 2)), int(round(cy - h / 2))
    return x1, y1, x1 + w, y1 + h


def promo_center_y(s: ProjectSettings) -> int:
    layout = compute_layout(s)
    seam = layout.seam_y if layout.seam_y is not None else CANVAS_H // 2
    return seam + s.promo.offset_y


# ---------------------------------------------------------------------------
# Проверка правил Playerok
# ---------------------------------------------------------------------------
@dataclass
class RuleCheck:
    name: str
    ok: bool
    detail: str


def _intersection(a: Box, b: Box) -> int:
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    return max(w, 0) * max(h, 0)


def ui_zone_boxes() -> list[tuple[str, Box]]:
    return [
        (name, (int(x1 * CANVAS_W), int(y1 * CANVAS_H), int(x2 * CANVAS_W), int(y2 * CANVAS_H)))
        for name, (x1, y1, x2, y2) in config.UI_ZONES
    ]


def check_banner_rules(p: OverlayPlacement, aspect: float) -> list[RuleCheck]:
    """Баннер Playerok: не меньше 1/6 кадра, внутри кадра и не под интерфейсом площадки."""
    box = overlay_box(p, aspect)
    bw, bh = box_size(box)
    area = bw * bh
    screen = CANVAS_W * CANVAS_H
    min_frac = config.PLAYEROK_MIN_BANNER_AREA
    checks = [
        RuleCheck(
            "Площадь баннера",
            area >= screen * min_frac,
            f"{area / screen * 100:.1f} % кадра, нужно не менее {min_frac * 100:.1f} %",
        )
    ]
    visible = _intersection(box, (0, 0, CANVAS_W, CANVAS_H))
    checks.append(
        RuleCheck(
            "Баннер в пределах кадра",
            visible >= area * 0.999,
            "целиком в кадре" if visible >= area * 0.999 else f"за краем {100 - visible / area * 100:.1f} %",
        )
    )
    hidden = [(name, _intersection(box, z)) for name, z in ui_zone_boxes()]
    hidden = [(n, v) for n, v in hidden if v > 0]
    if hidden:
        detail = ", ".join(f"{n}: {v / area * 100:.1f} %" for n, v in hidden)
    else:
        detail = "не пересекается с интерфейсом"
    checks.append(RuleCheck("Не перекрыт интерфейсом", not hidden, detail))
    return checks


def fit_banner_to_rules(p: OverlayPlacement, aspect: float) -> OverlayPlacement:
    """Подбирает ширину и положение, при которых баннер проходит все проверки Playerok.

    Ищет самую большую безопасную область по вертикали (между зонами интерфейса),
    ставит баннер по центру этой области и масштабирует до допустимого размера.
    """
    zones = ui_zone_boxes()
    top_bar = zones[0][1][3]
    right_x1, right_y1, _, right_y2 = zones[1][1]
    bottom_y1 = zones[2][1][1]
    # Две безопасные области: полная ширина над кнопками и узкая полоса рядом с кнопками.
    areas = [
        (0, top_bar, CANVAS_W, right_y1),
        (0, right_y1, right_x1, min(right_y2, bottom_y1)),
    ]
    need = CANVAS_W * CANVAS_H * config.PLAYEROK_MIN_BANNER_AREA
    best: tuple[float, Box] | None = None
    for ax1, ay1, ax2, ay2 in areas:
        aw, ah = ax2 - ax1 - 8, ay2 - ay1 - 8
        w = min(aw, ah * aspect)
        h = w / aspect
        if best is None or w * h > best[0]:
            best = (w * h, (ax1, ay1, ax2, ay2))
    assert best is not None
    area, (ax1, ay1, ax2, ay2) = best
    aw, ah = ax2 - ax1 - 8, ay2 - ay1 - 8
    w = min(aw, ah * aspect)
    # Если достаточно меньшего размера — не раздуваем баннер до максимума, берём минимум + 10 %.
    min_w = (need * aspect) ** 0.5 * 1.10
    if min_w <= w:
        w = min_w
    w_even = _even(w)
    # Округление до чётного может увести за границу области: уменьшаем шагом 2 px.
    while w_even / aspect > ah and w_even > 2:
        w_even -= 2
    return OverlayPlacement(
        path=p.path,
        width_frac=w_even / CANVAS_W,
        center_x=(ax1 + ax2) / 2 / CANVAS_W,
        center_y=(ay1 + ay2) / 2 / CANVAS_H,
        chroma=p.chroma,
    )


# ---------------------------------------------------------------------------
# Кадры из видео (FFmpeg) и хромакей
# ---------------------------------------------------------------------------
def is_image(path: str | None) -> bool:
    return bool(path) and Path(path).suffix.lower() in IMAGE_EXTS


@lru_cache(maxsize=64)
def _grab_frame_cached(path: str, mtime: float, t: float) -> Image.Image | None:
    cmd = [
        config.FFMPEG_BIN, "-hide_banner", "-loglevel", "error",
        "-ss", f"{max(t, 0):.3f}", "-i", path,
        "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-",
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=config.SUBPROCESS_FLAGS).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return None
    import io

    try:
        return Image.open(io.BytesIO(out)).convert("RGB")
    except Exception:
        return None


def grab_frame(path: str | None, t: float = 0.0) -> Image.Image | None:
    """Кадр видео в момент t (RGB) или None, если файл не читается."""
    if not path or not Path(path).exists():
        return None
    p = Path(path)
    if is_image(path):
        return load_image(path, p.stat().st_mtime)
    img = _grab_frame_cached(str(p), p.stat().st_mtime, round(t, 2))
    if img is None and t > 0:
        img = _grab_frame_cached(str(p), p.stat().st_mtime, 0.0)
    return img.copy() if img is not None else None


@lru_cache(maxsize=32)
def load_image(path: str, mtime: float) -> Image.Image | None:
    try:
        with Image.open(path) as im:
            return im.convert("RGBA")
    except Exception:
        return None


def chroma_alpha(rgb: np.ndarray, chroma: ChromaSettings) -> np.ndarray:
    """Маска прозрачности 0..1 по той же формуле, что vfx.MaskColor в MoviePy."""
    color = np.array(chroma.color, dtype=np.float32)
    dist = np.sqrt(((rgb[..., :3].astype(np.float32) - color) ** 2).sum(axis=2))
    if chroma.threshold <= 0:
        return (dist != 0).astype(np.float32)
    s = chroma.stiffness
    # d^s / (thr^s + d^s) == 1 / (1 + (thr/d)^s); так формула не переполняется на больших d.
    with np.errstate(divide="ignore", over="ignore"):
        ratio = np.where(dist > 0, (chroma.threshold / np.maximum(dist, 1e-6)) ** s, np.inf)
    return (1.0 / (1.0 + ratio)).astype(np.float32)


def apply_chroma(img: Image.Image, chroma: ChromaSettings) -> Image.Image:
    rgba = np.array(img.convert("RGBA"))
    alpha = chroma_alpha(rgba, chroma) * (rgba[..., 3].astype(np.float32) / 255.0)
    rgba[..., 3] = np.clip(alpha * 255, 0, 255).astype(np.uint8)
    return Image.fromarray(rgba, "RGBA")


def media_aspect(path: str | None) -> float | None:
    img = grab_frame(path, 0.0)
    if img is None:
        return None
    return img.width / img.height


def overlay_still(p: OverlayPlacement, t: float = 0.0) -> Image.Image | None:
    """Кадр слоя (RGBA) с учётом хромакея — для превью."""
    img = grab_frame(p.path, t)
    if img is None:
        return None
    img = img.convert("RGBA")
    if p.chroma.enabled:
        img = apply_chroma(img, p.chroma)
    return img


# ---------------------------------------------------------------------------
# Текст: промокод BigBalls
# ---------------------------------------------------------------------------
@lru_cache(maxsize=32)
def _font(path: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default(size)


def _rgba(color: str, opacity: float = 1.0) -> tuple[int, int, int, int]:
    r, g, b = ImageColor.getrgb(color)[:3]
    return r, g, b, int(round(255 * min(max(opacity, 0.0), 1.0)))


def render_promo(promo: PromoSettings) -> Image.Image | None:
    """Плашка с промокодом в масштабе кадра 1080×1920 (RGBA)."""
    text = promo.text.strip()
    if not text:
        return None
    fonts = config.available_fonts()
    font = _font(fonts.get(promo.font) or next(iter(fonts.values()), ""), int(promo.size))
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    stroke = int(promo.outline_width)
    l, t, r, b = probe.textbbox((0, 0), text, font=font, stroke_width=stroke)
    tw, th = r - l, b - t
    pad_x, pad_y = int(promo.size * 0.55), int(promo.size * 0.32)
    w = min(CANVAS_W, tw + pad_x * 2)
    h = th + pad_y * 2
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if promo.bg_opacity > 0:
        d.rounded_rectangle((0, 0, w - 1, h - 1), radius=int(h * 0.22), fill=_rgba(promo.bg_color, promo.bg_opacity))
    d.text(
        ((w - tw) / 2 - l, (h - th) / 2 - t),
        text,
        font=font,
        fill=_rgba(promo.color),
        stroke_width=stroke,
        stroke_fill=_rgba(promo.outline_color),
    )
    return img


def promo_box(s: ProjectSettings, img: Image.Image) -> Box:
    cy = promo_center_y(s)
    x1 = (CANVAS_W - img.width) // 2
    y1 = cy - img.height // 2
    return x1, y1, x1 + img.width, y1 + img.height


# ---------------------------------------------------------------------------
# MoviePy: слои для рендера
# ---------------------------------------------------------------------------
def _mp():
    import moviepy

    return moviepy


def cover_clip(clip, dst_w: int, dst_h: int, focus_x: float = 0.5, focus_y: float = 0.5):
    """Масштабирует клип в режиме cover: обрезка в исходном разрешении и resize за один проход Pillow."""
    box = cover_crop_box(clip.w, clip.h, dst_w, dst_h, focus_x, focus_y)
    if box == (0, 0, clip.w, clip.h) and (clip.w, clip.h) == (dst_w, dst_h):
        return clip

    def fit(frame: np.ndarray) -> np.ndarray:
        img = Image.fromarray(frame)
        return np.asarray(img.resize((dst_w, dst_h), Image.BICUBIC, box=box))

    out = clip.image_transform(fit, apply_to=[])
    if clip.mask is not None:
        out = out.with_mask(clip.mask.image_transform(
            lambda m: np.asarray(Image.fromarray(m.astype(np.float32), "F").resize((dst_w, dst_h), Image.BILINEAR, box=box))
        ))
    return out


def apply_mask_color(clip, chroma: ChromaSettings):
    """Хромакей для видео-баннера: vfx.MaskColor (MoviePy 2.x) или vfx.mask_color (1.x)."""
    vfx = _mp().vfx
    if hasattr(vfx, "MaskColor"):
        return clip.with_effects(
            [vfx.MaskColor(color=tuple(chroma.color), threshold=chroma.threshold, stiffness=chroma.stiffness)]
        )
    return vfx.mask_color(clip, color=list(chroma.color), thr=chroma.threshold, s=chroma.stiffness)


def make_overlay_clip(p: OverlayPlacement, duration: float, warnings: list[str], label: str = "Баннер", loop: bool = True):
    """Слой (PNG или видео) нужного размера и позиции. Битый файл не роняет рендер: вернёт None."""
    if not p.path:
        return None
    mp = _mp()
    path = Path(p.path)
    if not path.exists():
        warnings.append(f"{label}: файл не найден ({path.name}), слой пропущен.")
        return None
    try:
        if is_image(str(path)):
            img = load_image(str(path), path.stat().st_mtime)
            if img is None:
                raise ValueError("не удалось прочитать изображение")
            if p.chroma.enabled:
                img = apply_chroma(img, p.chroma)
            x1, y1, x2, y2 = overlay_box(p, img.width / img.height)
            img = img.resize((x2 - x1, y2 - y1), Image.LANCZOS)
            clip = mp.ImageClip(np.array(img), transparent=True).with_duration(duration)
        else:
            clip = mp.VideoFileClip(str(path), audio=False)
            if not clip.duration or clip.duration <= 0:
                raise ValueError("видео без длительности")
            x1, y1, x2, y2 = overlay_box(p, clip.w / clip.h)
            clip = clip.resized((x2 - x1, y2 - y1))
            if p.chroma.enabled:
                clip = apply_mask_color(clip, p.chroma)
            if loop:
                clip = clip.with_effects([mp.vfx.Loop(duration=duration)])
            else:
                clip = clip.with_duration(min(duration, clip.duration))
            # Проверочное чтение кадра: битый поток всплывёт здесь, а не посреди рендера.
            clip.get_frame(0)
        return clip.with_position((x1, y1))
    except Exception as e:  # noqa: BLE001 — любой сбой чтения слоя не должен ронять рендер
        warnings.append(f"{label}: файл {path.name} не читается ({type(e).__name__}: {e}), слой пропущен.")
        return None


def make_promo_clip(s: ProjectSettings, duration: float):
    img = render_promo(s.promo)
    if img is None:
        return None
    x1, y1, _, _ = promo_box(s, img)
    return _mp().ImageClip(np.array(img), transparent=True).with_duration(duration).with_position((x1, y1))
