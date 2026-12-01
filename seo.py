"""Заголовки, описания и хештеги: OpenAI-совместимый API с кастомным Base URL и офлайн-генерация."""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field

import config


@dataclass
class ApiSettings:
    enabled: bool = False
    base_url: str = config.DEFAULT_API_BASE
    api_key: str = config.DEFAULT_API_KEY
    model: str = config.DEFAULT_API_MODEL
    timeout: float = 45.0


@dataclass
class SeoResult:
    title: str
    description: str
    hashtags: list[str]
    source: str  # "api" | "offline"
    error: str | None = None
    alternatives: list[str] = field(default_factory=list)


@dataclass
class SeoContext:
    transcript: str
    language: str  # ru | en
    template: str  # standard | playerok | bigballs
    promo_text: str = ""
    partner_note: str = ""
    clip_index: int = 1


# ---------------------------------------------------------------------------
# Понятные сообщения об ошибках API
# ---------------------------------------------------------------------------
def _server_message(err) -> str:
    body = getattr(err, "body", None)
    if isinstance(body, dict):
        inner = body.get("error", body)
        if isinstance(inner, dict):
            msg = inner.get("message") or inner.get("detail") or inner.get("msg")
            if msg:
                return str(msg)
        elif isinstance(inner, str):
            return inner
        if body.get("detail"):
            return str(body["detail"])
    response = getattr(err, "response", None)
    if response is not None:
        try:
            return response.text[:300]
        except Exception:  # noqa: BLE001
            pass
    return str(err)[:300]


def explain_error(err: Exception) -> str:
    import openai

    msg = _server_message(err)
    if isinstance(err, openai.AuthenticationError):
        return f"Ключ API не принят (401). Проверьте API Key. Ответ сервера: {msg}"
    if isinstance(err, openai.PermissionDeniedError):
        return (
            "Доступ запрещён (403). Скорее всего, для этой модели или сервера нужна активная подписка "
            f"или ключ без нужных прав. Ответ сервера: {msg}"
        )
    if isinstance(err, openai.NotFoundError):
        return f"Не найдено (404): проверьте Base URL (обычно оканчивается на /v1) и название модели. Ответ: {msg}"
    if isinstance(err, openai.RateLimitError):
        return f"Превышен лимит запросов или закончился баланс (429). Ответ сервера: {msg}"
    if isinstance(err, openai.BadRequestError):
        return f"Сервер отклонил запрос (400). Ответ: {msg}"
    if isinstance(err, openai.APITimeoutError):
        return "Сервер не ответил вовремя (таймаут). Попробуйте позже или другую модель."
    if isinstance(err, openai.APIConnectionError):
        url = getattr(getattr(err, "request", None), "url", "")
        return f"Нет соединения с сервером {url}: проверьте Base URL и интернет."
    if isinstance(err, openai.APIStatusError):
        return f"Ошибка сервера ({err.status_code}): {msg}"
    return f"{type(err).__name__}: {msg}"


def _client(api: ApiSettings):
    from openai import OpenAI

    return OpenAI(
        base_url=api.base_url.strip().rstrip("/") or None,
        api_key=api.api_key.strip() or "no-key",
        timeout=api.timeout,
        max_retries=1,
    )


def test_connection(api: ApiSettings) -> tuple[bool, str]:
    """Короткий запрос к модели. Возвращает (успех, сообщение для интерфейса)."""
    try:
        resp = _client(api).chat.completions.create(
            model=api.model.strip(),
            messages=[{"role": "user", "content": "Ответь одним словом: ок"}],
            max_tokens=16,
        )
        answer = _strip_think(resp.choices[0].message.content or "").strip()
        return True, f"Подключение работает. Модель {api.model} ответила: «{answer[:60]}»"
    except Exception as e:  # noqa: BLE001
        return False, explain_error(e)


# ---------------------------------------------------------------------------
# Генерация через API
# ---------------------------------------------------------------------------
_TEMPLATE_HINTS = {
    "standard": "",
    "playerok": "Ролик — партнёрская интеграция Playerok (маркетплейс игровых предметов и аккаунтов). "
    "Упомяни Playerok естественно, без обещаний выгоды.",
    "bigballs": "Ролик — открытие кейсов на сайте BigBalls со стрима. Промокод должен быть в описании.",
}


def _prompt(ctx: SeoContext) -> list[dict]:
    lang = "русском" if ctx.language != "en" else "английском"
    rules = [
        f"Пиши на {lang} языке.",
        "Заголовок до 70 символов, цепляет с первых слов, без кликбейта-лжи, без кавычек, максимум одно эмодзи.",
        "Описание 1–3 предложения, до 300 символов.",
        "5–8 хештегов, первым #shorts, без пробелов внутри.",
        "Дай ещё 2 альтернативных заголовка.",
        'Ответ — только JSON: {"title": "...", "description": "...", "hashtags": ["#..."], "alternatives": ["...", "..."]}',
    ]
    hint = _TEMPLATE_HINTS.get(ctx.template, "")
    if ctx.promo_text:
        hint += f" Промокод: {ctx.promo_text}."
    if ctx.partner_note:
        hint += f" Обязательно добавь в конец описания: {ctx.partner_note}"
    transcript = ctx.transcript.strip()[:3000] or "(речи нет, ролик без слов — опирайся на тематику шаблона)"
    return [
        {"role": "system", "content": "Ты SEO-редактор коротких вертикальных видео для YouTube Shorts и TikTok. " + " ".join(rules)},
        {"role": "user", "content": f"{hint}\n\nРасшифровка фрагмента:\n{transcript}"},
    ]


def _strip_think(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S | re.I)


def _parse_json(text: str) -> dict:
    text = _strip_think(text).strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    match = re.search(r"\{.*\}", text, flags=re.S)
    if not match:
        raise ValueError("модель вернула ответ не в формате JSON")
    return json.loads(match.group(0))


def _normalize_tags(tags) -> list[str]:
    if isinstance(tags, str):
        tags = re.split(r"[\s,]+", tags)
    out: list[str] = []
    for t in tags or []:
        t = re.sub(r"[^\w#]", "", str(t).strip())
        if not t:
            continue
        t = t if t.startswith("#") else f"#{t}"
        if t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out


def generate_api(ctx: SeoContext, api: ApiSettings) -> SeoResult:
    resp = _client(api).chat.completions.create(
        model=api.model.strip(), messages=_prompt(ctx), temperature=0.8, max_tokens=800
    )
    data = _parse_json(resp.choices[0].message.content or "")
    title = str(data.get("title", "")).strip().strip('"«»')
    if not title:
        raise ValueError("в ответе нет заголовка")
    description = str(data.get("description", "")).strip()
    if ctx.promo_text and ctx.promo_text.lower() not in description.lower():
        description = f"{description}\nПромокод: {ctx.promo_text}".strip()
    if ctx.partner_note and ctx.partner_note not in description:
        description = f"{description}\n{ctx.partner_note}".strip()
    tags = _normalize_tags(data.get("hashtags")) or offline_hashtags(ctx, [])
    alts = [str(a).strip() for a in data.get("alternatives", []) if str(a).strip()]
    return SeoResult(title[:100], description, tags[:10], "api", alternatives=alts[:3])


# ---------------------------------------------------------------------------
# Офлайн-генерация
# ---------------------------------------------------------------------------
_STOP_RU = set(
    "и в во не что он на я с со как а то все она так его но да ты к у же вы за бы по только ее мне было вот от меня "
    "еще нет о из ему теперь когда даже ну вдруг ли если уже или ни быть был него до вас нибудь опять уж вам ведь там "
    "потом себя ничего ей может они тут где есть надо ней для мы тебя их чем была сам чтоб без будто чего раз тоже "
    "себе под будет ж тогда кто этот того потому этого какой совсем ним здесь этом один почти мой тем чтобы нее сейчас "
    "были куда зачем всех никогда можно при наконец два об другой хоть после над больше тот через эти нас про всего "
    "них какая много разве три эту моя впрочем хорошо свою этой перед иногда лучше чуть том нельзя такой им более "
    "всегда конечно всю между это просто вообще короче типа щас ладно вот очень там тоже сюда давай".split()
)
_STOP_EN = set(
    "the a an and or but if then so to of in on at for with is are was were be been it this that these those i you he "
    "she we they me my your our their just like really very can do did does not no yes oh okay ok what so gonna got "
    "get go there here".split()
)

_OFFLINE_TITLES = {
    "ru": [
        "{kw}: такого никто не ожидал",
        "Момент, который все пересматривают — {kw}",
        "{kw} — смотри до конца",
        "Это нужно видеть: {kw}",
        "Как это вообще получилось? {kw}",
    ],
    "en": [
        "{kw}: nobody expected this",
        "Watch till the end — {kw}",
        "{kw} went completely crazy",
        "You have to see this: {kw}",
        "How did this even happen? {kw}",
    ],
}
_TEMPLATE_KW = {
    "ru": {"standard": "Лучший момент", "playerok": "Playerok", "bigballs": "Открытие кейсов"},
    "en": {"standard": "Best moment", "playerok": "Playerok", "bigballs": "Case opening"},
}
_TEMPLATE_TAGS = {
    "standard": ["#shorts", "#highlights", "#стрим"],
    "playerok": ["#shorts", "#playerok", "#плеерок", "#игры"],
    "bigballs": ["#shorts", "#bigballs", "#кейсы", "#промокод"],
}


def keywords(text: str, language: str, n: int = 5) -> list[str]:
    stop = _STOP_EN if language == "en" else _STOP_RU
    words = [w for w in re.findall(r"[A-Za-zА-Яа-яЁё0-9]{4,}", text.lower()) if w not in stop and not w.isdigit()]
    return [w for w, _ in Counter(words).most_common(n)]


def offline_hashtags(ctx: SeoContext, kws: list[str]) -> list[str]:
    tags = list(_TEMPLATE_TAGS.get(ctx.template, _TEMPLATE_TAGS["standard"]))
    if ctx.language == "en":
        tags = [t for t in tags if re.match(r"#[a-z]", t)] + ["#gaming", "#viral"]
    tags += [f"#{k}" for k in kws[:3]]
    return _normalize_tags(tags)[:8]


def generate_offline(ctx: SeoContext) -> SeoResult:
    lang = "en" if ctx.language == "en" else "ru"
    kws = keywords(ctx.transcript, lang)
    main_kw = kws[0].capitalize() if kws else _TEMPLATE_KW[lang].get(ctx.template, _TEMPLATE_KW[lang]["standard"])
    patterns = _OFFLINE_TITLES[lang]
    # Разные клипы получают разные шаблоны заголовка.
    start = (ctx.clip_index - 1) % len(patterns)
    titles = [patterns[(start + i) % len(patterns)].format(kw=main_kw) for i in range(3)]
    sentence = re.split(r"(?<=[.!?])\s+", ctx.transcript.strip())[0][:200] if ctx.transcript.strip() else ""
    if lang == "ru":
        desc = sentence or "Самый яркий момент стрима в одном коротком ролике."
        if ctx.template == "playerok":
            desc += " Игровые предметы и аккаунты — на Playerok."
    else:
        desc = sentence or "The best moment of the stream in one short clip."
        if ctx.template == "playerok":
            desc += " Game items and accounts — on Playerok."
    if ctx.promo_text:
        desc += f"\n{'Промокод' if lang == 'ru' else 'Promo code'}: {ctx.promo_text}"
    if ctx.partner_note:
        desc += f"\n{ctx.partner_note}"
    return SeoResult(titles[0], desc.strip(), offline_hashtags(ctx, kws), "offline", alternatives=titles[1:])


def generate(ctx: SeoContext, api: ApiSettings) -> SeoResult:
    """API, если включён; при любой ошибке — офлайн-генерация с понятной причиной."""
    if not api.enabled or not api.base_url.strip() or not api.model.strip():
        return generate_offline(ctx)
    try:
        return generate_api(ctx, api)
    except Exception as e:  # noqa: BLE001
        try:
            import openai

            reason = explain_error(e) if isinstance(e, openai.OpenAIError) else f"Ответ модели не разобран: {e}"
        except ImportError:
            reason = "Библиотека openai не установлена."
        result = generate_offline(ctx)
        result.error = reason
        return result
