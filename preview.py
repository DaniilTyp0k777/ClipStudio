"""Live Preview: макет кадра 9:16 на Pillow. Использует ту же геометрию, что и рендер."""
from __future__ import annotations

from PIL import Image, ImageDraw

import config
from config import CANVAS_H, CANVAS_W, ProjectSettings
from overlays import (
    Box,
    _font,
    box_size,
    check_banner_rules,
    compute_layout,
    cover_crop_box,
    grab_frame,
    overlay_box,
    overlay_still,
    promo_box,
    render_promo,
    ui_zone_boxes,
)

BG = (12, 12, 12)
PLACEHOLDER = (28, 30, 34)
LINE = (70, 74, 82)
TEXT = (200, 204, 210)
OK = (63, 185, 120)
BAD = (229, 72, 77)
ACCENT = (245, 165, 36)


def _label_font(size: int):
    fonts = config.available_fonts()
    path = fonts.get("Segoe UI Bold") or fonts.get("Arial Bold") or next(iter(fonts.values()), "")
    return _font(path, size)


def _placeholder(draw: ImageDraw.ImageDraw, box: Box, title: str) -> None:
    draw.rectangle(box, fill=PLACEHOLDER)
    x1, y1, x2, y2 = box
    font = _label_font(40)
    tw = draw.textlength(title, font=font)
    draw.text(((x1 + x2 - tw) / 2, (y1 + y2) / 2 - 24), title, font=font, fill=(120, 124, 132))


def _paste_cover(canvas: Image.Image, img: Image.Image | None, box: Box, title: str, focus_x: float = 0.5) -> None:
    if img is None:
        _placeholder(ImageDraw.Draw(canvas), box, title)
        return
    w, h = box_size(box)
    crop = cover_crop_box(img.width, img.height, w, h, focus_x)
    canvas.paste(img.crop(crop).resize((w, h), Image.LANCZOS), box[:2])


def _paste_overlay(canvas: Image.Image, img: Image.Image, box: Box) -> None:
    w, h = box_size(box)
    layer = img.convert("RGBA").resize((w, h), Image.LANCZOS)
    canvas.alpha_composite(layer, (box[0], box[1])) if _inside(box) else _composite_clipped(canvas, layer, box)


def _inside(box: Box) -> bool:
    return box[0] >= 0 and box[1] >= 0 and box[2] <= CANVAS_W and box[3] <= CANVAS_H


def _composite_clipped(canvas: Image.Image, layer: Image.Image, box: Box) -> None:
    """Слой частично за краем кадра: вырезаем видимую часть."""
    x1, y1 = max(box[0], 0), max(box[1], 0)
    x2, y2 = min(box[2], CANVAS_W), min(box[3], CANVAS_H)
    if x2 <= x1 or y2 <= y1:
        return
    part = layer.crop((x1 - box[0], y1 - box[1], x2 - box[0], y2 - box[1]))
    canvas.alpha_composite(part, (x1, y1))


def _tag(draw: ImageDraw.ImageDraw, xy: tuple[int, int], text: str, color: tuple[int, int, int]) -> None:
    font = _label_font(40)
    l, t, r, b = draw.textbbox((0, 0), text, font=font)
    x, y = xy
    x = min(max(x, 8), CANVAS_W - (r - l) - 32)
    y = min(max(y, 8), CANVAS_H - (b - t) - 24)
    draw.rounded_rectangle((x, y, x + r - l + 24, y + b - t + 16), radius=6, fill=(*color, 235))
    draw.text((x + 12 - l, y + 8 - t), text, font=font, fill=(10, 10, 10))


def _draw_ui_zones(canvas: Image.Image) -> None:
    """Имитация интерфейса Shorts/TikTok: зоны, которые перекрывают видео."""
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    zones = dict(ui_zone_boxes())
    for name, box in zones.items():
        d.rectangle(box, fill=(0, 0, 0, 110))
        d.rectangle(box, outline=(255, 255, 255, 90), width=2)
    # Кнопки справа
    x1, y1, x2, y2 = zones["Кнопки справа"]
    cx = (x1 + x2) // 2
    step = (y2 - y1) // 5
    for i in range(5):
        cy = y1 + step // 2 + i * step
        d.ellipse((cx - 38, cy - 38, cx + 38, cy + 38), fill=(255, 255, 255, 70))
    # Подпись
    x1, y1, x2, y2 = zones["Подпись и музыка"]
    d.ellipse((40, y1 + 40, 120, y1 + 120), fill=(255, 255, 255, 80))
    d.rounded_rectangle((140, y1 + 60, 520, y1 + 100), radius=8, fill=(255, 255, 255, 80))
    d.rounded_rectangle((40, y1 + 150, 900, y1 + 185), radius=8, fill=(255, 255, 255, 60))
    d.rounded_rectangle((40, y1 + 205, 700, y1 + 240), radius=8, fill=(255, 255, 255, 50))
    # Верхняя панель
    x1, y1, x2, y2 = zones["Верхняя панель"]
    d.rounded_rectangle((420, y1 + 55, 660, y1 + 95), radius=8, fill=(255, 255, 255, 80))
    canvas.alpha_composite(layer)


def render_preview(
    s: ProjectSettings,
    t: float = 0.0,
    show_ui: bool = True,
    midroll_mode: bool = False,
    width: int = config.PREVIEW_W,
) -> Image.Image:
    canvas = Image.new("RGBA", (CANVAS_W, CANVAS_H), (*BG, 255))
    layout = compute_layout(s)
    src_frame = grab_frame(s.source_path, t)

    title = "Сайт (кейсы)" if s.template == "bigballs" else "Основное видео"
    _paste_cover(canvas, src_frame, layout.main, title, s.crop_focus_x)

    if layout.secondary_kind == "gameplay":
        _paste_cover(canvas, grab_frame(s.gameplay_path, 1.0), layout.secondary, "Геймплей")
    elif layout.secondary_kind == "webcam":
        cam = None
        if s.webcam_mode == "crop" and src_frame is not None:
            x1, y1, x2, y2 = s.webcam_crop
            w, h = src_frame.size
            cam = src_frame.crop((int(w * x1), int(h * y1), int(w * x2), int(h * y2)))
        elif s.webcam_mode == "file":
            cam = grab_frame(s.webcam_path, t if s.webcam_synced else 1.0)
        _paste_cover(canvas, cam, layout.secondary, "Вебка стримера")

    draw = ImageDraw.Draw(canvas, "RGBA")
    if layout.seam_y is not None:
        draw.line((0, layout.seam_y, CANVAS_W, layout.seam_y), fill=(*LINE, 255), width=2)

    playerok = s.template == "playerok"
    in_midroll = playerok and s.midroll.enabled and midroll_mode
    if in_midroll:
        # Пауза: основное видео застыло и притушено, поверх — баннер мидролла.
        canvas.alpha_composite(Image.new("RGBA", canvas.size, (0, 0, 0, 70)))
        still = overlay_still(s.midroll.banner, 0.5)
        if still is not None:
            box = overlay_box(s.midroll.banner, still.width / still.height)
            _paste_overlay(canvas, still, box)
        _tag(draw, (24, 180), "ПАУЗА · МИДРОЛЛ С ОЗВУЧКОЙ", ACCENT)
    else:
        still = overlay_still(s.banner, 0.5)
        if still is not None:
            box = overlay_box(s.banner, still.width / still.height)
            _paste_overlay(canvas, still, box)
            if playerok:
                checks = check_banner_rules(s.banner, still.width / still.height)
                ok = all(c.ok for c in checks)
                color = OK if ok else BAD
                draw.rectangle(box, outline=(*color, 255), width=4)
                _tag(draw, (box[0], box[1] - 54), f"{checks[0].detail.split(',')[0]}", color)

    if s.template == "bigballs":
        promo = render_promo(s.promo)
        if promo is not None:
            canvas.alpha_composite(promo, promo_box(s, promo)[:2])

    sticker = overlay_still(s.sticker, 0.5)
    if sticker is not None:
        _paste_overlay(canvas, sticker, overlay_box(s.sticker, sticker.width / sticker.height))

    if show_ui:
        _draw_ui_zones(canvas)

    out = canvas.convert("RGB")
    return out.resize((width, int(width * CANVAS_H / CANVAS_W)), Image.LANCZOS)


def render_timeline(duration: float, midroll_at: float | None, midroll_len: float, window: tuple[float, float] | None,
                    width: int = config.PREVIEW_W) -> Image.Image:
    """Полоса времени клипа: допустимое окно мидролла Playerok и выбранный момент."""
    h = 56
    img = Image.new("RGB", (width * 2, h * 2), (22, 24, 28))
    d = ImageDraw.Draw(img)
    pad = 16
    x0, x1 = pad, width * 2 - pad
    y0, y1 = 44, 72
    total = max(duration + (midroll_len if midroll_at is not None else 0), 0.01)

    def x(tt: float) -> float:
        return x0 + (x1 - x0) * tt / total

    d.rounded_rectangle((x0, y0, x1, y1), radius=6, fill=(48, 52, 58))
    if window is not None:
        d.rectangle((x(window[0]), y0, x(window[1]), y1), fill=(70, 92, 76))
    if midroll_at is not None:
        d.rectangle((x(midroll_at), y0 - 6, x(midroll_at + midroll_len), y1 + 6), fill=ACCENT)
    font = _label_font(22)
    d.text((x0, 10), "0 с", font=font, fill=TEXT)
    end_label = f"{total:.1f} с"
    d.text((x1 - d.textlength(end_label, font=font), 10), end_label, font=font, fill=TEXT)
    if midroll_at is not None:
        lbl = f"мидролл {midroll_at:.1f}–{midroll_at + midroll_len:.1f} с"
        d.text((min(x(midroll_at), x1 - d.textlength(lbl, font=font)), 80), lbl, font=font, fill=ACCENT)
    return img.resize((width, h), Image.LANCZOS)
