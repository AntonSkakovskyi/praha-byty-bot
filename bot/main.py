"""Точка входу: python -m bot.main [--dry-run | --test | --chat-id]"""
from __future__ import annotations

import argparse
import copy
import html
import os
import sys
import time
import traceback

from . import analyze, http, notify, store
from . import config as config_mod
from .locality import fold
from .models import Listing
from .sources import bazos, bezrealitky, sreality, telegram, ulovdomov

ERROR_ALERT_AFTER = 3


def load_cfg() -> dict:
    cfg, _ = config_mod.load()
    return cfg


def collect(cfg: dict, state: dict, report: dict) -> tuple[list[Listing], dict]:
    """Збирає списки з усіх увімкнених джерел. Повертає (оголошення, модулі для detail)."""
    b, on = cfg["budget"], cfg["sources"]
    max_total = b["exceptional_max_total"]
    jobs = []
    if on.get("sreality"):
        jobs.append(("sreality", sreality, lambda: sreality.fetch(max_total)))
    if on.get("bezrealitky"):
        jobs.append(("bezrealitky", bezrealitky, lambda: bezrealitky.fetch(max_total)))
    if on.get("ulovdomov"):
        jobs.append(("ulovdomov", ulovdomov, lambda: ulovdomov.fetch(max_total)))
    if on.get("bazos"):
        jobs.append(("bazos", bazos, lambda: bazos.fetch(max_total)))
    if on.get("telegram"):
        for ch in cfg.get("telegram_channels") or []:
            jobs.append((f"tg:@{ch}", telegram, lambda ch=ch: telegram.fetch_channel(ch)))

    items, modules = [], {}
    for name, mod, fn in jobs:
        try:
            got = fn()
            report[name] = len(got)
            for l in got:
                modules[l.id] = mod
            items += got
            if state["errors"].get(name, 0) >= ERROR_ALERT_AFTER:
                report.setdefault("_recovered", []).append(name)
            state["errors"][name] = 0
        except Exception as e:  # noqa: BLE001 — одне джерело не має валити решту
            traceback.print_exc()
            report[name] = f"помилка: {str(e)[:120]}"
            state["errors"][name] = state["errors"].get(name, 0) + 1
            if state["errors"][name] == ERROR_ALERT_AFTER:
                report.setdefault("_alerts", []).append(f"{name}: {str(e)[:150]}")
    return items, modules


def quick_reject(l: Listing, cfg: dict) -> bool:
    s, b = cfg["search"], cfg["budget"]
    if l.disposition and l.disposition not in s["dispositions"] and not l.source.startswith("tg:"):
        return True
    if l.agency and not s.get("include_agencies"):
        return True
    if l.rent and l.rent > b["exceptional_max_total"]:
        return True
    return False


def dedup_key(l: Listing) -> str | None:
    if l.rent and l.area:
        return f"{l.rent}|{int(l.area)}|{fold(l.quarter)}"
    return None


def run(dry_run: bool = False) -> None:
    cfg, cfg_errors = config_mod.load()
    state = store.load()
    if cfg_errors:
        print("Помилки в config.yaml:\n" + "\n".join(cfg_errors))
    # про помилки в конфігу пишемо в Telegram один раз (поки текст помилок не зміниться)
    err_sig = "|".join(cfg_errors)
    if err_sig != state.get("config_errors", ""):
        if cfg_errors:
            send(dry_run, "⚙️ <b>У config.yaml є помилки</b>:\n" + "\n".join(f"• {html.escape(x)}" for x in cfg_errors))
        elif state.get("config_errors"):
            send(dry_run, "⚙️ config.yaml виправлено, все працює ✅")
        state["config_errors"] = err_sig
    state.setdefault("sent_keys", {})
    first_run = not state["seen"]
    now = time.time()
    report: dict = {}

    items, modules = collect(cfg, state, report)
    new = [l for l in items if l.id not in state["seen"]]
    print(f"Зібрано {len(items)}, нових {len(new)}, перший запуск: {first_run}")

    todo = []
    for l in new:
        if quick_reject(l, cfg):
            state["seen"][l.id] = now
        else:
            todo.append(l)

    # Ранжуємо попередньо, щоб детально відкривати спершу найперспективніші
    def prelim(l: Listing) -> int:
        c = analyze.analyze(copy.deepcopy(l), cfg)
        return -1 if c.reject and "ціну" not in (c.reject or "") else c.score

    todo.sort(key=prelim, reverse=True)
    cap = 40 if first_run else 60

    passed: list[Listing] = []
    for i, l in enumerate(todo):
        if i >= cap:
            if first_run:
                state["seen"][l.id] = now  # решту старих просто позначаємо
            continue  # інакше відкриємо на наступному запуску
        mod = modules[l.id]
        try:
            full = mod.detail(l)
            http.polite_pause(0.3)
        except Exception as e:  # noqa: BLE001
            print(f"detail failed {l.id}: {e}")
            continue  # спробуємо наступного разу
        state["seen"][l.id] = now
        if full is None:
            continue
        analyze.analyze(full, cfg)
        if full.reject:
            print(f"  ✗ {l.id}: {full.reject}")
            continue
        key = dedup_key(full)
        if key and key in state["sent_keys"]:
            continue
        if key:
            state["sent_keys"][key] = now
        passed.append(full)
        print(f"  ✓ {l.id}: {full.score} б., ~{full.total} Kč")

    passed.sort(key=lambda x: x.score, reverse=True)
    limit = cfg["notify"]["first_run_top"] if first_run else cfg["notify"]["max_per_run"]

    if first_run:
        lines = ["🤖 <b>Бот запущено!</b> Ось що він бачить зараз:"]
        for k, v in report.items():
            if not k.startswith("_"):
                lines.append(f"• {k}: {v}")
        lines.append(f"\nПідходить зараз: {len(passed)}. Надсилаю {min(limit, len(passed))} найкращих, "
                     "далі — лише нові оголошення.")
        send(dry_run, "\n".join(lines))
    for alert in report.get("_alerts", []):
        send(dry_run, f"⚠️ Джерело не працює вже {ERROR_ALERT_AFTER} запуски поспіль:\n{alert}\n"
                      "Можливо, сайт змінив API — напиши Claude.")
    for name in report.get("_recovered", []):
        send(dry_run, f"✅ Джерело {name} знову працює.")

    n = cfg["notify"]
    for l in passed[:limit]:
        if dry_run:
            print("--- DRY RUN ---")
            print((f"[фото: {l.image}]\n" if l.image else "") + notify.format_listing(l, n["description_chars"]) + f"\n[кнопка: {l.url}]\n")
        else:
            notify.send_listing(l, n["with_photo"], n["description_chars"])
            time.sleep(0.7)
    if len(passed) > limit:
        send(dry_run, f"…і ще {len(passed) - limit} варіантів нижче за балом (не надіслано, щоб не спамити).")

    state["sent_keys"] = {k: v for k, v in state["sent_keys"].items() if v >= now - 45 * 86400}
    if not dry_run:
        store.save(state)


def send(dry_run: bool, text: str) -> None:
    if dry_run:
        print("--- DRY RUN ---\n" + text + "\n")
    else:
        notify.send(text)
        time.sleep(0.5)


def chat_id_helper() -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    if not token:
        sys.exit("Спершу задай TELEGRAM_BOT_TOKEN")
    data = http.get_json(f"https://api.telegram.org/bot{token}/getUpdates")
    chats = {}
    for u in data.get("result", []):
        msg = u.get("message") or u.get("my_chat_member") or u.get("channel_post") or {}
        chat = msg.get("chat") or {}
        if chat:
            chats[chat["id"]] = chat.get("title") or chat.get("username") or chat.get("first_name")
    if not chats:
        print("Порожньо. Напиши будь-що в групу з ботом (або боту в особисті) і запусти ще раз.")
    for cid, name in chats.items():
        print(f"TELEGRAM_CHAT_ID = {cid}   ({name})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="друкувати замість надсилання, стан не зберігати")
    ap.add_argument("--test", action="store_true", help="надіслати тестове повідомлення")
    ap.add_argument("--chat-id", action="store_true", help="показати chat id з getUpdates")
    a = ap.parse_args()
    if a.chat_id:
        chat_id_helper()
    elif a.test:
        ok = notify.send("✅ Тест: бот бачить цей чат. Сповіщення про квартири приходитимуть сюди.")
        sys.exit(0 if ok else 1)
    else:
        run(dry_run=a.dry_run)


if __name__ == "__main__":
    main()
