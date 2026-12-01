# ClipMaster Pro

Нарезка вертикальных роликов 1080×1920 под Shorts/TikTok с шаблонами Playerok и BigBalls.

## Запуск

    run.bat

или вручную:

    python -m venv .venv
    .venv\Scripts\pip install -r requirements.txt
    .venv\Scripts\python -m streamlit run app.py

Нужен FFmpeg в PATH (иначе используется бинарник из imageio-ffmpeg).

## Папки

- `banners/` — баннеры (PNG, MP4 с зелёным фоном), озвучка мидролла, стикеры
- `gameplay/` — геймплей для нижних 30 % кадра
- `uploads/` — исходники и скачанные по ссылке видео, вебки
- `output/` — готовые mp4 и .txt с заголовком, описанием и хештегами
- `fonts/` — свои шрифты .ttf/.otf для промокода
- `temp/` — временные файлы

## API для SEO

Base URL, ключ и модель задаются на шаге 6 или переменными окружения
`CLIPMASTER_API_BASE`, `CLIPMASTER_API_KEY`, `CLIPMASTER_API_MODEL`.
При ошибке API заголовки создаются офлайн, причина показывается в интерфейсе.
