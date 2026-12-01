"""ClipMaster Pro — нарезка вертикальных роликов под Shorts/TikTok с партнёрскими шаблонами."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

import config
import highlights
import media_engine
import overlays
import preview
import seo
from config import (
    ChromaSettings,
    MidrollSettings,
    OverlayPlacement,
    ProjectSettings,
    PromoSettings,
)

st.set_page_config(page_title="ClipMaster Pro", layout="wide", initial_sidebar_state="collapsed")

STEPS = ["Источник", "Язык", "Шаблон", "Слои и баннеры", "Нарезка", "SEO и рендер"]
VIDEO_TYPES = sorted(e.lstrip(".") for e in config.VIDEO_EXTS)
LAYER_TYPES = sorted(e.lstrip(".") for e in config.VIDEO_EXTS | config.IMAGE_EXTS)
IMAGE_TYPES = sorted(e.lstrip(".") for e in config.IMAGE_EXTS)
AUDIO_TYPES = sorted(e.lstrip(".") for e in config.AUDIO_EXTS | config.VIDEO_EXTS)

# ---------------------------------------------------------------------------
# Стили
# ---------------------------------------------------------------------------
st.markdown(
    """
<style>
:root {
  --cm-bg: #0E0F11; --cm-surface: #16181C; --cm-border: #262A30;
  --cm-text: #E6E7E9; --cm-muted: #8A8F98; --cm-accent: #F5A524;
  --cm-ok: #3FB978; --cm-bad: #E5484D;
}
html, body, [class*="css"], .stMarkdown, button, input, textarea, select {
  font-family: "Inter", "Segoe UI", system-ui, -apple-system, sans-serif;
}
#MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"] { display: none !important; }
[data-testid="stHeader"] { background: transparent; height: 0; }
.block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1480px; }
h1, h2, h3, h4 { letter-spacing: -0.01em; font-weight: 600; }
h3 { font-size: 1.15rem; margin-top: .2rem; }
.cm-head { display: flex; align-items: baseline; justify-content: space-between;
  border-bottom: 1px solid var(--cm-border); padding-bottom: .9rem; margin-bottom: 1.2rem; }
.cm-brand { font-size: 1.25rem; font-weight: 650; color: var(--cm-text); letter-spacing: -0.02em; }
.cm-brand span { color: var(--cm-muted); font-weight: 400; margin-left: .6rem; font-size: .9rem; }
.cm-meta { color: var(--cm-muted); font-size: .85rem; font-variant-numeric: tabular-nums; }
.cm-steps { display: grid; grid-template-columns: repeat(6, 1fr); gap: 0; margin-bottom: 1.6rem;
  border: 1px solid var(--cm-border); border-radius: 8px; overflow: hidden; }
.cm-step { padding: .7rem .9rem; border-right: 1px solid var(--cm-border); background: var(--cm-surface);
  color: var(--cm-muted); font-size: .85rem; line-height: 1.25; }
.cm-step:last-child { border-right: none; }
.cm-step b { display: block; font-family: "JetBrains Mono", Consolas, monospace; font-weight: 500;
  font-size: .75rem; margin-bottom: .15rem; color: var(--cm-muted); }
.cm-step.done { color: var(--cm-text); }
.cm-step.done b { color: var(--cm-ok); }
.cm-step.current { background: var(--cm-bg); color: var(--cm-text); box-shadow: inset 0 -2px 0 var(--cm-accent); }
.cm-step.current b { color: var(--cm-accent); }
.cm-label { color: var(--cm-muted); font-size: .78rem; text-transform: uppercase; letter-spacing: .06em;
  margin: 0 0 .4rem 0; }
.cm-kv { display: grid; grid-template-columns: max-content 1fr; gap: .25rem 1.2rem; font-size: .9rem; }
.cm-kv dt { color: var(--cm-muted); } .cm-kv dd { margin: 0; font-variant-numeric: tabular-nums; }
.cm-check { display: flex; gap: .6rem; font-size: .85rem; padding: .3rem 0; border-bottom: 1px solid var(--cm-border); }
.cm-check:last-child { border-bottom: none; }
.cm-check i { font-style: normal; font-family: Consolas, monospace; width: 1.4rem; flex: none; }
.cm-check.ok i { color: var(--cm-ok); } .cm-check.bad i { color: var(--cm-bad); }
.cm-check small { color: var(--cm-muted); display: block; }
.cm-rule { border-left: 2px solid var(--cm-accent); padding: .1rem 0 .1rem .9rem; margin: .5rem 0;
  font-size: .92rem; color: var(--cm-text); }
.cm-rule small { color: var(--cm-muted); display: block; }
.st-key-preview_panel { position: sticky; top: 1rem; }
div[data-testid="stVerticalBlockBorderWrapper"] { border-color: var(--cm-border) !important; }
.stButton button, .stDownloadButton button { border-radius: 6px; font-weight: 500; }
</style>
""",
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Состояние
# ---------------------------------------------------------------------------
DEFAULTS: dict = {
    "w_lang": "ru",
    "w_whisper_model": "small",
    "w_device": "cpu",
    "w_template": "standard",
    "w_focus_x": 0.5,
    "w_gameplay": "",
    "w_split": config.BIGBALLS_DEFAULT_SPLIT,
    "w_cam_mode": "file",
    "w_cam_path": "",
    "w_cam_synced": True,
    "w_cam_xr": (0.70, 1.0),
    "w_cam_yr": (0.62, 1.0),
    "w_audio_mix": "both",
    "w_promo_text": "LEXA + 10 FPS",
    "w_promo_font": config.default_font_name(),
    "w_promo_size": 84,
    "w_promo_color": "#FFFFFF",
    "w_promo_bg": "#111111",
    "w_promo_bg_op": 0.85,
    "w_promo_outline": "#000000",
    "w_promo_outline_w": 0,
    "w_promo_offset": 0,
    "w_bn_path": "",
    "w_bn_width": 0.9,
    "w_bn_x": 0.5,
    "w_bn_y": 0.25,
    "w_bn_chroma": False,
    "w_bn_color": "#00FF00",
    "w_bn_thr": 120.0,
    "w_bn_soft": 6.0,
    "w_mr_on": False,
    "w_mr_path": "",
    "w_mr_audio": "",
    "w_mr_dur": 0.0,
    "w_mr_pos": 0.5,
    "w_mr_width": 0.9,
    "w_mr_x": 0.5,
    "w_mr_y": 0.42,
    "w_mr_chroma": False,
    "w_mr_color": "#00FF00",
    "w_mr_thr": 120.0,
    "w_mr_soft": 6.0,
    "w_st_path": "",
    "w_st_width": 0.22,
    "w_st_x": 0.18,
    "w_st_y": 0.72,
    "w_min_len": 15,
    "w_max_len": 45,
    "w_count": 5,
    "w_use_whisper": True,
    "w_pv_t": 0.0,
    "w_pv_ui": True,
    "w_pv_midroll": False,
    "w_pv_clip": 0,
    "w_api_on": False,
    "w_api_base": config.DEFAULT_API_BASE,
    "w_api_key": config.DEFAULT_API_KEY,
    "w_api_model": config.DEFAULT_API_MODEL,
    "w_partner_note": "",
    "w_crf": 20,
    "w_preset": "veryfast",
    "w_fps": config.FPS,
}

ss = st.session_state
for _k, _v in DEFAULTS.items():
    ss.setdefault(_k, _v)
# Streamlit удаляет состояние виджетов, которых нет на экране. Переприсваивание
# сохраняет значения при переходах между шагами мастера.
for _k in list(ss.keys()):
    if isinstance(_k, str) and _k.startswith("w_"):
        ss[_k] = ss[_k]

ss.setdefault("step", 1)
ss.setdefault("max_step", 1)
ss.setdefault("source_path", None)
ss.setdefault("source_info", None)
ss.setdefault("hl_result", None)
ss.setdefault("clips_base", [])
ss.setdefault("clips_edited", None)
ss.setdefault("clips_ver", 0)
ss.setdefault("renders", [])
ss.setdefault("seo_errors", [])
ss.setdefault("api_status", None)


def hex_rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def build_settings() -> ProjectSettings:
    x1, x2 = ss.w_cam_xr
    y1, y2 = ss.w_cam_yr
    return ProjectSettings(
        source_path=ss.source_path,
        language=ss.w_lang,
        template=ss.w_template,
        crop_focus_x=ss.w_focus_x,
        gameplay_path=ss.w_gameplay or None,
        split_ratio=ss.w_split,
        webcam_mode=ss.w_cam_mode,
        webcam_path=ss.w_cam_path or None,
        webcam_synced=ss.w_cam_synced,
        webcam_crop=(x1, y1, x2, y2),
        audio_mix=ss.w_audio_mix,
        promo=PromoSettings(
            text=ss.w_promo_text,
            font=ss.w_promo_font,
            size=int(ss.w_promo_size),
            color=ss.w_promo_color,
            bg_color=ss.w_promo_bg,
            bg_opacity=float(ss.w_promo_bg_op),
            outline_color=ss.w_promo_outline,
            outline_width=int(ss.w_promo_outline_w),
            offset_y=int(ss.w_promo_offset),
        ),
        banner=OverlayPlacement(
            path=ss.w_bn_path or None,
            width_frac=ss.w_bn_width,
            center_x=ss.w_bn_x,
            center_y=ss.w_bn_y,
            chroma=ChromaSettings(ss.w_bn_chroma, hex_rgb(ss.w_bn_color), ss.w_bn_thr, ss.w_bn_soft),
        ),
        midroll=MidrollSettings(
            enabled=ss.w_mr_on and ss.w_template == "playerok",
            banner=OverlayPlacement(
                path=ss.w_mr_path or None,
                width_frac=ss.w_mr_width,
                center_x=ss.w_mr_x,
                center_y=ss.w_mr_y,
                chroma=ChromaSettings(ss.w_mr_chroma, hex_rgb(ss.w_mr_color), ss.w_mr_thr, ss.w_mr_soft),
            ),
            audio_path=ss.w_mr_audio or None,
            duration=float(ss.w_mr_dur),
            position=float(ss.w_mr_pos),
        ),
        sticker=OverlayPlacement(
            path=ss.w_st_path or None, width_frac=ss.w_st_width, center_x=ss.w_st_x, center_y=ss.w_st_y
        ),
        fps=int(ss.w_fps),
        crf=int(ss.w_crf),
        preset=ss.w_preset,
    )


def selected_clips() -> list[dict]:
    rows = ss.clips_edited if ss.clips_edited is not None else ss.clips_base
    out = []
    for r in rows:
        try:
            start, end = float(r.get("Начало", 0) or 0), float(r.get("Конец", 0) or 0)
        except (TypeError, ValueError):
            continue
        if r.get("Взять") and end - start >= 1.0:
            out.append({"start": start, "end": end, "text": r.get("Текст") or ""})
    return out


def go(step: int) -> None:
    if ss.step == 5 and ss.clips_edited is not None:
        # Фиксируем правки таблицы: при возврате на шаг 5 редактор начнёт с них.
        ss.clips_base = ss.clips_edited
        ss.clips_ver += 1
    ss.step = step
    ss.max_step = max(ss.max_step, step)


def reset_source(path: str) -> None:
    ss.source_path = path
    ss.source_info = media_engine.probe(path)
    ss.hl_result = None
    ss.clips_base = []
    ss.clips_edited = None
    ss.clips_ver += 1
    ss.renders = []
    ss.w_pv_t = min(5.0, ss.source_info.duration / 2)
    ss.w_pv_clip = 0


def fmt_time(sec: float) -> str:
    sec = max(sec, 0)
    m, s = divmod(sec, 60)
    h, m = divmod(int(m), 60)
    return f"{h}:{m:02d}:{s:04.1f}" if h else f"{m}:{s:04.1f}"


# ---------------------------------------------------------------------------
# Общие элементы
# ---------------------------------------------------------------------------
def media_picker(label: str, key: str, folder: Path, types: list[str], help_text: str | None = None) -> None:
    """Выбор файла из папки проекта + загрузка нового в эту же папку."""
    up_key = f"up_{key}"
    col_sel, col_up = st.columns([4, 1], vertical_alignment="bottom")
    with col_up:
        with st.popover("Загрузить", width="stretch"):
            up = st.file_uploader(label, type=types, key=up_key, label_visibility="collapsed")
    if up is not None and ss.get(f"saved_{up_key}") != up.file_id:
        ss[key] = media_engine.save_upload(up, folder)
        ss[f"saved_{up_key}"] = up.file_id
    exts = {f".{t}" for t in types}
    options = [""] + media_engine.list_media(folder, exts)
    if ss.get(key) and ss[key] not in options:
        if Path(ss[key]).exists():
            options.append(ss[key])
        else:
            ss[key] = ""
    with col_sel:
        st.selectbox(
            label,
            options,
            key=key,
            format_func=lambda p: "Не выбрано" if not p else Path(p).name,
            help=help_text or f"Файлы из папки {folder.name}/",
        )


def placement_controls(prefix: str, with_chroma: bool = True) -> None:
    c1, c2, c3 = st.columns(3)
    c1.slider("Ширина, доля кадра", 0.10, 1.0, step=0.01, key=f"w_{prefix}_width")
    c2.slider("Центр по горизонтали", 0.0, 1.0, step=0.01, key=f"w_{prefix}_x")
    c3.slider("Центр по вертикали", 0.0, 1.0, step=0.01, key=f"w_{prefix}_y")
    if with_chroma:
        c1, c2, c3, c4 = st.columns([1.2, 0.8, 1, 1], vertical_alignment="bottom")
        c1.toggle("Хромакей", key=f"w_{prefix}_chroma", help="Убрать однотонный фон (обычно зелёный) у видео-баннера.")
        on = ss[f"w_{prefix}_chroma"]
        c2.color_picker("Цвет фона", key=f"w_{prefix}_color", disabled=not on)
        c3.slider("Порог", 10.0, 250.0, step=5.0, key=f"w_{prefix}_thr", disabled=not on)
        c4.slider("Жёсткость края", 1.0, 20.0, step=0.5, key=f"w_{prefix}_soft", disabled=not on)


def checklist(items: list[tuple[str, bool, str]]) -> None:
    html = "".join(
        f'<div class="cm-check {"ok" if ok else "bad"}"><i>{"OK" if ok else "—"}</i>'
        f"<div>{name}<small>{detail}</small></div></div>"
        for name, ok, detail in items
    )
    st.markdown(html, unsafe_allow_html=True)


def rule_checks(s: ProjectSettings) -> list[tuple[str, bool, str]]:
    """Проверки, без которых рендер по шаблону запрещён."""
    items: list[tuple[str, bool, str]] = []
    if s.template == "playerok":
        aspect = overlays.media_aspect(s.banner.path) if s.banner.path else None
        if aspect is None:
            items.append(("Стандартный баннер", False, "баннер Playerok обязателен (видео или PNG)"))
        else:
            items += [(c.name, c.ok, c.detail) for c in overlays.check_banner_rules(s.banner, aspect)]
        if s.midroll.enabled:
            has_visual = bool(s.midroll.banner.path) and overlays.media_aspect(s.midroll.banner.path) is not None
            items.append(("Баннер мидролла", has_visual, "файл выбран" if has_visual else "выберите видео или PNG"))
            voice = s.midroll.audio_path or (s.midroll.banner.path and not overlays.is_image(s.midroll.banner.path))
            items.append(("Озвучка мидролла", bool(voice), "отдельный файл или звук видео-баннера" if voice else "нужен звук"))
    elif s.template == "bigballs":
        items.append(("Промокод", bool(s.promo.text.strip()), s.promo.text.strip() or "введите текст промокода"))
        cam_ok = s.webcam_mode == "crop" or bool(s.webcam_path)
        items.append(("Вебка стримера", cam_ok, "область исходника" if s.webcam_mode == "crop" else (Path(s.webcam_path).name if s.webcam_path else "выберите файл вебки")))
        top = int(s.split_ratio * 100)
        items.append(("Разметка 9:16", True, f"сайт {top} % сверху, вебка {100 - top} % снизу"))
    return items


def fit_banner_cb() -> None:
    aspect = overlays.media_aspect(ss.w_bn_path)
    if aspect is None:
        return
    current = OverlayPlacement(ss.w_bn_path, ss.w_bn_width, ss.w_bn_x, ss.w_bn_y)
    fitted = overlays.fit_banner_to_rules(current, aspect)
    ss.w_bn_width = round(fitted.width_frac, 3)
    ss.w_bn_x = round(fitted.center_x, 3)
    ss.w_bn_y = round(fitted.center_y, 3)


def preview_clip_cb() -> None:
    clips = selected_clips()
    if clips and 0 <= ss.w_pv_clip < len(clips):
        ss.w_pv_t = round(clips[ss.w_pv_clip]["start"] + 1.0, 1)


# ---------------------------------------------------------------------------
# Шаги
# ---------------------------------------------------------------------------
def step_source() -> None:
    st.markdown("### Источник видео")
    tab_url, tab_file, tab_dir = st.tabs(["Ссылка", "Файл с компьютера", "Папка uploads"])
    with tab_url:
        url = st.text_input("Ссылка на видео", placeholder="https://www.youtube.com/watch?v=…, Twitch VOD, VK Видео")
        if st.button("Скачать", type="primary", disabled=not url.strip()):
            bar = st.progress(0.0, "Подготовка…")
            try:
                path = media_engine.download_url(url.strip(), lambda p, m: bar.progress(p, m))
                reset_source(path)
                bar.progress(1.0, "Готово")
            except Exception as e:  # noqa: BLE001
                bar.empty()
                st.error(f"Не удалось скачать видео: {e}")
    with tab_file:
        up = st.file_uploader("Видео", type=VIDEO_TYPES, key="up_source")
        if up is not None and ss.get("saved_up_source") != up.file_id:
            with st.spinner("Сохранение файла…"):
                path = media_engine.save_upload(up, config.UPLOADS_DIR)
            ss.saved_up_source = up.file_id
            try:
                reset_source(path)
            except Exception as e:  # noqa: BLE001
                st.error(f"Файл не читается как видео: {e}")
    with tab_dir:
        files = media_engine.list_media(config.UPLOADS_DIR, config.VIDEO_EXTS)
        if not files:
            st.caption(f"Папка пуста: {config.UPLOADS_DIR}")
        else:
            choice = st.selectbox("Файл", files, format_func=lambda p: Path(p).name, key="dir_choice")
            if st.button("Использовать этот файл"):
                try:
                    reset_source(choice)
                except Exception as e:  # noqa: BLE001
                    st.error(f"Файл не читается как видео: {e}")

    info = ss.source_info
    if ss.source_path and info:
        with st.container(border=True):
            st.markdown('<p class="cm-label">Выбранный файл</p>', unsafe_allow_html=True)
            st.markdown(
                f"""<dl class="cm-kv">
<dt>Файл</dt><dd>{Path(ss.source_path).name}</dd>
<dt>Длительность</dt><dd>{fmt_time(info.duration)}</dd>
<dt>Разрешение</dt><dd>{info.width}×{info.height}, {info.fps:.2f} к/с</dd>
<dt>Звук</dt><dd>{"есть" if info.has_audio else "нет — поиск моментов по звуку недоступен"}</dd>
</dl>""",
                unsafe_allow_html=True,
            )


def step_language() -> None:
    st.markdown("### Язык")
    st.radio(
        "Язык речи в видео",
        list(config.LANGUAGES),
        format_func=config.LANGUAGES.get,
        key="w_lang",
        horizontal=True,
        help="Используется для распознавания речи (Whisper) и для языка заголовков.",
    )
    c1, c2 = st.columns(2)
    c1.selectbox(
        "Модель Whisper",
        config.WHISPER_MODELS,
        key="w_whisper_model",
        help="tiny/base — быстро, small — баланс, medium/large-v3 — точнее, но медленно. Скачивается при первом запуске.",
    )
    c2.radio(
        "Вычисления",
        ["cpu", "cuda"],
        format_func={"cpu": "Процессор", "cuda": "Видеокарта NVIDIA (CUDA)"}.get,
        key="w_device",
        help="Если CUDA недоступна, распознавание автоматически пойдёт на процессоре.",
    )


TEMPLATE_RULES = {
    "standard": [
        ("Кадр 9:16, 1080×1920", "Видео заполняет весь кадр; с геймплеем — 70 % сверху, геймплей 30 % снизу."),
        ("Баннер и стикер по желанию", "Любое положение и размер."),
    ],
    "playerok": [
        ("Стандартный баннер циклично поверх видео", "Не менее 1/6 площади кадра и вне зон интерфейса площадки."),
        ("Мидролл с озвучкой — ролик до 20 с", "Любой момент, кроме последних 3 секунд."),
        ("Мидролл с озвучкой — ролик от 20 с", "Начало мидролла между 10-й и 20-й секундой."),
        ("Пауза на время мидролла", "Кадр основного видео замирает, звук выключается, звучит озвучка баннера; затем видео продолжается."),
    ],
    "bigballs": [
        ("Экран делится по вертикали", "Сверху ~60 % — запись сайта (кейсы), снизу ~40 % — вебка стримера."),
        ("Промокод всегда на экране", "По центру, на стыке сайта и вебки, весь ролик. Цвет и шрифт настраиваются."),
        ("Строго 9:16", "Итог 1080×1920."),
    ],
}


def step_template() -> None:
    st.markdown("### Партнёрский шаблон")
    st.radio(
        "Шаблон",
        list(config.TEMPLATES),
        format_func=config.TEMPLATES.get,
        captions=["Без партнёрских правил", "Баннер 1/6 экрана и мидролл с паузой", "Сайт + вебка, промокод по центру"],
        key="w_template",
        horizontal=True,
        label_visibility="collapsed",
    )
    with st.container(border=True):
        st.markdown(f'<p class="cm-label">Правила: {config.TEMPLATES[ss.w_template]}</p>', unsafe_allow_html=True)
        for title, detail in TEMPLATE_RULES[ss.w_template]:
            st.markdown(f'<div class="cm-rule">{title}<small>{detail}</small></div>', unsafe_allow_html=True)


def step_layers() -> None:
    st.markdown("### Слои и баннеры")
    template = ss.w_template

    with st.container(border=True):
        st.markdown('<p class="cm-label">Разметка кадра</p>', unsafe_allow_html=True)
        if template == "bigballs":
            st.slider("Доля сайта сверху", 0.50, 0.70, step=0.01, key="w_split", help="По правилам — около 60 %.")
            st.radio(
                "Вебка стримера",
                ["file", "crop"],
                format_func={"file": "Отдельный файл", "crop": "Область основного видео"}.get,
                key="w_cam_mode",
                horizontal=True,
            )
            if ss.w_cam_mode == "file":
                media_picker("Видео вебки", "w_cam_path", config.UPLOADS_DIR, VIDEO_TYPES)
                c1, c2 = st.columns(2)
                c1.toggle("Синхронно с основным видео", key="w_cam_synced", help="Вебка записана одновременно с сайтом и начинается в тот же момент.")
                c2.radio(
                    "Звук",
                    ["both", "main", "webcam"],
                    format_func={"both": "Оба", "main": "Только сайт", "webcam": "Только вебка"}.get,
                    key="w_audio_mix",
                    horizontal=True,
                )
            else:
                c1, c2 = st.columns(2)
                c1.slider("Область вебки по горизонтали", 0.0, 1.0, step=0.01, key="w_cam_xr")
                c2.slider("Область вебки по вертикали", 0.0, 1.0, step=0.01, key="w_cam_yr")
            st.slider("Кадрирование сайта по горизонтали", 0.0, 1.0, step=0.01, key="w_focus_x")
        else:
            media_picker(
                "Геймплей снизу",
                "w_gameplay",
                config.GAMEPLAY_DIR,
                VIDEO_TYPES,
                "Без геймплея видео занимает весь кадр. С геймплеем — 70 % сверху, геймплей 30 % снизу.",
            )
            st.slider("Кадрирование видео по горизонтали", 0.0, 1.0, step=0.01, key="w_focus_x", help="0 — левый край, 1 — правый.")

    if template == "bigballs":
        with st.container(border=True):
            st.markdown('<p class="cm-label">Промокод</p>', unsafe_allow_html=True)
            fonts = list(config.available_fonts())
            if ss.w_promo_font not in fonts and fonts:
                ss.w_promo_font = fonts[0]
            c1, c2 = st.columns([2, 1])
            c1.text_input("Текст", key="w_promo_text")
            c2.selectbox("Шрифт", fonts, key="w_promo_font", help="Свои .ttf/.otf кладите в папку fonts/")
            c1, c2, c3, c4 = st.columns(4)
            c1.slider("Размер", 32, 180, step=2, key="w_promo_size")
            c2.color_picker("Цвет текста", key="w_promo_color")
            c3.color_picker("Цвет плашки", key="w_promo_bg")
            c4.slider("Плотность плашки", 0.0, 1.0, step=0.05, key="w_promo_bg_op")
            c1, c2, c3 = st.columns(3)
            c1.color_picker("Цвет обводки", key="w_promo_outline")
            c2.slider("Обводка, px", 0, 12, key="w_promo_outline_w")
            c3.slider("Смещение от стыка, px", -200, 200, step=2, key="w_promo_offset")

    with st.container(border=True):
        title = "Стандартный баннер Playerok" if template == "playerok" else "Баннер"
        st.markdown(f'<p class="cm-label">{title}</p>', unsafe_allow_html=True)
        media_picker("Файл баннера (видео или PNG)", "w_bn_path", config.BANNERS_DIR, LAYER_TYPES)
        if ss.w_bn_path:
            placement_controls("bn")
            if template == "playerok":
                st.button(
                    "Подогнать под правила Playerok",
                    on_click=fit_banner_cb,
                    help="Размер не меньше 1/6 кадра, положение вне зон интерфейса.",
                )

    if template == "playerok":
        with st.container(border=True):
            st.markdown('<p class="cm-label">Мидролл с озвучкой</p>', unsafe_allow_html=True)
            st.toggle("Добавить мидролл", key="w_mr_on")
            if ss.w_mr_on:
                media_picker("Баннер мидролла (видео или PNG)", "w_mr_path", config.BANNERS_DIR, LAYER_TYPES)
                media_picker(
                    "Озвучка (необязательно)",
                    "w_mr_audio",
                    config.BANNERS_DIR,
                    AUDIO_TYPES,
                    "Если не выбрана — берётся звук видео-баннера.",
                )
                c1, c2 = st.columns(2)
                c1.number_input(
                    "Длительность, с (0 — по озвучке)", min_value=0.0, max_value=15.0, step=0.5, key="w_mr_dur"
                )
                c2.slider(
                    "Момент внутри окна правил",
                    0.0,
                    1.0,
                    step=0.05,
                    key="w_mr_pos",
                    help="0 — начало допустимого окна, 1 — конец. Окно: до 20 с — весь ролик без последних 3 с; от 20 с — 10–20 с.",
                )
                placement_controls("mr")

    with st.container(border=True):
        st.markdown('<p class="cm-label">Стикер</p>', unsafe_allow_html=True)
        media_picker("PNG-стикер", "w_st_path", config.BANNERS_DIR, IMAGE_TYPES)
        if ss.w_st_path:
            placement_controls("st", with_chroma=False)


def step_cut() -> None:
    st.markdown("### Нарезка")
    info = ss.source_info
    with st.container(border=True):
        st.markdown('<p class="cm-label">Поиск моментов</p>', unsafe_allow_html=True)
        c1, c2, c3 = st.columns(3)
        c1.number_input("Мин. длина, с", 5, 180, step=1, key="w_min_len")
        c2.number_input("Макс. длина, с", 5, 180, step=1, key="w_max_len")
        c3.number_input("Количество клипов", 1, 30, step=1, key="w_count")
        st.toggle("Учитывать речь (Whisper)", key="w_use_whisper", help="Без Whisper моменты ищутся только по громкости — быстрее.")
        if ss.w_min_len > ss.w_max_len:
            st.warning("Минимальная длина больше максимальной.")
        if st.button("Найти моменты", type="primary", disabled=not info or ss.w_min_len > ss.w_max_len):
            bar = st.progress(0.0, "Старт…")
            try:
                res = highlights.find_highlights(
                    ss.source_path,
                    language=ss.w_lang,
                    use_whisper=ss.w_use_whisper,
                    model_size=ss.w_whisper_model,
                    device=ss.w_device,
                    min_len=float(ss.w_min_len),
                    max_len=float(ss.w_max_len),
                    count=int(ss.w_count),
                    progress=lambda p, m: bar.progress(min(max(p, 0.0), 1.0), m),
                )
                ss.hl_result = res
                ss.clips_base = [
                    {"Взять": True, "Начало": h.start, "Конец": h.end, "Оценка": h.score, "Текст": h.text}
                    for h in res.highlights
                ]
                ss.clips_edited = None
                ss.clips_ver += 1
                ss.w_pv_clip = 0
                if res.highlights:
                    ss.w_pv_t = round(res.highlights[0].start + 1.0, 1)
                bar.empty()
            except Exception as e:  # noqa: BLE001
                bar.empty()
                st.error(f"Поиск моментов не удался: {type(e).__name__}: {e}")
        if ss.hl_result:
            for w in ss.hl_result.warnings:
                st.warning(w)
            if ss.hl_result.language:
                st.caption(f"Язык речи: {ss.hl_result.language}. Фраз распознано: {len(ss.hl_result.segments)}.")

    with st.container(border=True):
        st.markdown('<p class="cm-label">Клипы</p>', unsafe_allow_html=True)
        st.caption("Можно править границы, снимать отметку и добавлять строки вручную.")
        base = pd.DataFrame(ss.clips_base or [], columns=["Взять", "Начало", "Конец", "Оценка", "Текст"])
        max_t = float(info.duration) if info else None
        edited = st.data_editor(
            base,
            key=f"clips_editor_{ss.clips_ver}",
            num_rows="dynamic",
            width="stretch",
            hide_index=True,
            column_config={
                "Взять": st.column_config.CheckboxColumn("Взять", default=True, width="small"),
                "Начало": st.column_config.NumberColumn("Начало, с", min_value=0.0, max_value=max_t, step=0.1, format="%.1f"),
                "Конец": st.column_config.NumberColumn("Конец, с", min_value=0.0, max_value=max_t, step=0.1, format="%.1f"),
                "Оценка": st.column_config.ProgressColumn("Оценка", min_value=0.0, max_value=1.0, format="%.2f"),
                "Текст": st.column_config.TextColumn("Речь", width="large"),
            },
            disabled=["Оценка"],
        )
        ss.clips_edited = edited.fillna({"Взять": False, "Текст": ""}).to_dict("records")

        clips = selected_clips()
        if clips:
            s = build_settings()
            rows = []
            for i, c in enumerate(clips, 1):
                d = c["end"] - c["start"]
                note = ""
                if s.template == "playerok" and s.midroll.enabled:
                    t = media_engine.midroll_time(d, s.midroll.position)
                    note = f"{t:.1f} с" if t is not None else "нет места (ролик ≤ 3 с)"
                rows.append(
                    {"№": i, "Отрезок": f"{fmt_time(c['start'])} – {fmt_time(c['end'])}", "Длина, с": round(d, 1), "Мидролл": note}
                )
            cols = ["№", "Отрезок", "Длина, с"] + (["Мидролл"] if s.template == "playerok" and s.midroll.enabled else [])
            st.dataframe(pd.DataFrame(rows)[cols], hide_index=True, width="stretch")


def step_seo_render() -> None:
    st.markdown("### SEO и рендер")
    s = build_settings()
    clips = selected_clips()

    with st.container(border=True):
        st.markdown('<p class="cm-label">API для заголовков</p>', unsafe_allow_html=True)
        st.toggle("Генерировать через API", key="w_api_on", help="Выключено — заголовки создаются офлайн по расшифровке.")
        if ss.w_api_on:
            c1, c2 = st.columns(2)
            c1.text_input("Base URL", key="w_api_base", placeholder="https://api.samp.team/v1")
            c2.text_input("API Key", key="w_api_key", type="password")
            c1, c2 = st.columns([2, 1], vertical_alignment="bottom")
            c1.selectbox(
                "Модель",
                config.API_MODEL_SUGGESTIONS,
                key="w_api_model",
                accept_new_options=True,
                help="Можно ввести любое название модели, которое поддерживает сервер.",
            )
            if c2.button("Проверить подключение", width="stretch"):
                with st.spinner("Запрос к API…"):
                    ss.api_status = seo.test_connection(api_settings())
            if ss.api_status:
                ok, msg = ss.api_status
                (st.success if ok else st.error)(msg)
        st.text_input(
            "Упоминание партнёра в описании",
            key="w_partner_note",
            placeholder="Например: Игровые предметы — ссылка в профиле",
        )

    with st.container(border=True):
        st.markdown('<p class="cm-label">Заголовки и описания</p>', unsafe_allow_html=True)
        if st.button("Сгенерировать SEO", disabled=not clips):
            ss.seo_errors = []
            bar = st.progress(0.0, "Генерация…")
            api = api_settings()
            for i, c in enumerate(clips):
                ctx = seo.SeoContext(
                    transcript=c["text"],
                    language="en" if ss.w_lang == "en" or (ss.hl_result and ss.hl_result.language == "en") else "ru",
                    template=s.template,
                    promo_text=s.promo.text if s.template == "bigballs" else "",
                    partner_note=ss.w_partner_note.strip(),
                    clip_index=i + 1,
                )
                res = seo.generate(ctx, api)
                if res.error and res.error not in ss.seo_errors:
                    ss.seo_errors.append(res.error)
                ss[f"w_seo_title_{i}"] = res.title
                ss[f"w_seo_desc_{i}"] = res.description
                ss[f"w_seo_tags_{i}"] = " ".join(res.hashtags)
                ss[f"seo_alts_{i}"] = res.alternatives
                ss[f"seo_src_{i}"] = res.source
                bar.progress((i + 1) / len(clips), f"Клип {i + 1} из {len(clips)}")
            bar.empty()
        for err in ss.seo_errors:
            st.error(f"API недоступен, использована офлайн-генерация. {err}")
        for i, c in enumerate(clips):
            ss.setdefault(f"w_seo_title_{i}", "")
            ss.setdefault(f"w_seo_desc_{i}", "")
            ss.setdefault(f"w_seo_tags_{i}", "")
            src = ss.get(f"seo_src_{i}")
            label = f"Клип {i + 1} · {fmt_time(c['start'])} – {fmt_time(c['end'])}"
            if src:
                label += " · API" if src == "api" else " · офлайн"
            with st.expander(label, expanded=i == 0):
                st.text_input("Заголовок", key=f"w_seo_title_{i}")
                alts = ss.get(f"seo_alts_{i}") or []
                if alts:
                    st.caption("Варианты: " + " / ".join(alts))
                st.text_area("Описание", key=f"w_seo_desc_{i}", height=90)
                st.text_input("Хештеги", key=f"w_seo_tags_{i}")

    with st.container(border=True):
        st.markdown('<p class="cm-label">Рендер</p>', unsafe_allow_html=True)
        c1, c2, c3 = st.columns(3)
        c1.select_slider("Качество (CRF)", options=list(range(16, 29)), key="w_crf", help="Меньше — лучше качество и больше файл.")
        c2.selectbox("Скорость кодирования", ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"], key="w_preset")
        c3.selectbox("Кадров в секунду", [24, 25, 30, 50, 60], key="w_fps")

        checks = rule_checks(s)
        if checks:
            checklist(checks)
        blocked = [n for n, ok, _ in checks if not ok]
        if blocked:
            st.error("Рендер заблокирован правилами шаблона: " + ", ".join(blocked) + ". Исправьте на шаге 4.")
        if st.button("Рендер", type="primary", disabled=bool(blocked) or not clips or not s.source_path):
            ss.renders = []
            stem = media_engine.safe_name(Path(s.source_path).stem)[:40]
            for i, c in enumerate(clips):
                bar = st.progress(0.0, f"Клип {i + 1} из {len(clips)}")
                spec = media_engine.ClipSpec(c["start"], c["end"], f"{stem}_{s.template}_{i + 1:02d}")
                try:
                    res = media_engine.render_clip(
                        s, spec, lambda p, m, i=i: bar.progress(min(max(p, 0.0), 1.0), f"Клип {i + 1}: {m}")
                    )
                    title = ss.get(f"w_seo_title_{i}", "")
                    desc = ss.get(f"w_seo_desc_{i}", "")
                    tags = ss.get(f"w_seo_tags_{i}", "")
                    if title or desc or tags:
                        Path(res.path).with_suffix(".txt").write_text(f"{title}\n\n{desc}\n\n{tags}\n", encoding="utf-8")
                    ss.renders.append({"ok": True, "path": res.path, "title": title, "warnings": res.warnings,
                                       "midroll": res.midroll_at, "duration": res.duration})
                except Exception as e:  # noqa: BLE001
                    ss.renders.append({"ok": False, "error": f"{type(e).__name__}: {e}", "title": spec.name})
                bar.empty()

    for i, r in enumerate(ss.renders):
        with st.container(border=True):
            if not r["ok"]:
                st.error(f"Клип {i + 1} не собран: {r['error']}")
                continue
            c1, c2 = st.columns([1, 1.4])
            with c1:
                st.video(r["path"])
            with c2:
                st.markdown(f"**{r['title'] or Path(r['path']).stem}**")
                meta = f"{r['duration']:.1f} с · {Path(r['path']).name}"
                if r["midroll"] is not None:
                    meta += f" · мидролл с {r['midroll']:.1f} с"
                st.caption(meta)
                for w in r["warnings"]:
                    st.warning(w)
                with open(r["path"], "rb") as f:
                    st.download_button("Скачать mp4", f, file_name=Path(r["path"]).name, mime="video/mp4", key=f"dl_{i}")
                st.caption(f"Папка: {config.OUTPUT_DIR}")


def api_settings() -> seo.ApiSettings:
    return seo.ApiSettings(
        enabled=bool(ss.w_api_on),
        base_url=ss.w_api_base,
        api_key=ss.w_api_key,
        model=ss.w_api_model or config.DEFAULT_API_MODEL,
    )


# ---------------------------------------------------------------------------
# Превью
# ---------------------------------------------------------------------------
def preview_panel() -> None:
    s = build_settings()
    info = ss.source_info
    with st.container(key="preview_panel"):
        st.markdown('<p class="cm-label">Превью 9:16 · 1080×1920</p>', unsafe_allow_html=True)
        midroll_available = s.template == "playerok" and s.midroll.enabled
        img = preview.render_preview(
            s, float(ss.w_pv_t), show_ui=ss.w_pv_ui, midroll_mode=midroll_available and ss.w_pv_midroll
        )
        st.image(img, width=config.PREVIEW_W)

        if info:
            ss.w_pv_t = min(float(ss.w_pv_t), float(info.duration))
            st.slider("Кадр, с", 0.0, max(float(info.duration), 0.1), step=0.5, key="w_pv_t")
        c1, c2 = st.columns(2)
        c1.toggle("Интерфейс площадки", key="w_pv_ui")
        c2.toggle("Момент мидролла", key="w_pv_midroll", disabled=not midroll_available)

        clips = selected_clips()
        if clips:
            if ss.w_pv_clip >= len(clips):
                ss.w_pv_clip = 0
            st.selectbox(
                "Клип",
                list(range(len(clips))),
                format_func=lambda i: f"{i + 1}: {fmt_time(clips[i]['start'])} – {fmt_time(clips[i]['end'])}",
                key="w_pv_clip",
                on_change=preview_clip_cb,
            )
            if midroll_available:
                c = clips[ss.w_pv_clip]
                d = c["end"] - c["start"]
                at = media_engine.midroll_time(d, s.midroll.position)
                md = media_engine.midroll_duration(s)
                st.image(preview.render_timeline(d, at, md, media_engine.midroll_window(d)), width=config.PREVIEW_W)

        checks = rule_checks(s)
        if checks:
            checklist(checks)


# ---------------------------------------------------------------------------
# Каркас
# ---------------------------------------------------------------------------
source_label = Path(ss.source_path).name if ss.source_path else "файл не выбран"
st.markdown(
    f'<div class="cm-head"><div class="cm-brand">ClipMaster Pro<span>Shorts · TikTok · 9:16</span></div>'
    f'<div class="cm-meta">{source_label} · шаблон {config.TEMPLATES[ss.w_template]}</div></div>',
    unsafe_allow_html=True,
)
steps_html = "".join(
    f'<div class="cm-step {"current" if i == ss.step else "done" if i < ss.step else ""}"><b>{i:02d}</b>{name}</div>'
    for i, name in enumerate(STEPS, 1)
)
st.markdown(f'<div class="cm-steps">{steps_html}</div>', unsafe_allow_html=True)

left, right = st.columns([1.55, 1], gap="large")
with left:
    [step_source, step_language, step_template, step_layers, step_cut, step_seo_render][ss.step - 1]()

    st.divider()
    can_next, reason = True, ""
    if ss.step == 1 and not ss.source_path:
        can_next, reason = False, "Выберите видео, чтобы продолжить."
    if ss.step == 5 and not selected_clips():
        can_next, reason = False, "Отметьте хотя бы один клип."
    nav_back, nav_info, nav_next = st.columns([1, 2, 1], vertical_alignment="center")
    if ss.step > 1:
        nav_back.button("Назад", on_click=go, args=(ss.step - 1,), width="stretch")
    if reason:
        nav_info.caption(reason)
    if ss.step < len(STEPS):
        nav_next.button("Далее", type="primary", on_click=go, args=(ss.step + 1,), disabled=not can_next, width="stretch")

with right:
    preview_panel()
