"""Завантаження config.yaml зі значеннями за замовчуванням і перевіркою.

Якщо якесь значення вписане неправильно, бот бере значення за замовчуванням
для цього параметра і повідомляє про помилку в Telegram.
"""
from __future__ import annotations

import copy
import os
import re

import yaml

DISPOSITIONS = {"pokoj", "garsoniéra", "1+kk", "1+1", "2+kk", "2+1", "3+kk", "3+1", "4+kk", "4+1"}

DEFAULTS: dict = {
    "budget": {
        "max_total": 20000, "ideal_total": 18000, "exceptional_max_total": 22000,
        "exceptional_min_score": 70, "max_move_in": 0, "max_deposit_months": 0,
        "energy_estimate": 1300, "fees_estimate": 2500, "internet_estimate": 0,
    },
    "search": {
        "dispositions": ["1+kk", "1+1", "garsoniéra", "pokoj", "2+kk", "2+1"],
        "districts": list(range(1, 11)), "exclude_quarters": [], "min_area": 0,
        "furnished": "any", "registration": "not_forbidden", "two_people": "not_forbidden",
        "reject_requires_permanent_residence": True,
        "include_agencies": True, "agency_min_score": 65, "move_in_latest": "2027-01-15",
        "min_score": 50, "exclude_words": [],
        "move_in_deadline": "2026-12-22", "late_move_penalty": 10,
    },
    "two_penalty": {"likely": 5, "unknown_flat": 7, "unknown_room": 18, "negotiate": 25, "doubtful": 30},
    "weights": {"price": 30, "owner": 20, "location": 20, "furniture": 15, "deposit": 15},
    "notify": {"max_per_run": 30, "first_run_top": 0, "max_details_per_run": 250, "with_photo": True,
               "description_chars": 200, "send_log": "first_and_manual", "telegram_min_score": 65, "table_every_hours": 12,
               "few_candidates": 5, "few_candidates_min_score": 50,
               "review_over_budget": 1000, "review_score_gap": 10, "review_late_days": 30,
               "check_removed": True},
    "telegram_channels": ["sosedi_prague", "arendaprague", "arendavprage"],
    "sources": {"sreality": True, "bezrealitky": True, "ulovdomov": True, "bazos": True, "telegram": True},
}


def _int(lo: int, hi: int):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            return f"має бути ціле число від {lo} до {hi}"
    return check


def _choice(*opts):
    def check(v):
        if v not in opts:
            return "можливі значення: " + ", ".join(f'"{o}"' for o in opts)
    return check


def _bool(v):
    if not isinstance(v, bool):
        return "має бути true або false"


def _str_list(v):
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        return 'має бути список тексту, наприклад ["слово1", "слово2"]'


def _dispositions(v):
    if not isinstance(v, list) or not v:
        return 'має бути непорожній список, наприклад ["1+kk", "1+1"]'
    bad = [x for x in v if str(x).strip().lower() not in DISPOSITIONS]
    if bad:
        return f"невідомі типи {bad}; можливі: " + ", ".join(sorted(DISPOSITIONS))


def _districts(v):
    if not isinstance(v, list) or not v or not all(isinstance(x, int) and 1 <= x <= 22 for x in v):
        return "має бути список чисел від 1 до 22, наприклад [1, 2, 3]"


def _date(v):
    if not isinstance(v, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        return 'має бути дата у лапках у форматі "2027-01-15"'


RULES = {
    "budget": {
        "max_total": _int(3000, 100000), "ideal_total": _int(0, 100000),
        "exceptional_max_total": _int(3000, 120000), "exceptional_min_score": _int(0, 100),
        "max_move_in": _int(0, 500000), "max_deposit_months": _int(0, 6),
        "energy_estimate": _int(0, 10000), "fees_estimate": _int(0, 10000), "internet_estimate": _int(0, 3000),
    },
    "search": {
        "dispositions": _dispositions, "districts": _districts, "exclude_quarters": _str_list,
        "min_area": _int(0, 300), "furnished": _choice("any", "partial_ok", "required"),
        "registration": _choice("not_forbidden", "mentioned"), "two_people": _choice("not_forbidden", "mentioned"),
        "reject_requires_permanent_residence": _bool,
        "include_agencies": _bool, "agency_min_score": _int(0, 100), "move_in_latest": _date,
        "min_score": _int(0, 100), "exclude_words": _str_list,
        "move_in_deadline": _date, "late_move_penalty": _int(0, 100),
    },
    "two_penalty": {k: _int(0, 100) for k in DEFAULTS["two_penalty"]},
    "weights": {k: _int(0, 100) for k in DEFAULTS["weights"]},
    "notify": {
        "max_per_run": _int(1, 50), "first_run_top": _int(0, 200), "check_removed": _bool, "with_photo": _bool,
        "description_chars": _int(0, 600), "max_details_per_run": _int(20, 600),
        "send_log": _choice("first_and_manual", "with_new", "off"),
        "telegram_min_score": _int(0, 100), "table_every_hours": _int(0, 168),
        "few_candidates": _int(0, 30), "few_candidates_min_score": _int(0, 100),
        "review_over_budget": _int(0, 20000), "review_score_gap": _int(0, 100), "review_late_days": _int(0, 365),
    },
    "sources": {k: _bool for k in DEFAULTS["sources"]},
}


def load(path: str | None = None) -> tuple[dict, list[str]]:
    path = path or os.getenv("CONFIG_PATH", "config.yaml")
    cfg, errors = copy.deepcopy(DEFAULTS), []
    try:
        with open(path, encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    except FileNotFoundError:
        return cfg, [f"файл {path} не знайдено — працюю зі стандартними налаштуваннями"]
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" (рядок {mark.line + 1})" if mark else ""
        return cfg, [f"config.yaml не читається{where}: перевір відступи, лапки й двокрапки. "
                     "Працюю зі стандартними налаштуваннями."]

    for section, rules in RULES.items():
        given = raw.get(section) or {}
        if not isinstance(given, dict):
            errors.append(f"{section}: має бути розділ з параметрами")
            continue
        for key, value in given.items():
            if key not in rules:
                errors.append(f"{section}.{key}: невідомий параметр (можливі: {', '.join(rules)})")
                continue
            problem = rules[key](value)
            if problem:
                errors.append(f"{section}.{key} = {value!r}: {problem}. Беру {DEFAULTS[section][key]!r}.")
            else:
                cfg[section][key] = value

    ch = raw.get("telegram_channels")
    if ch is not None:
        if _str_list(ch):
            errors.append("telegram_channels: має бути список назв каналів без @")
        else:
            cfg["telegram_channels"] = [c.lstrip("@").strip() for c in ch]

    s, b, w = cfg["search"], cfg["budget"], cfg["weights"]
    s["dispositions"] = [d.strip().lower() for d in s["dispositions"]]
    if sum(w.values()) != 100:
        errors.append(f"weights: сума {sum(w.values())}, а має бути 100. Бали буде перераховано пропорційно.")
    if b["exceptional_max_total"] < b["max_total"]:
        b["exceptional_max_total"] = b["max_total"]
    if b["ideal_total"] > b["max_total"]:
        b["ideal_total"] = b["max_total"]
    return cfg, errors
