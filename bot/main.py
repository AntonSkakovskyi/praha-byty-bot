"""Точка входу: python -m bot.main [--dry-run | --test | --chat-id]"""
from __future__ import annotations

import argparse
import copy
import html
import os
import sys
import time
import traceback
from dataclasses import asdict, fields

from . import analyze, dedupe, http, notify, pulse, runlog, store, table
from . import config as config_mod
from .models import Listing
from .sources import bazos, bezrealitky, sreality, telegram, ulovdomov

ERROR_ALERT_AFTER = 3
# для цих джерел деталі — окремий запит на сайт, тому їх кількість за запуск обмежена
PAGED_SOURCES = {"sreality", "ulovdomov", "bazos"}
QUEUE_KEEP_DAYS = 3
BASELINE_PER_RUN = 10  # поки перевіряється стара «база», у чат іде небагато
SEND_PAUSE = 3.2  # Telegram: ~20 повідомлень на хвилину в групу
SEND_BUDGET = 8 * 60  # стільки секунд за запуск на надсилання; що не встигло — у чергу (лімит job 30 хв)
# перевірка вже надісланих: знято з сайту → редагуємо повідомлення в чаті
SENT_KEEP_DAYS = 30
REMOVED_AFTER_MISSES = 2       # стільки запусків поспіль немає в списку сайту — тоді перевіряємо
REMOVED_CHECKS_PER_RUN = 25    # не більше стількох сторінок на перевірку за запуск
CONFIRM_BY_PAGE = {"sreality", "ulovdomov", "bazos"}  # тут сторінка сама каже, що оголошення зняте
SOURCE_MODULES = {"sreality": sreality, "bezrealitky": bezrealitky, "ulovdomov": ulovdomov, "bazos": bazos}
BROKEN_AFTER = 5  # стільки помилок відкриття поспіль — і це джерело пропускаємо до наступного запуску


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
    tg_last = state.setdefault("tg_last_id", {})
    if on.get("telegram"):
        for ch in cfg.get("telegram_channels") or []:
            jobs.append((f"tg:@{ch}", telegram, lambda ch=ch: telegram.fetch_channel(ch, tg_last.get(ch, 0))))

    items, modules = [], {}
    for name, mod, fn in jobs:
        try:
            got = fn()
            report[name] = len(got)
            if name.startswith("tg:@"):
                ch = name[4:]
                stats = telegram.last_stats.pop(ch, None)
                if stats:
                    report.setdefault("_tg", {})[name] = telegram.describe(ch, stats)
                    tg_last[ch] = max(tg_last.get(ch, 0), stats["newest_id"])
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
    return list({l.id: l for l in items}.values()), modules  # сайт може віддати те саме двічі


def quick_reject(l: Listing, cfg: dict) -> str | None:
    s, b = cfg["search"], cfg["budget"]
    if l.disposition and l.disposition not in s["dispositions"] and not l.source.startswith("tg:"):
        return "тип житла не зі списку"
    if l.agency and not s.get("include_agencies"):
        return "агентство"
    if l.rent and l.rent > b["exceptional_max_total"]:
        return "оренда дорожча за ліміт"
    return None


def run(dry_run: bool = False) -> None:
    cfg, cfg_errors = config_mod.load()
    state = store.load()
    if os.getenv("RUN_MODE") == "reset":
        # почати спочатку, але памʼятати надіслані повідомлення, щоб і далі позначати зняті
        state = {"seen": {}, "errors": {}, "sent_msgs": state.get("sent_msgs", {})}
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
    state.pop("sent_keys", None)  # копії тепер шукає dedupe по всьому каталогу
    failed_before = state.setdefault("failed", {})  # id -> скільки разів не відкрилось
    broken_alerted = state.setdefault("broken", [])
    first_run = not state["seen"]
    log = runlog.RunLog()
    now = time.time()
    report: dict = {}

    items, modules = collect(cfg, state, report)
    log.sources, log.collected = report, len(items)
    for name, why in report.get("_tg", {}).items():
        print(f"{name}: {report[name]} — {why}")
    queued = load_queue(state, now)
    queued_ids = {l.id for l in queued}
    new = [l for l in items if l.id not in state["seen"] and l.id not in queued_ids]
    log.new = len(new)
    print(f"Зібрано {len(items)}, ще не оброблених {len(new)}, у черзі {len(queued)}, перший запуск: {first_run}")

    todo = []
    for l in new:
        why = quick_reject(l, cfg)
        if why:
            state["seen"][l.id] = now
            log.quick[why] += 1
        else:
            todo.append(l)

    # Ранжуємо попередньо, щоб детально відкривати спершу найперспективніші
    def prelim(l: Listing) -> int:
        c = analyze.analyze(copy.deepcopy(l), cfg)
        return -1 if c.reject and "ціну" not in (c.reject or "") else c.score

    # спершу ті, що ще не падали при відкритті; серед них — найперспективніші
    todo.sort(key=lambda l: (l.id not in failed_before, prelim(l)), reverse=True)
    cap = cfg["notify"]["max_details_per_run"]

    passed: list[Listing] = []
    opened = 0
    streak: dict = {}      # джерело -> помилок поспіль
    broken: dict = {}      # джерело -> остання помилка
    skipped = 0            # не перевірені через зламане джерело
    worked: set = set()
    for l in todo:
        paged = l.source in PAGED_SOURCES
        if l.source in broken:
            log.not_checked[l.source] += 1
            skipped += 1
            continue
        if paged and opened >= cap:
            log.not_checked[l.source] += 1  # НЕ позначаємо баченим — перевіримо наступного разу
            continue
        try:
            full = modules[l.id].detail(l)
            if paged:
                opened += 1
                http.polite_pause(0.3)
            if full is not None:
                analyze.analyze(full, cfg)
        except Exception as e:  # noqa: BLE001
            print(f"detail failed {l.id}: {e}")
            opened += paged
            failed_before[l.id] = failed_before.get(l.id, 0) + 1
            log.other.append((l, f"помилка відкриття: {str(e)[:100]}"))
            streak[l.source] = streak.get(l.source, 0) + 1
            if streak[l.source] >= BROKEN_AFTER:
                broken[l.source] = str(e)[:150]
                log.errors.append(f"{l.source}: {BROKEN_AFTER} помилок відкриття поспіль, решту пропущено: {str(e)[:100]}")
            continue  # спробуємо наступного разу
        streak[l.source] = 0
        worked.add(l.source)
        failed_before.pop(l.id, None)
        state["seen"][l.id] = now
        if full is None:
            log.other.append((l, "оголошення вже зняте"))
            continue
        if full.reject:
            log.rejected.append(full)
            print(f"  ✗ {l.id}: {full.reject}")
            continue
        passed.append(full)
        print(f"  ✓ {l.id}: {full.score} б., ~{full.total} Kč")

    n = cfg["notify"]
    everything = sorted(queued + passed, key=lambda x: x.score, reverse=True)
    everything, follow_up = fold_copies(everything, state, log, cfg, now)
    pool, table_only = split_for_chat(everything, n)
    # «база» — те, що вже висіло на сайтах на момент першого запуску; вона перевіряється кілька запусків
    baseline = first_run or state.get("baseline", False)
    send_all = baseline and n["first_run_top"] == 0  # після reset — у чат усе, що підходить
    if send_all:
        limit = len(pool)
    elif first_run:
        limit = n["first_run_top"]
    else:
        limit = min(BASELINE_PER_RUN, n["max_per_run"]) if baseline else n["max_per_run"]
    to_send, rest = pool[:limit], pool[limit:]
    if baseline and not send_all:  # стару базу не ставимо в чергу, щоб не завалити чат: вона вся в таблиці
        table_only += rest
        rest = []
    # зламане джерело не повинно вічно тримати бота в режимі «перевіряю стару базу»
    waiting_for_cap = sum(log.not_checked.values()) - skipped
    state["baseline"] = baseline and waiting_for_cap > 0

    if first_run:
        title = ("🔄 <b>Reset виконано: бот почав спочатку.</b>" if os.getenv("RUN_MODE") == "reset"
                 else "🤖 <b>Бот запущено!</b>")
        lines = [f"{title} Ось що він бачить зараз:"]
        tg = report.get("_tg", {})
        for k, v in report.items():
            if not k.startswith("_"):
                lines.append(f"• {k}: {v}" + (f" ({html.escape(tg[k])})" if k in tg else ""))
        what = f"усі {len(to_send)}, що підходять для чату" if send_all else f"{len(to_send)} найкращих"
        lines.append(f"\nПідходить із перевірених: {len(everything)}. Зараз надсилаю {what}.")
        if table_only:
            lines.append(f"Решта {len(table_only)} — у таблиці (у чат ідуть найкращі, з балом від "
                         f"{n['telegram_min_score']}; коли таких мало — і слабші).")
        if log.not_checked:
            later = ("усе, що підійде, теж прийде в чат" if send_all
                     else f"у чат до {BASELINE_PER_RUN} найкращих за запуск, решта в таблиці")
            lines.append(f"Ще {sum(log.not_checked.values())} оголошень перевірю в наступних запусках ({later}).")
        send(dry_run, "\n".join(lines))
    for alert in report.get("_alerts", []):
        send(dry_run, f"⚠️ Джерело не працює вже {ERROR_ALERT_AFTER} запуски поспіль:\n{alert}\n"
                      "Можливо, сайт змінив API — напиши Claude.")
    for name in report.get("_recovered", []):
        send(dry_run, f"✅ Джерело {name} знову працює.")
    for name, error in broken.items():
        if name not in broken_alerted:
            broken_alerted.append(name)
            send(dry_run, f"⚠️ {html.escape(name)}: не вдається відкрити оголошення "
                          f"({html.escape(error)}). Решта джерел працює — напиши Claude.")
    broken_alerted[:] = [x for x in broken_alerted if x in broken or x not in worked]

    failed: list[Listing] = []
    sent_msgs = state.setdefault("sent_msgs", {})
    send_started = time.time()
    for i, l in enumerate(to_send):
        if time.time() - send_started > SEND_BUDGET:
            rest = to_send[i:] + rest  # не встигли — підуть наступним запуском
            break
        if dry_run:
            print("--- DRY RUN ---")
            print((f"[фото: {l.image}]\n" if l.image else "") + notify.format_listing(l, n["description_chars"]) + f"\n[кнопка: {l.url}]\n")
        else:
            ok = notify.send_listing(l, n["with_photo"], n["description_chars"])
            if not ok and notify.configured():
                failed.append(l)
                continue
            if isinstance(ok, dict) and ok.get("msg"):
                sent_msgs[l.id] = {**ok, "ts": now, "missing": 0, "listing": _slim(l)}
            if notify.configured():
                time.sleep(SEND_PAUSE)
        log.passed.append((l, "sent"))

    waiting = failed + rest
    log.passed += [(l, "queued") for l in waiting]
    log.passed += [(l, "table") for l in table_only]
    if follow_up:
        send(dry_run, follow_up_text(follow_up))
    state["queue"] = [{**asdict(l), "queued_at": queued_at(l, now)} for l in waiting]
    if rest and any(l.id not in queued_ids for l in rest):
        send(dry_run, f"…ще {len(waiting)} варіантів у черзі, прийдуть у наступних запусках.")

    if n.get("check_removed", True):
        check_removed(state, items, report, cfg, now, log, dry_run)

    print(log.registration_split())
    sent_now = sum(status == "sent" for _, status in log.passed)
    pulse.record(state, now, pulse.run_kind(), log.new, sent_now, report)
    now_local = pulse.local_now()
    if not first_run and pulse.due(state, now_local):
        send(dry_run, pulse.text(state, now))
        state["pulse_date"] = now_local.date().isoformat()

    state["failed"] = {k: v for k, v in failed_before.items() if k not in state["seen"]}
    fresh_rows = update_catalog(state, log, now, cfg)
    if not dry_run:
        store.save(state)
    save_reports(log, cfg, state, first_run, dry_run, fresh_rows, now)


def _slim(l: Listing) -> dict:
    """Що зберегти про надіслане, щоб перемалювати повідомлення (без довгого опису)."""
    data = asdict(l)
    data["description"] = (l.description or "")[:600]
    return data


def check_removed(state: dict, items: list[Listing], report: dict, cfg: dict, now: float,
                  log: runlog.RunLog, dry_run: bool) -> None:
    """Знаходить уже надіслані оголошення, яких більше немає на сайті, і позначає їх у чаті.

    Спершу дивимось, чи оголошення є в сьогоднішньому списку сайту. Якщо його немає кілька запусків
    поспіль, відкриваємо саму сторінку (Sreality, UlovDomov, Bazoš): сайт прямо скаже, що його зняли.
    Bezrealitky віддає повний список Праги, тому там достатньо відсутності в списку
    (це означає «знято або зарезервовано»). Telegram-пости не перевіряємо.
    """
    sent = state.setdefault("sent_msgs", {})
    for key in [k for k, v in sent.items() if now - v.get("ts", now) > SENT_KEEP_DAYS * 86400]:
        del sent[key]
    present = {l.id for l in items}
    fetched = {k for k, v in report.items() if not k.startswith("_") and isinstance(v, int) and v > 0}
    names = {f.name for f in fields(Listing)}
    checks = 0
    when = f"{runlog._now():%d.%m %H:%M}"
    for lid, rec in sent.items():
        src = (rec.get("listing") or {}).get("source", "")
        if rec.get("removed") or src not in SOURCE_MODULES or src not in fetched:
            continue  # TG-пости, або сайт цього разу не відповів — нічого не вирішуємо
        if lid in present:
            rec["missing"] = 0
            continue
        rec["missing"] = rec.get("missing", 0) + 1
        if rec["missing"] < REMOVED_AFTER_MISSES:
            continue
        l = Listing(**{k: v for k, v in rec["listing"].items() if k in names})
        why = "знято або зарезервовано"
        if src in CONFIRM_BY_PAGE:
            if checks >= REMOVED_CHECKS_PER_RUN:
                continue
            checks += 1
            try:
                still = SOURCE_MODULES[src].detail(copy.deepcopy(l))
                http.polite_pause(0.3)
            except Exception as e:  # noqa: BLE001 — не впевнені, тож не чіпаємо
                print(f"recheck {lid}: {e}")
                continue
            if still is not None:
                rec["missing"] = 0  # просто випало зі списку (ціна, сторінки) — оголошення живе
                continue
            why = "знято"
        if dry_run:
            print(f"--- DRY RUN --- позначив би знятим: {l.url}")
            continue
        if notify.mark_removed(l, rec, when, why, cfg["notify"]["description_chars"]):
            rec["removed"] = now
            log.removed.append(l)
            row = (state.get("catalog") or {}).get(lid)
            if row:
                row["status"] = "removed"
            time.sleep(0.5)


def split_for_chat(ranked: list[Listing], n: dict) -> tuple[list[Listing], list[Listing]]:
    """Ділить відсортовані за балом прохідні на (у чат, лише в таблицю).

    Слабші не засмічують чат, але коли сильних за запуск мало, найкращі зі слабших теж ідуть у чат.
    """
    strong = [l for l in ranked if l.score >= n["telegram_min_score"]]
    weak = [l for l in ranked if l.score < n["telegram_min_score"]]
    room = max(0, n["few_candidates"] - len(strong))
    extra = [l for l in weak if l.score >= n["few_candidates_min_score"]][:room]
    return strong + extra, [l for l in weak if l not in extra]


def fold_copies(everything: list[Listing], state: dict, log: runlog.RunLog, cfg: dict,
                now: float) -> tuple[list[Listing], list]:
    """Лишає по одному оголошенню на квартиру і переносить на нього попередження з копій.

    Повертає (що надсилати чи класти в таблицю, [(рядок уже надісланої, нові серйозні відмінності)]).
    """
    old = table.prune(state.get("catalog", {}), now)
    found = f"{log.started:%d.%m %H:%M}"
    rows = dict(old)
    for l, status in [(x, "table") for x in everything] + [(x, "rejected") for x in log.rejected]:
        rows[l.id] = table.row(l, status, found, now)
    deadline = cfg["search"].get("move_in_deadline") or ""
    groups = dedupe.group(rows, deadline)
    head_of = dedupe.heads(groups)

    keep = []
    for l in everything:
        head = head_of[l.id]
        if head != l.id:
            log.copies.append((l, rows[head]["url"]))
            continue
        g = groups[head]
        l.signals["copy_notes"] = [text for text, _ in g["notes"]] + [dedupe.maybe_note(rows[k]) for k in g["maybe"]]
        keep.append(l)

    follow_up = []
    for head, g in groups.items():
        if head not in old or old[head]["status"] != "sent":
            continue
        fresh = [c for c in g["copies"] if c not in old]
        known = {t for c in g["copies"] if c in old for t, _ in dedupe.differences(rows[head], rows[c], deadline)}
        news = [t for c in fresh for t, serious in dedupe.differences(rows[head], rows[c], deadline)
                if serious and t not in known]
        if news:
            follow_up.append((rows[head], list(dict.fromkeys(news))))
    return keep, follow_up


def follow_up_text(items: list, limit: int = 8) -> str:
    lines = ["⚠️ <b>Знайшлися копії вже надісланих квартир, де написано інакше:</b>"]
    for row, notes in items[:limit]:
        title = f"{row['kind']} · {row['place']} · ~{row['total']} Kč"
        lines.append(f"\n• <a href=\"{html.escape(row['url'])}\">{html.escape(title)}</a>")
        lines += [f"   {html.escape(x)}" for x in notes]
    if len(items) > limit:
        lines.append(f"\n…і ще {len(items) - limit}: дивись колонку «Увага з копій» у таблиці.")
    return "\n".join(lines)


def load_queue(state: dict, now: float) -> list[Listing]:
    """Прохідні оголошення, що не влізли в ліміт минулих запусків."""
    names = {f.name for f in fields(Listing)}
    out = []
    for raw in state.get("queue", []):
        if raw.get("queued_at", 0) < now - QUEUE_KEEP_DAYS * 86400:
            continue
        l = Listing(**{k: v for k, v in raw.items() if k in names})
        l.signals["queued_at"] = raw["queued_at"]
        out.append(l)
    return out


def queued_at(l: Listing, now: float) -> float:
    return l.signals.get("queued_at", now)


def update_catalog(state: dict, log: runlog.RunLog, now: float, cfg: dict | None = None) -> int:
    """Додає результати запуску в накопичувальну таблицю. Повертає кількість нових рядків."""
    catalog = table.prune(state.get("catalog", {}), now)
    found = f"{log.started:%d.%m %H:%M}"
    # безнадійні відсіяні теж зберігаємо: копія з «лише для жінки» має попередити про себе
    items = log.passed + [(l, "table") for l, _ in log.copies] + [(l, "rejected") for l in log.rejected]
    fresh = 0
    for l, status in items:
        old = catalog.get(l.id)
        item = table.row(l, status, old["found"] if old else found, old["ts"] if old else now)
        fresh += old is None and table.visible(item, cfg)
        catalog[l.id] = item
    state["catalog"] = catalog
    state["table_unsent"] = state.get("table_unsent", 0) + fresh
    return fresh


def save_reports(log: runlog.RunLog, cfg: dict, state: dict, first_run: bool, dry_run: bool,
                 fresh_rows: int, now: float) -> None:
    """Звіт і таблиця не мають ламати запуск: стан уже збережено."""
    n = cfg["notify"]
    # mode=auto — запуск за розкладом із зовнішнього сервісу: файли в чат щоразу не шлемо
    manual = os.getenv("GITHUB_EVENT_NAME") == "workflow_dispatch" and os.getenv("RUN_MODE") != "auto"
    on_demand = first_run or manual
    # черга неперевірених щойно закінчилась — таблиця вперше повна
    backlog_done = state.get("backlog", False) and not log.not_checked
    state["backlog"] = bool(log.not_checked)

    try:
        path = log.write()
        print(f"Звіт: {path}")
        mode = n["send_log"]
        wanted = (mode == "first_and_manual" and on_demand) or (
            mode == "with_new" and (log.rejected or log.passed))
        if wanted and not dry_run:
            notify.send_document(path, "📄 Повний звіт запуску: прохідні, відсіяні та причини.")
    except Exception:  # noqa: BLE001
        traceback.print_exc()

    try:
        if not state.get("catalog"):
            return
        deadline = cfg["search"].get("move_in_deadline") or ""
        rows = table.merged(state["catalog"], deadline, cfg)
        path = table.write(rows, runlog.DIR, f"{log.started:%Y-%m-%d_%H-%M-%S}")
        look = sum(x["status"] == "rejected" for x in rows)
        print(f"Таблиця: {path} (+{fresh_rows} нових). «Перевірити очима»: {look} "
              f"(за старим правилом було б {table.old_review_count(state['catalog'], deadline)})")
        every = n["table_every_hours"]
        due = bool(every and state.get("table_unsent") and now - state.get("table_sent_at", 0) >= every * 3600)
        if not dry_run and (on_demand or backlog_done or due):
            ok_count = sum(x["status"] != "rejected" for x in rows)
            caption = (f"📊 Таблиця за {table.KEEP_DAYS} днів: прохідних {ok_count}, "
                       f"перевірити очима {len(rows) - ok_count}. Нових з минулої: {state.get('table_unsent', 0)}.")
            if notify.send_document(path, caption):
                state["table_sent_at"], state["table_unsent"] = now, 0
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    finally:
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
