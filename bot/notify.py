"""Надсилання в Telegram: фото квартири, під ним рейтинг, характеристики, телефон і кнопка-посилання."""
from __future__ import annotations

import html
import os

from . import http
from .models import Listing

SOURCE_NAMES = {
    "sreality": "Sreality", "bezrealitky": "Bezrealitky", "ulovdomov": "UlovDomov", "bazos": "Bazoš",
}
# де шукати телефон, якщо сайт його ховає
PHONE_HINT = {
    "sreality": "на сайті — кнопка «Zobrazit telefon»",
    "bezrealitky": "на сайті — кнопка «Zobrazit kontakt» (потрібен Premium)",
    "ulovdomov": "на сайті — кнопка «Zobrazit telefon»",
    "bazos": "на сайті — «Zobrazit telefon» під оголошенням",
}
YES_Q = {"yes": "✅", "unknown": "❓"}
FURN = {"yes": "так", "partial": "частково", "no": "ні", None: "не вказано"}
CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096


def _fmt(n: int | None) -> str:
    return f"{n:,}".replace(",", " ") if n is not None else "?"


def _date(d: str) -> str:
    return f"{d[8:10]}.{d[5:7]}.{d[:4]}" if len(d) >= 10 else d


def format_listing(l: Listing, description_chars: int = 200, limit: int = TEXT_LIMIT) -> str:
    e = html.escape
    sig = l.signals
    medal = "🔥" if l.score >= 80 else "🏠" if l.score >= 65 else "🔹"
    kind = l.disposition or ("кімната" if l.is_room else "житло")
    if kind == "pokoj":
        kind = "кімната"
    head = " · ".join(x for x in [kind, f"{int(l.area)} m²" if l.area else "", sig.get("place", "")] if x)
    owner = "власник" if l.agency is False else "агентство (комісія)" if l.agency else "невідомо"

    if l.phone:
        phone = f"📞 <b>{e(l.phone)}</b>"
    elif l.contact:
        phone = f"📞 {e(l.contact)}"
    elif l.source.startswith("tg:"):
        phone = "📞 у пості не вказано — напишіть автору в коментарях / каналу"
    else:
        phone = f"📞 {PHONE_HINT.get(l.source, 'на сайті')}"

    lines = [
        f"{medal} <b>Рейтинг {l.score}/100</b>",
        f"<b>{e(head)}</b>",
        "",
        f"💰 <b>~{_fmt(l.total)} Kč/міс разом</b>",
        f"     {e(l.total_note)}",
    ]
    if sig.get("move_in"):
        extra = " + комісія" if (l.agency or l.commission) else ""
        lines.append(f"💸 При заїзді: ~{_fmt(sig['move_in'])} Kč (1-й місяць + застава{extra})")
    lines += [
        f"🔐 Застава: {e(sig.get('deposit', 'не вказано'))}",
        f"🛋 Меблі: {FURN.get(l.furnished, 'не вказано')}",
        f"📝 Прописка: {YES_Q[sig.get('registration', 'unknown')]}   👥 Вдвох: {YES_Q[sig.get('two', 'unknown')]}",
    ]
    if l.available_from:
        lines.append(f"📅 Вільна з {_date(l.available_from)}")
    lines.append(f"👤 {owner} · {e(SOURCE_NAMES.get(l.source, l.source))}")
    lines.append(phone)

    warns = list(l.warnings)
    if l.source == "bazos":
        warns.append("Bazoš: перевір власника, без передоплат до перегляду")
    if any(YES_Q[sig.get(k, "unknown")] == "❓" for k in ("registration", "two")):
        warns.append("❓ = не згадано в оголошенні — спитай першим ділом")
    tail = [f"⚠️ {e(w)}" for w in warns]

    desc = " ".join((l.description or "").split())
    if description_chars and desc:
        snippet = desc[:description_chars] + ("…" if len(desc) > description_chars else "")
        tail.append(f"\n<i>{e(snippet)}</i>")

    text = "\n".join(lines + tail)
    # підрізаємо, щоб влізти в ліміт Telegram (підпис до фото — 1024 символи)
    while len(text) > limit and tail:
        tail.pop()
        text = "\n".join(lines + tail)
    return text[:limit]


def _keyboard(l: Listing) -> dict:
    return {"inline_keyboard": [[{"text": "🔗 Відкрити оголошення", "url": l.url}]]}


def _post(method: str, payload: dict) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    r = http.request("POST", f"https://api.telegram.org/bot{token}/{method}", json=payload)
    if not r.ok:
        print(f"Telegram {method} error {r.status_code}: {r.text[:300]}")
    return r.ok


def _configured() -> bool:
    return bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"))


def send(text: str) -> bool:
    if not _configured():
        print("--- (Telegram не налаштовано, друкую) ---\n" + text + "\n")
        return False
    return _post("sendMessage", {"chat_id": os.getenv("TELEGRAM_CHAT_ID"), "text": text,
                                 "parse_mode": "HTML", "disable_web_page_preview": True})


def send_listing(l: Listing, with_photo: bool = True, description_chars: int = 200) -> bool:
    chat = os.getenv("TELEGRAM_CHAT_ID")
    if not _configured():
        print("--- (Telegram не налаштовано, друкую) ---")
        if with_photo and l.image:
            print(f"[фото: {l.image}]")
        print(format_listing(l, description_chars) + f"\n[кнопка: {l.url}]\n")
        return False
    if with_photo and l.image:
        caption = format_listing(l, description_chars, CAPTION_LIMIT)
        if _post("sendPhoto", {"chat_id": chat, "photo": l.image, "caption": caption,
                               "parse_mode": "HTML", "reply_markup": _keyboard(l)}):
            return True
        # фото не завантажилося — шлемо текстом
    return _post("sendMessage", {"chat_id": chat, "text": format_listing(l, description_chars),
                                 "parse_mode": "HTML", "disable_web_page_preview": True,
                                 "reply_markup": _keyboard(l)})
