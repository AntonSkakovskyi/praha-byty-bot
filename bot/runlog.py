"""Звіт про запуск у Markdown: що зібрано, що надіслано, що відсіяно і чому.

Файл зручно переглядати очима або віддати на додатковий аналіз.
"""
from __future__ import annotations

import os
import re
from collections import Counter
from datetime import datetime, timezone

from .models import Listing

DIR = os.getenv("LOG_DIR", "logs")
KEEP_FILES = 50  # локально не накопичуємо безкінечно

# причини, які варто перевірити очима: бот міг помилитися
BORDERLINE = ("лише для", "дорого", "прописк", "вільна лише", "поза критеріями", "агентство/комісія",
              "низький бал", "короткострокова", "район невідомий", "визначити ціну", "вдвох", "trvalý pobyt")

STATUS = {"sent": "✅ надіслано", "queued": "⏳ у черзі", "table": "📊 лише в таблиці"}
BREAKDOWN = {"price": "ціна", "owner": "власник", "location": "район", "furniture": "меблі", "deposit": "застава"}


def _now() -> datetime:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo("Europe/Prague"))
    except Exception:  # noqa: BLE001 — на Windows може не бути бази часових поясів
        return datetime.now(timezone.utc)


def _n(v) -> str:
    return "—" if v is None else f"{v:,}".replace(",", " ")


def _one_line(s: str, limit: int) -> str:
    s = " ".join((s or "").split())
    return s[:limit] + ("…" if len(s) > limit else "")


def _reason_group(reason: str) -> str:
    """Прибирає числа й деталі в дужках, щоб однакові причини рахувались разом."""
    return re.sub(r"\d[\d\-.,]*", "N", reason.split(" (")[0])


class RunLog:
    def __init__(self) -> None:
        self.started = _now()
        self.sources: dict = {}
        self.quick: Counter = Counter()
        self.collected = 0
        self.new = 0
        self.not_checked: Counter = Counter()
        self.passed: list[tuple[Listing, str]] = []
        self.rejected: list[Listing] = []
        self.other: list[tuple[Listing, str]] = []
        self.errors: list[str] = []
        self.copies: list[tuple[Listing, str]] = []  # (копія, посилання на головне)
        self.removed: list[Listing] = []  # уже надіслані, які зняли з сайту (повідомлення відредаговано)

    def registration_split(self) -> str:
        """Прописка серед прохідних і скільки відсіяно через неї."""
        reg = Counter(l.signals.get("registration", "unknown") for l, _ in self.passed)
        no = sum((l.reject or "").startswith("без можливості прописки") for l in self.rejected)
        need = sum((l.reject or "").startswith("потрібен trvalý pobyt") for l in self.rejected)
        return (f"Прописка серед прохідних: так {reg['yes']}, невідомо {reg['unknown']}; "
                f"відсіяно «без прописки» {no}, «потрібен trvalý pobyt» {need}")

    def render(self) -> str:
        out = [f"# Звіт запуску — {self.started:%d.%m.%Y %H:%M} ({self.started.tzname()})", ""]
        out += ["## Джерела", "", "| Джерело | Отримано |", "|---|---|"]
        out += [f"| {k} | {v} |" for k, v in self.sources.items() if not k.startswith("_")]
        tg = self.sources.get("_tg") or {}
        if tg:
            out += ["", "## Telegram-канали", "", "| Канал | Оголошень | Чому стільки |", "|---|---|---|"]
            out += [f"| {k} | {self.sources.get(k)} | {why} |" for k, why in tg.items()]
        count = Counter(s for _, s in self.passed)
        out += ["", "## Підсумок", "",
                f"- Зібрано: {self.collected}, з них ще не оброблених ботом: {self.new}"
                " (це не лише свіжі публікації: тут і черга неперевірених з минулих запусків)",
                f"- Відсіяно одразу за списком (тип, ціна, агентство): {sum(self.quick.values())}",
                f"- Перевірено детально: {len(self.rejected) + len(self.other) + len(self.passed) + len(self.copies)}"
                " (разом із чергою з минулих запусків)",
                f"- Надіслано: {count['sent']}, у черзі: {count['queued']}, лише в таблиці: {count['table']}",
                f"- Відсіяно після перевірки: {len(self.rejected)}",
                f"- Уже надіслані, які зняли з сайту (повідомлення в чаті позначено): {len(self.removed)}"
                + ("".join(f"\n  - {l.url}" for l in self.removed)),
                f"- {self.registration_split()}",
                f"- Ще не перевірено (наступні запуски): {sum(self.not_checked.values())}"
                + (f" — {dict(self.not_checked)}" if self.not_checked else "")]
        if self.errors:
            out += ["", "## Помилки"] + [f"- {e}" for e in self.errors]
        reasons = Counter(_reason_group(l.reject) for l in self.rejected)
        if reasons or self.quick:
            out += ["", "## Причини відсіву", "", "| Причина | Кількість |", "|---|---|"]
            out += [f"| {r} | {c} |" for r, c in reasons.most_common()]
            out += [f"| одразу: {r} | {c} |" for r, c in self.quick.most_common()]

        out += ["", f"## Прохідні варіанти ({len(self.passed)}), від найвищого балу"]
        for i, (l, status) in enumerate(sorted(self.passed, key=lambda x: -x[0].score), 1):
            out += self._card(i, l, status)

        border = [l for l in self.rejected if any(k in l.reject for k in BORDERLINE)]
        rest = [l for l in self.rejected if l not in border]
        out += ["", f"## Відсіяні, які варто перевірити очима ({len(border)})"]
        for l in border:
            said = l.signals.get("registration_phrase")
            out += ["", f"### ✗ {l.reject}", self._facts(l)] + ([f"- Фраза: «{said}»"] if said else []) + [f"- {l.url}",
                    f"- Опис: {_one_line(l.description, 700) or '—'}"]
        out += ["", f"## Інші відсіяні ({len(rest)})", ""]
        out += [f"- {l.reject} · {_one_line(l.title, 80)} · {l.url}" for l in rest]
        if self.copies:
            out += ["", f"## Копії вже врахованих квартир ({len(self.copies)})", ""]
            out += [f"- {l.url} → копія {head}" for l, head in self.copies]
        if self.other:
            out += ["", "## Дублі, зняті оголошення та помилки відкриття", ""]
            out += [f"- {why} · {l.url}" for l, why in self.other]
        return "\n".join(out) + "\n"

    @staticmethod
    def _facts(l: Listing) -> str:
        kind = "кімната" if l.is_room else l.disposition or "?"
        place = l.signals.get("place") or " / ".join(x for x in (l.quarter, l.district) if x) or "?"
        return (f"- {l.source} · {kind} · {l.area or '?'} m² · {place} · оренда {_n(l.rent)} · "
                f"платежі {_n(l.fees)} · разом {_n(l.total)} · застава {_n(l.deposit)}")

    def _card(self, i: int, l: Listing, status: str) -> list[str]:
        sig = l.signals
        parts = ", ".join(f"{BREAKDOWN.get(k, k)} {v:g}" for k, v in (sig.get("breakdown") or {}).items())
        pens = "; ".join(f"−{p} ({why})" for p, why in sig.get("penalties") or []) or "немає"
        owner = {False: "власник", True: "агентство", None: "невідомо"}[l.agency]
        return ["", f"### {i}. {l.score} б. · {_n(l.total)} Kč · {STATUS.get(status, status)} · {_one_line(l.title, 90)}",
                self._facts(l),
                f"- Сума: {l.total_note}; при заїзді ~{_n(sig.get('move_in'))}; комісія {_n(l.commission)}",
                f"- Вдвох: {sig.get('two')} — {sig.get('two_why')}",
                f"- Прописка: {sig.get('registration')} · меблі: {l.furnished or 'не вказано'} · {owner}"
                f" · вільна з: {l.available_from or 'не вказано'}",
                f"- Бали: {parts}. Штрафи: {pens}",
                f"- Попередження: {'; '.join(l.warnings) or 'немає'}",
                f"- Увага з копій: {'; '.join(sig.get('copy_notes') or []) or 'немає'}",
                f"- Контакт: {l.phone or l.contact or 'на сайті'}",
                f"- Посилання: {l.url}",
                f"- Фото: {l.image or '—'}",
                f"- Опис: {_one_line(l.description, 2000) or '—'}"]

    def write(self) -> str:
        os.makedirs(DIR, exist_ok=True)
        path = os.path.join(DIR, f"run-{self.started:%Y-%m-%d_%H-%M-%S}.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(self.render())
        old = sorted(x for x in os.listdir(DIR) if x.startswith("run-") and x.endswith(".md"))[:-KEEP_FILES]
        for name in old:
            os.remove(os.path.join(DIR, name))
        return path
