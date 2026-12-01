"""Загрузка исходников, сборка кадра 9:16 и рендер клипов (включая мидролл Playerok с паузой)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

import config
from config import CANVAS_H, CANVAS_W, ProjectSettings
from overlays import box_size, compute_layout, cover_clip, make_overlay_clip, make_promo_clip

ProgressCb = Callable[[float, str], None]


# ---------------------------------------------------------------------------
# Сведения о файле
# ---------------------------------------------------------------------------
@dataclass
class MediaInfo:
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool


def probe(path: str) -> MediaInfo:
    """Длительность, размер, FPS и наличие звука. ffprobe, а без него — MoviePy."""
    if config.FFPROBE_BIN:
        cmd = [config.FFPROBE_BIN, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", path]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60, creationflags=config.SUBPROCESS_FLAGS)
            data = json.loads(res.stdout or "{}")
            streams = data.get("streams", [])
            video = next((s for s in streams if s.get("codec_type") == "video"), None)
            if video:
                num, _, den = (video.get("avg_frame_rate") or "0/1").partition("/")
                fps = float(num) / float(den or 1) if float(den or 1) else 0.0
                duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0)
                w, h = int(video.get("width", 0)), int(video.get("height", 0))
                rotation = _rotation(video)
                if rotation in (90, 270):
                    w, h = h, w
                return MediaInfo(duration, w, h, fps or config.FPS, any(s.get("codec_type") == "audio" for s in streams))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    from moviepy import VideoFileClip

    with VideoFileClip(path) as clip:
        return MediaInfo(float(clip.duration or 0), clip.w, clip.h, float(clip.fps or config.FPS), clip.audio is not None)


def _rotation(stream: dict) -> int:
    for sd in stream.get("side_data_list", []) or []:
        if "rotation" in sd:
            return abs(int(sd["rotation"])) % 360
    tag = (stream.get("tags") or {}).get("rotate")
    return abs(int(tag)) % 360 if tag else 0


# ---------------------------------------------------------------------------
# Источник: ссылка или файл
# ---------------------------------------------------------------------------
def download_url(url: str, progress: ProgressCb | None = None) -> str:
    """Скачивает ролик по ссылке через yt-dlp в папку uploads. Возвращает путь к mp4."""
    import yt_dlp

    def hook(d: dict) -> None:
        if not progress:
            return
        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes", 0)
            progress(min(done / total, 1.0) if total else 0.0, f"Загрузка: {done / 1e6:.1f} МБ")
        elif d.get("status") == "finished":
            progress(1.0, "Склейка дорожек…")

    opts = {
        "format": "bv*[height<=1920][ext=mp4]+ba[ext=m4a]/bv*[height<=1920]+ba/b[height<=1920]/b",
        "merge_output_format": "mp4",
        "outtmpl": str(config.UPLOADS_DIR / "%(title).80B [%(id)s].%(ext)s"),
        "restrictfilenames": False,
        "windowsfilenames": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
        "ffmpeg_location": str(Path(config.FFMPEG_BIN).parent) if Path(config.FFMPEG_BIN).exists() else None,
    }
    with yt_dlp.YoutubeDL({k: v for k, v in opts.items() if v is not None}) as ydl:
        info = ydl.extract_info(url, download=True)
        path = Path(ydl.prepare_filename(info))
    if path.suffix.lower() != ".mp4" and path.with_suffix(".mp4").exists():
        path = path.with_suffix(".mp4")
    if not path.exists():
        raise FileNotFoundError("yt-dlp завершился, но файл не найден")
    return str(path)


def save_upload(uploaded, target_dir: Path) -> str:
    """Сохраняет файл из st.file_uploader на диск блоками (большие файлы не держим в памяти дважды)."""
    target_dir.mkdir(parents=True, exist_ok=True)
    name = safe_name(uploaded.name)
    dest = target_dir / name
    uploaded.seek(0)
    with open(dest, "wb") as f:
        shutil.copyfileobj(uploaded, f, length=8 * 1024 * 1024)
    return str(dest)


def safe_name(name: str) -> str:
    stem, ext = os.path.splitext(name)
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", stem).strip(" .") or "file"
    return f"{stem[:100]}{ext.lower()}"


def list_media(folder: Path, exts: set[str]) -> list[str]:
    return sorted(str(p) for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts)


# ---------------------------------------------------------------------------
# Правила мидролла Playerok
# ---------------------------------------------------------------------------
def midroll_window(duration: float) -> tuple[float, float] | None:
    """Допустимый интервал начала мидролла для ролика данной длины.

    < 20 сек: любой момент, кроме последних 3 сек.
    >= 20 сек: с 10-й по 20-ю секунду.
    """
    if duration < config.PLAYEROK_SHORT_CLIP:
        hi = duration - config.PLAYEROK_TAIL_GUARD
        if hi <= 0:
            return None
        return 0.0, hi
    lo, hi = config.PLAYEROK_LONG_WINDOW
    return lo, min(hi, duration)


def midroll_time(duration: float, position: float) -> float | None:
    """Момент мидролла: position — доля допустимого окна (0 — начало окна, 1 — конец)."""
    window = midroll_window(duration)
    if window is None:
        return None
    lo, hi = window
    # Точный конец окна у короткого ролика — ровно за 3 сек до конца; отступаем на кадр внутрь.
    hi_inner = max(lo, hi - 1.0 / config.FPS)
    lo_inner = lo + (1.0 / config.FPS if lo == 0 else 0)
    return round(lo_inner + (hi_inner - lo_inner) * min(max(position, 0.0), 1.0), 3)


def midroll_duration(s: ProjectSettings, warnings: list[str] | None = None) -> float:
    """Длина мидролла: заданная вручную, иначе длина озвучки, иначе длина видео-баннера."""
    m = s.midroll
    if m.duration > 0:
        return float(m.duration)
    for path in (m.audio_path, m.banner.path):
        if path and Path(path).exists() and not _is_image(path):
            try:
                info = probe(path)
                if info.duration > 0:
                    return float(min(info.duration, 15.0))
            except Exception as e:  # noqa: BLE001
                if warnings is not None:
                    warnings.append(f"Мидролл: не удалось узнать длину {Path(path).name} ({e}).")
    return config.MIDROLL_FALLBACK_DURATION


def _is_image(path: str) -> bool:
    return Path(path).suffix.lower() in config.IMAGE_EXTS


# ---------------------------------------------------------------------------
# Рендер
# ---------------------------------------------------------------------------
@dataclass
class ClipSpec:
    start: float
    end: float
    name: str

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class RenderResult:
    path: str
    duration: float
    midroll_at: float | None
    warnings: list[str] = field(default_factory=list)


class _StreamlitLogger:
    """Логгер proglog, который пересылает прогресс кадров в колбэк интерфейса."""

    def __new__(cls, callback: ProgressCb | None):
        from proglog import ProgressBarLogger

        class Logger(ProgressBarLogger):
            def bars_callback(self, bar, attr, value, old_value=None):
                if callback is None or attr != "index":
                    return
                total = self.bars[bar].get("total") or 0
                if not total:
                    return
                frac = min(value / total, 1.0)
                if bar == "chunk":
                    callback(frac * 0.1, "Звук")
                elif bar == "frame_index" or bar == "t":
                    callback(0.1 + frac * 0.9, f"Кадры {value}/{total}")

        return Logger()


def build_base(s: ProjectSettings, spec: ClipSpec, opened: list, warnings: list[str]):
    """Основной кадр 9:16 без баннеров: видео / видео+геймплей / сайт+вебка (BigBalls)."""
    from moviepy import CompositeAudioClip, CompositeVideoClip, VideoFileClip, vfx

    layout = compute_layout(s)
    source = VideoFileClip(s.source_path)
    opened.append(source)
    end = min(spec.end, source.duration)
    main = source.subclipped(spec.start, end)
    duration = main.duration
    mw, mh = box_size(layout.main)
    layers = [cover_clip(main, mw, mh, s.crop_focus_x).with_position(layout.main[:2])]
    audio = main.audio

    if layout.secondary_kind == "gameplay":
        try:
            gp = VideoFileClip(s.gameplay_path, audio=False)
            opened.append(gp)
            if gp.duration > duration + 1:
                # Каждый клип берёт свой участок геймплея, чтобы ролики не повторялись.
                offset = spec.start % (gp.duration - duration)
                gp = gp.subclipped(offset, offset + duration)
            else:
                gp = gp.with_effects([vfx.Loop(duration=duration)])
            gw, gh = box_size(layout.secondary)
            layers.append(cover_clip(gp, gw, gh).with_position(layout.secondary[:2]))
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Геймплей не читается ({e}); видео растянуто на весь кадр.")
            layers = [cover_clip(main, CANVAS_W, CANVAS_H, s.crop_focus_x).with_position((0, 0))]

    elif layout.secondary_kind == "webcam":
        cw, ch = box_size(layout.secondary)
        cam = None
        cam_audio = None
        if s.webcam_mode == "crop":
            x1, y1, x2, y2 = s.webcam_crop
            region = main.cropped(
                x1=int(main.w * x1), y1=int(main.h * y1), x2=int(main.w * x2), y2=int(main.h * y2)
            )
            cam = cover_clip(region, cw, ch)
        elif s.webcam_path:
            try:
                cam_src = VideoFileClip(s.webcam_path)
                opened.append(cam_src)
                if s.webcam_synced and cam_src.duration >= spec.start + 0.5:
                    cam_part = cam_src.subclipped(spec.start, min(end, cam_src.duration))
                else:
                    cam_part = cam_src
                if cam_part.duration < duration:
                    cam_part = cam_part.with_effects([vfx.Loop(duration=duration)])
                else:
                    cam_part = cam_part.subclipped(0, duration)
                cam_audio = cam_part.audio
                cam = cover_clip(cam_part.without_audio(), cw, ch)
            except Exception as e:  # noqa: BLE001
                warnings.append(f"Вебка не читается ({e}); нижняя часть залита фоном.")
        if cam is not None:
            layers.append(cam.with_position(layout.secondary[:2]))
        if s.audio_mix == "webcam" and cam_audio is not None:
            audio = cam_audio
        elif s.audio_mix == "both" and cam_audio is not None:
            audio = CompositeAudioClip([a for a in (main.audio, cam_audio) if a is not None])

    base = CompositeVideoClip([l.without_audio() for l in layers], size=(CANVAS_W, CANVAS_H), bg_color=(12, 12, 12))
    base = base.with_duration(duration)
    return base.with_audio(audio) if audio is not None else base


def build_midroll(s: ProjectSettings, base, t: float, md: float, opened: list, warnings: list[str]):
    """Пауза основного видео: застывший кадр без звука + баннер мидролла со своей озвучкой."""
    from moviepy import AudioFileClip, CompositeVideoClip, ImageClip

    frame_t = min(max(t - 1.0 / s.fps, 0.0), base.duration - 1.0 / s.fps)
    frozen = ImageClip(np.asarray(base.get_frame(frame_t)).astype("uint8")).with_duration(md)
    layers = [frozen]
    banner = make_overlay_clip(s.midroll.banner, md, warnings, label="Мидролл", loop=True)
    if banner is not None:
        layers.append(banner)
    else:
        warnings.append("Мидролл: баннер не загружен, будет только пауза с озвучкой.")
    mid = CompositeVideoClip(layers, size=(CANVAS_W, CANVAS_H)).with_duration(md)

    voice = None
    for path in (s.midroll.audio_path, s.midroll.banner.path):
        if not path or not Path(path).exists() or _is_image(path):
            continue
        try:
            a = AudioFileClip(path)
            opened.append(a)
            voice = a.subclipped(0, min(md, a.duration))
            break
        except Exception:  # noqa: BLE001 — у видео-баннера может не быть звука; пробуем следующий источник
            continue
    if voice is None:
        warnings.append("Мидролл: озвучка не найдена, пауза пройдёт без звука.")
        return mid
    return mid.with_audio(voice)


def compose(s: ProjectSettings, spec: ClipSpec, opened: list, warnings: list[str]):
    """Итоговый клип: основа, мидролл (Playerok), баннер, промокод (BigBalls), стикер."""
    from moviepy import CompositeVideoClip, concatenate_videoclips

    base = build_base(s, spec, opened, warnings)
    d = base.duration
    midroll_at: float | None = None
    md = 0.0
    timeline = base

    if s.template == "playerok" and s.midroll.enabled:
        midroll_at = midroll_time(d, s.midroll.position)
        if midroll_at is None:
            warnings.append(
                f"Мидролл пропущен: ролик {d:.1f} с короче {config.PLAYEROK_TAIL_GUARD:.0f} с, "
                "по правилам Playerok его негде разместить."
            )
        else:
            md = midroll_duration(s, warnings)
            mid = build_midroll(s, base, midroll_at, md, opened, warnings)
            parts = [base.subclipped(0, midroll_at), mid]
            if d - midroll_at > 1e-3:
                parts.append(base.subclipped(midroll_at, d))
            timeline = concatenate_videoclips(parts, method="chain")

    total = timeline.duration
    layers = [timeline]

    # Стандартный баннер крутится по кругу всё время, кроме паузы мидролла.
    if s.banner.path:
        segments = [(0.0, total)] if midroll_at is None else [(0.0, midroll_at), (midroll_at + md, total)]
        for seg_start, seg_end in segments:
            if seg_end - seg_start < 1e-3:
                continue
            clip = make_overlay_clip(s.banner, seg_end - seg_start, warnings, label="Баннер")
            if clip is None:
                break
            layers.append(clip.with_start(seg_start))

    if s.template == "bigballs":
        promo = make_promo_clip(s, total)
        if promo is not None:
            layers.append(promo)

    if s.sticker.path:
        sticker = make_overlay_clip(s.sticker, total, warnings, label="Стикер")
        if sticker is not None:
            layers.append(sticker)

    final = CompositeVideoClip(layers, size=(CANVAS_W, CANVAS_H)).with_duration(total)
    if timeline.audio is not None:
        final = final.with_audio(timeline.audio)
    return final, midroll_at


def render_clip(s: ProjectSettings, spec: ClipSpec, progress: ProgressCb | None = None) -> RenderResult:
    """Рендерит один клип в output/. Все открытые файлы закрываются даже при ошибке."""
    if not s.source_path or not Path(s.source_path).exists():
        raise FileNotFoundError("Не выбран исходный видеофайл")
    warnings: list[str] = []
    opened: list = []
    out = config.OUTPUT_DIR / f"{safe_name(spec.name)}.mp4"
    final = None
    try:
        final, midroll_at = compose(s, spec, opened, warnings)
        final.write_videofile(
            str(out),
            fps=s.fps,
            codec="libx264",
            audio_codec="aac",
            audio_bitrate="192k",
            preset=s.preset,
            pixel_format="yuv420p",
            ffmpeg_params=["-crf", str(s.crf), "-movflags", "+faststart"],
            threads=os.cpu_count() or 4,
            temp_audiofile_path=str(config.TEMP_DIR),
            logger=_StreamlitLogger(progress),
        )
        return RenderResult(str(out), float(final.duration), midroll_at, warnings)
    finally:
        if final is not None:
            try:
                final.close()
            except Exception:  # noqa: BLE001
                pass
        for clip in opened:
            try:
                clip.close()
            except Exception:  # noqa: BLE001
                pass
