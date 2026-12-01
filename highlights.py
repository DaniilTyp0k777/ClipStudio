"""Поиск ярких моментов: громкость (RMS, librosa) + речь (faster-whisper).

Whisper получает не путь к файлу, а numpy-массив float32: аудио извлекается FFmpeg
в 16 кГц mono WAV и читается модулем wave. PyAV в цепочке не участвует, поэтому
ошибок чтения метаданных контейнера (metadata_errors) не бывает.
"""
from __future__ import annotations

import re
import subprocess
import uuid
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

import config

SAMPLE_RATE = 16000
ProgressCb = Callable[[float, str], None]

# Слова и фразы, которые обычно звучат в эмоциональных моментах стрима.
EXCITEMENT_WORDS = {
    "ru": [
        "вау", "офиген", "жесть", "капец", "охрен", "ничего себе", "смотри", "смотрите", "невероятн",
        "выиграл", "выпал", "выпало", "окуп", "занос", "легенд", "имба", "топ", "да ладно", "ура",
        "блин", "ахах", "хаха", "господи", "нифига", "пошло", "дроп", "нож", "кейс", "давай",
    ],
    "en": [
        "wow", "omg", "insane", "crazy", "no way", "let's go", "lets go", "unbelievable", "look",
        "holy", "jackpot", "won", "drop", "legendary", "what", "yes", "huge", "massive", "haha",
    ],
}


@dataclass
class Segment:
    start: float
    end: float
    text: str


@dataclass
class Highlight:
    start: float
    end: float
    score: float
    text: str

    @property
    def duration(self) -> float:
        return self.end - self.start


@dataclass
class HighlightResult:
    highlights: list[Highlight]
    segments: list[Segment]
    language: str | None
    duration: float
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Аудио: FFmpeg -> WAV -> numpy
# ---------------------------------------------------------------------------
def extract_wav(src: str, dst: Path, sr: int = SAMPLE_RATE) -> Path:
    cmd = [
        config.FFMPEG_BIN, "-hide_banner", "-loglevel", "error", "-y",
        "-i", src, "-vn", "-ac", "1", "-ar", str(sr), "-acodec", "pcm_s16le", "-f", "wav", str(dst),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, creationflags=config.SUBPROCESS_FLAGS)
    if res.returncode != 0 or not dst.exists() or dst.stat().st_size <= 44:
        raise RuntimeError(f"FFmpeg не смог извлечь звук: {res.stderr.strip()[-400:] or 'нет аудиодорожки'}")
    return dst


def read_wav_float32(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        sr, channels, width = w.getframerate(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError(f"Ожидался 16-битный WAV, получено {width * 8} бит")
    audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return np.ascontiguousarray(audio, dtype=np.float32), sr


def load_audio(src: str) -> tuple[np.ndarray, int]:
    tmp = config.TEMP_DIR / f"audio_{uuid.uuid4().hex}.wav"
    try:
        extract_wav(src, tmp)
        return read_wav_float32(tmp)
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Громкость
# ---------------------------------------------------------------------------
def energy_per_second(audio: np.ndarray, sr: int) -> np.ndarray:
    """Средний RMS за каждую секунду (librosa; без неё — тот же расчёт на numpy)."""
    hop = 512
    try:
        import librosa

        rms = librosa.feature.rms(y=audio, frame_length=2048, hop_length=hop)[0]
    except Exception:  # noqa: BLE001 — librosa не установлена или упала на numba
        n = len(audio) // hop
        frames = audio[: n * hop].reshape(n, hop) if n else np.zeros((1, hop), np.float32)
        rms = np.sqrt((frames**2).mean(axis=1))
    per_sec = max(int(round(sr / hop)), 1)
    seconds = int(np.ceil(len(rms) / per_sec))
    padded = np.zeros(seconds * per_sec, dtype=np.float32)
    padded[: len(rms)] = rms
    return padded.reshape(seconds, per_sec).mean(axis=1)


def _rank(x: np.ndarray) -> np.ndarray:
    """Перцентильный ранг 0..1: устойчив к громким выбросам и разной громкости записей."""
    if len(x) == 0 or np.allclose(x, x[0]):
        return np.zeros_like(x, dtype=np.float32)
    order = x.argsort().argsort().astype(np.float32)
    return order / (len(x) - 1)


# ---------------------------------------------------------------------------
# Речь
# ---------------------------------------------------------------------------
_MODELS: dict[tuple[str, str], object] = {}


def _load_whisper(model_size: str, device: str):
    from faster_whisper import WhisperModel

    key = (model_size, device)
    if key not in _MODELS:
        if device == "cuda":
            try:
                _MODELS[key] = WhisperModel(model_size, device="cuda", compute_type="float16")
            except Exception:  # noqa: BLE001 — нет CUDA/cuDNN: работаем на CPU
                _MODELS[key] = WhisperModel(model_size, device="cpu", compute_type="int8")
        else:
            _MODELS[key] = WhisperModel(model_size, device="cpu", compute_type="int8")
    return _MODELS[key]


def transcribe(
    audio: np.ndarray, language: str | None, model_size: str, device: str, progress: ProgressCb | None = None
) -> tuple[list[Segment], str | None]:
    model = _load_whisper(model_size, device)
    segments_iter, info = model.transcribe(
        audio,
        language=None if language in (None, "auto") else language,
        beam_size=5,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    total = float(getattr(info, "duration", 0) or len(audio) / SAMPLE_RATE)
    segments: list[Segment] = []
    for seg in segments_iter:
        text = seg.text.strip()
        if text:
            segments.append(Segment(float(seg.start), float(seg.end), text))
        if progress and total:
            progress(min(seg.end / total, 1.0), f"Распознавание речи: {seg.end:.0f} / {total:.0f} с")
    return segments, getattr(info, "language", language)


# ---------------------------------------------------------------------------
# Оценка и выбор окон
# ---------------------------------------------------------------------------
def _speech_features(segments: list[Segment], seconds: int, language: str | None) -> tuple[np.ndarray, np.ndarray]:
    words = np.zeros(seconds, dtype=np.float32)
    excite = np.zeros(seconds, dtype=np.float32)
    vocab = EXCITEMENT_WORDS.get(language or "", []) or EXCITEMENT_WORDS["ru"] + EXCITEMENT_WORDS["en"]
    for seg in segments:
        a, b = int(seg.start), min(int(np.ceil(seg.end)), seconds)
        if b <= a:
            continue
        lower = seg.text.lower()
        n_words = len(re.findall(r"\w+", lower))
        words[a:b] += n_words / (b - a)
        hits = sum(lower.count(w) for w in vocab) + lower.count("!") + 0.5 * lower.count("?")
        excite[a:b] += min(hits, 3)
    return words, excite


def score_timeline(energy: np.ndarray, segments: list[Segment], language: str | None) -> np.ndarray:
    seconds = len(energy)
    e_rank = _rank(energy)
    # Резкий рост громкости — признак реакции (крик, смех, взрыв).
    rise = np.clip(np.diff(energy, prepend=energy[:1]), 0, None)
    r_rank = _rank(rise)
    if not segments:
        return 0.75 * e_rank + 0.25 * r_rank
    words, excite = _speech_features(segments, seconds, language)
    w_norm = words / words.max() if words.max() > 0 else words
    x_norm = excite / excite.max() if excite.max() > 0 else excite
    return 0.45 * e_rank + 0.15 * r_rank + 0.25 * w_norm + 0.15 * x_norm


def _snap(value: float, points: list[float], lo: float, hi: float) -> float:
    candidates = [p for p in points if lo <= p <= hi]
    return min(candidates, key=lambda p: abs(p - value)) if candidates else value


def pick_windows(
    score: np.ndarray, duration: float, min_len: float, max_len: float, count: int, segments: list[Segment]
) -> list[Highlight]:
    if duration <= min_len:
        return [Highlight(0.0, round(duration, 2), 1.0, _text_between(segments, 0, duration))]
    lengths = sorted({int(min_len), int(round((min_len + max_len) / 2)), int(max_len)})
    cumsum = np.concatenate([[0.0], np.cumsum(score)])
    candidates: list[tuple[float, int, int]] = []
    for length in lengths:
        if length > duration:
            continue
        for start in range(0, int(duration - length) + 1):
            mean = (cumsum[start + length] - cumsum[start]) / length
            peak = float(score[start : start + length].max())
            # Небольшой бонус длинным окнам, чтобы не выбирать всегда минимальную длину.
            candidates.append((mean * 0.8 + peak * 0.2 + length / max_len * 0.03, start, length))
    candidates.sort(reverse=True)

    chosen: list[Highlight] = []
    seg_starts = [s.start for s in segments]
    seg_ends = [s.end for s in segments]
    for value, start, length in candidates:
        end = start + length
        if any(start < h.end + 2 and end > h.start - 2 for h in chosen):
            continue
        # Подгоняем границы к началу и концу фраз, чтобы не обрывать слова.
        s = _snap(float(start), seg_starts, start - 3, start + 1)
        e = _snap(float(end), seg_ends, end - 1, end + 3)
        s = max(0.0, s)
        e = min(duration, e)
        if e - s < min_len:
            e = min(duration, s + min_len)
        if e - s > max_len:
            e = s + max_len
        chosen.append(Highlight(round(s, 2), round(e, 2), round(float(value), 3), _text_between(segments, s, e)))
        if len(chosen) >= count:
            break
    return sorted(chosen, key=lambda h: h.start)


def _text_between(segments: list[Segment], start: float, end: float) -> str:
    return " ".join(s.text for s in segments if s.end > start and s.start < end).strip()


def find_highlights(
    source: str,
    language: str = "ru",
    use_whisper: bool = True,
    model_size: str = "small",
    device: str = "cpu",
    min_len: float = 15,
    max_len: float = 45,
    count: int = 5,
    progress: ProgressCb | None = None,
) -> HighlightResult:
    warnings: list[str] = []
    if progress:
        progress(0.02, "Извлечение звука (FFmpeg)…")
    try:
        audio, sr = load_audio(source)
    except Exception as e:  # noqa: BLE001
        # Без звука делим ролик равномерно: нарезка всё равно возможна.
        from media_engine import probe

        duration = probe(source).duration
        warnings.append(f"{e}. Моменты расставлены равномерно.")
        step = max(duration / max(count, 1), max_len)
        hl = []
        t = 0.0
        while t < duration and len(hl) < count:
            end = min(duration, t + max_len)
            if end - t >= min(min_len, duration):
                hl.append(Highlight(round(t, 2), round(end, 2), 0.0, ""))
            t += step
        return HighlightResult(hl, [], None, duration, warnings)

    duration = len(audio) / sr
    if progress:
        progress(0.08, "Анализ громкости (RMS)…")
    energy = energy_per_second(audio, sr)

    segments: list[Segment] = []
    detected = None if language == "auto" else language
    if use_whisper:
        try:
            if progress:
                progress(0.1, f"Загрузка модели Whisper «{model_size}»…")

            def sub(p: float, msg: str) -> None:
                if progress:
                    progress(0.1 + p * 0.85, msg)

            segments, detected = transcribe(audio, language, model_size, device, sub)
        except ImportError:
            warnings.append("faster-whisper не установлен: поиск только по громкости.")
        except Exception as e:  # noqa: BLE001
            warnings.append(f"Whisper не сработал ({type(e).__name__}: {e}); поиск только по громкости.")

    if progress:
        progress(0.97, "Выбор лучших окон…")
    score = score_timeline(energy, segments, detected)
    hl = pick_windows(score, duration, min_len, max_len, count, segments)
    if progress:
        progress(1.0, f"Найдено моментов: {len(hl)}")
    return HighlightResult(hl, segments, detected, duration, warnings)
