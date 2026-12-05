"""Щоденний «пульс»: скільки було запусків за добу, звідки вони, що знайдено, як почуваються джерела.

Потрібен, щоб помітити, коли розклад GitHub пропускає запуски, а зовнішній cron не налаштований.
"""
from __future__ import annotations

import html
import os
from datetime import datetime

from . import runlog

PULSE_HOUR = 9           # перший запуск після 09:00 за празьким часом
GAP_WARN_MIN = 60        # довша перерва між запусками = розклад пропускає запуски
KEEP_HOURS = 48
KINDS = (("schedule", "за розкладом GitHub"), ("external", "зовнішнім cron"), ("manual", "вручну"),
         ("local", "локально"))


def local_now() -> datetime:
    return runlog._now()


def run_kind() -> str:
    event, mode = os.getenv("GITHUB_EVENT_NAME"), os.getenv("RUN_MODE") or ""
    if event == "schedule":
        return "schedule"
    if event == "workflow_dispatch":
        return "external" if mode == "auto" else "manual"
    return "local"


def record(state: dict, ts: float, kind: str, new: int, sent: int, report: dict) -> None:
    """Запам'ятовує запуск і останній стан джерел."""
    runs = [r for r in state.get("runs", []) if r["ts"] >= ts - KEEP_HOURS * 3600]
    runs.append({"ts": ts, "kind": kind, "new": new, "sent": sent})
    state["runs"] = runs
    tg = report.get("_tg") or {}
    state["source_status"] = {k: html.escape(str(v) + (f" ({tg[k]})" if k in tg else ""))
                              for k, v in report.items() if not k.startswith("_")}


def due(state: dict, now_local: datetime) -> bool:
    return now_local.hour >= PULSE_HOUR and state.get("pulse_date") != now_local.date().isoformat()


def _dur(sec: float) -> str:
    m = int(sec // 60)
    return f"{m // 60} год {m % 60} хв" if m >= 60 else f"{m} хв"


def text(state: dict, now: float) -> str:
    runs = sorted((r for r in state.get("runs", []) if r["ts"] >= now - 24 * 3600), key=lambda r: r["ts"])
    by_kind = {k: sum(r["kind"] == k for r in runs) for k, _ in KINDS}
    lines = ["💓 <b>Пульс за 24 год</b>",
             f"Запусків: {len(runs)} — " + ", ".join(f"{name} {by_kind[k]}" for k, name in KINDS
                                                      if by_kind[k] or k != "local")]
    stamps = [r["ts"] for r in runs] + [now]
    gap = max((b - a for a, b in zip(stamps, stamps[1:])), default=0)
    if len(runs) >= 1:
        lines.append(f"Найдовша перерва між запусками: {_dur(gap)}")
    if not runs or gap > GAP_WARN_MIN * 60:
        lines.append("⚠️ Розклад пропускає запуски — налаштуй cron-job.org (README, «Якщо бот не запускається сам»).")
    lines.append(f"Нових оголошень: {sum(r['new'] for r in runs)}, надіслано: {sum(r['sent'] for r in runs)}")
    status = state.get("source_status") or {}
    if status:
        lines.append("Джерела (останній запуск):")
        lines += [f"• {k}: {v}" for k, v in status.items()]
    return "\n".join(lines)
