"""Настройки ClipMaster Pro: пути, константы кадра, правила шаблонов и модель настроек проекта."""
from __future__ import annotations

import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Пути
# ---------------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent
BANNERS_DIR = BASE_DIR / "banners"
GAMEPLAY_DIR = BASE_DIR / "gameplay"
TEMP_DIR = BASE_DIR / "temp"
UPLOADS_DIR = BASE_DIR / "uploads"
OUTPUT_DIR = BASE_DIR / "output"
FONTS_DIR = BASE_DIR / "fonts"

for _d in (BANNERS_DIR, GAMEPLAY_DIR, TEMP_DIR, UPLOADS_DIR, OUTPUT_DIR, FONTS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".gif"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}

# ---------------------------------------------------------------------------
# FFmpeg: системный бинарник, если есть, иначе из imageio-ffmpeg.
# Переменную окружения выставляем до импорта moviepy, чтобы он использовал тот же ffmpeg.
# ---------------------------------------------------------------------------


def _find_ffmpeg() -> str:
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


FFMPEG_BIN = _find_ffmpeg()
FFPROBE_BIN = shutil.which("ffprobe")  # может отсутствовать; тогда используем moviepy
os.environ.setdefault("FFMPEG_BINARY", FFMPEG_BIN)

# Скрываем консольные окна дочерних процессов на Windows.
SUBPROCESS_FLAGS = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW

# ---------------------------------------------------------------------------
# Кадр
# ---------------------------------------------------------------------------
CANVAS_W = 1080
CANVAS_H = 1920
FPS = 30
PREVIEW_W = 405  # ширина превью в интерфейсе (высота = 720)

# Разметка экрана
GAMEPLAY_MAIN_RATIO = 0.70  # видео сверху 70 %, геймплей снизу 30 %
BIGBALLS_DEFAULT_SPLIT = 0.60  # сайт сверху 60 %, вебка снизу 40 %

# Зоны интерфейса Shorts/TikTok, которые перекрывают кадр (доли ширины/высоты: x1, y1, x2, y2).
UI_ZONES: list[tuple[str, tuple[float, float, float, float]]] = [
    ("Верхняя панель", (0.0, 0.0, 1.0, 0.08)),
    ("Кнопки справа", (0.86, 0.42, 1.0, 0.80)),
    ("Подпись и музыка", (0.0, 0.80, 1.0, 1.0)),
]

# ---------------------------------------------------------------------------
# Правила шаблонов
# ---------------------------------------------------------------------------
TEMPLATES = {
    "standard": "Обычный",
    "playerok": "Playerok",
    "bigballs": "BigBalls",
}

PLAYEROK_MIN_BANNER_AREA = 1 / 6  # баннер занимает не менее 1/6 кадра
PLAYEROK_SHORT_CLIP = 20.0  # граница «короткого» ролика, сек
PLAYEROK_TAIL_GUARD = 3.0  # в коротком ролике мидролл не ставится в последние 3 сек
PLAYEROK_LONG_WINDOW = (10.0, 20.0)  # окно мидролла для роликов от 20 сек
MIDROLL_FALLBACK_DURATION = 3.0  # длительность мидролла-картинки без озвучки

LANGUAGES = {"ru": "Русский", "en": "English", "auto": "Определить автоматически"}

# ---------------------------------------------------------------------------
# API для SEO (OpenAI-совместимый)
# ---------------------------------------------------------------------------
DEFAULT_API_BASE = os.getenv("CLIPMASTER_API_BASE", "https://api.samp.team/v1")
DEFAULT_API_KEY = os.getenv("CLIPMASTER_API_KEY", "")
DEFAULT_API_MODEL = os.getenv("CLIPMASTER_API_MODEL", "qwen3-max")
API_MODEL_SUGGESTIONS = ["qwen3-max", "qwen3.8-omni-flash"]

WHISPER_MODELS = ["tiny", "base", "small", "medium", "large-v3"]

# ---------------------------------------------------------------------------
# Шрифты (кириллица). Первый найденный становится шрифтом по умолчанию.
# ---------------------------------------------------------------------------
_WIN_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
_FONT_CANDIDATES = {
    "Arial Bold": ["arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf"],
    "Arial Black": ["ariblk.ttf"],
    "Impact": ["impact.ttf"],
    "Segoe UI Bold": ["segoeuib.ttf"],
    "Segoe UI": ["segoeui.ttf"],
    "Bahnschrift": ["bahnschrift.ttf"],
    "Tahoma Bold": ["tahomabd.ttf"],
    "Verdana Bold": ["verdanab.ttf"],
    "Consolas Bold": ["consolab.ttf"],
    "Arial": ["arial.ttf", "DejaVuSans.ttf"],
}
_FONT_DIRS = [FONTS_DIR, _WIN_FONTS, Path("/usr/share/fonts/truetype/dejavu"), Path("/Library/Fonts")]


def available_fonts() -> dict[str, str]:
    """Имя шрифта -> путь к файлу. Пользовательские .ttf/.otf из папки fonts идут первыми."""
    fonts: dict[str, str] = {}
    for f in sorted(FONTS_DIR.glob("*")):
        if f.suffix.lower() in {".ttf", ".otf"}:
            fonts[f.stem] = str(f)
    for name, files in _FONT_CANDIDATES.items():
        for fname in files:
            hit = next((d / fname for d in _FONT_DIRS if (d / fname).exists()), None)
            if hit:
                fonts[name] = str(hit)
                break
    return fonts


def default_font_name() -> str:
    fonts = available_fonts()
    return next(iter(fonts), "")


# ---------------------------------------------------------------------------
# Модель настроек проекта (общая для превью и рендера)
# ---------------------------------------------------------------------------
@dataclass
class ChromaSettings:
    enabled: bool = False
    color: tuple[int, int, int] = (0, 255, 0)
    threshold: float = 120.0
    stiffness: float = 6.0


@dataclass
class OverlayPlacement:
    """Медиа-слой поверх кадра: ширина в долях кадра, центр в долях кадра."""

    path: str | None = None
    width_frac: float = 0.9
    center_x: float = 0.5
    center_y: float = 0.25
    chroma: ChromaSettings = field(default_factory=ChromaSettings)


@dataclass
class MidrollSettings:
    enabled: bool = False
    banner: OverlayPlacement = field(default_factory=lambda: OverlayPlacement(width_frac=0.9, center_y=0.42))
    audio_path: str | None = None  # отдельная озвучка (для PNG-баннера или замены звука видео)
    duration: float = 0.0  # 0 = по длине озвучки/видео
    position: float = 0.5  # момент мидролла как доля допустимого окна Playerok (0..1)


@dataclass
class PromoSettings:
    text: str = "LEXA + 10 FPS"
    font: str = ""
    size: int = 84
    color: str = "#FFFFFF"
    bg_color: str = "#111111"
    bg_opacity: float = 0.85
    outline_color: str = "#000000"
    outline_width: int = 0
    offset_y: int = 0  # смещение от стыка видео и вебки, px


@dataclass
class ProjectSettings:
    source_path: str | None = None
    language: str = "ru"
    template: str = "standard"
    crop_focus_x: float = 0.5  # куда смещать кадрирование основного видео по горизонтали
    gameplay_path: str | None = None
    # BigBalls
    split_ratio: float = BIGBALLS_DEFAULT_SPLIT
    webcam_mode: str = "file"  # "file" — отдельный файл, "crop" — область основного видео
    webcam_path: str | None = None
    webcam_synced: bool = True
    webcam_crop: tuple[float, float, float, float] = (0.70, 0.62, 1.0, 1.0)  # x1, y1, x2, y2 в долях
    audio_mix: str = "both"  # both | main | webcam
    promo: PromoSettings = field(default_factory=PromoSettings)
    # Слои
    banner: OverlayPlacement = field(default_factory=OverlayPlacement)
    midroll: MidrollSettings = field(default_factory=MidrollSettings)
    sticker: OverlayPlacement = field(
        default_factory=lambda: OverlayPlacement(width_frac=0.22, center_x=0.18, center_y=0.72)
    )
    # Рендер
    fps: int = FPS
    crf: int = 20
    preset: str = "veryfast"

    @property
    def uses_gameplay(self) -> bool:
        return self.template != "bigballs" and bool(self.gameplay_path)
