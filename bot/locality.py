"""Визначення району Праги та бал за розташування (0–20)."""
from __future__ import annotations

import re
import unicodedata


def fold(s: str = "") -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


# квартал → (номер району, бал 0–20)
QUARTERS: dict[str, tuple[int, int]] = {
    # Praha 1
    "stare mesto": (1, 20), "josefov": (1, 20), "mala strana": (1, 20), "hradcany": (1, 19),
    "nove mesto": (2, 20),
    # Praha 2 / 3
    "vinohrady": (2, 20), "vysehrad": (2, 19), "zizkov": (3, 19),
    # Praha 7
    "holesovice": (7, 19), "letna": (7, 20), "bubenec": (6, 19), "troja": (7, 13),
    # Praha 8
    "karlin": (8, 20), "liben": (8, 16), "palmovka": (8, 17), "kobylisy": (8, 14),
    "bohnice": (8, 10), "cimice": (8, 9), "dablice": (8, 10),
    # Praha 4
    "nusle": (4, 18), "pankrac": (4, 17), "michle": (4, 17), "krc": (4, 15), "podoli": (4, 16),
    "branik": (4, 14), "hodkovicky": (4, 12), "lhotka": (4, 12), "zabehlice": (10, 13),
    # Praha 5
    "smichov": (5, 19), "andel": (5, 19), "kosire": (5, 15), "motol": (5, 13), "jinonice": (5, 14),
    "radlice": (5, 14), "hlubocepy": (5, 12), "zlichov": (5, 14), "barrandov": (5, 10),
    # Praha 6
    "dejvice": (6, 19), "brevnov": (6, 16), "stresovice": (6, 16), "veleslavin": (6, 15),
    "vokovice": (6, 14), "liboc": (6, 12), "ruzyne": (6, 10), "sedlec": (6, 11),
    # Praha 9 (ближня частина)
    "vysocany": (9, 15), "prosek": (9, 13), "strizkov": (9, 13), "hloubetin": (9, 12),
    "hrdlorezy": (9, 10),
    # Praha 10
    "vrsovice": (10, 18), "strasnice": (10, 15), "malesice": (10, 12), "hostivar": (15, 8),
    # поза списком (лише виняткові варіанти)
    "letnany": (18, 6), "kbely": (19, 4), "cakovice": (18, 5), "cerny most": (14, 5),
    "chodov": (11, 7), "haje": (11, 6), "modrany": (12, 6), "kamyk": (12, 6),
    "stodulky": (13, 6), "luziny": (13, 6), "repy": (17, 5), "zlicin": (17, 4),
    "horni pocernice": (20, 3), "uhrineves": (22, 2), "petrovice": (15, 5),
}

# кирилиця → латиниця (для Telegram-постів)
ALIASES = {
    "жижков": "zizkov", "винограды": "vinohrady", "виногради": "vinohrady",
    "смихов": "smichov", "сміхов": "smichov", "андел": "andel", "карлин": "karlin",
    "карлін": "karlin", "голешовице": "holesovice", "голешовіце": "holesovice",
    "летна": "letna", "дейвице": "dejvice", "дейвіце": "dejvice", "бржевнов": "brevnov",
    "бревнов": "brevnov", "нусле": "nusle", "михле": "michle", "міхле": "michle",
    "крч": "krc", "панкрац": "pankrac", "вршовице": "vrsovice", "вршовіце": "vrsovice",
    "страшнице": "strasnice", "страшніце": "strasnice", "либень": "liben", "лібень": "liben",
    "высочаны": "vysocany", "височани": "vysocany", "просек": "prosek", "кобылисы": "kobylisy",
    "кобиліси": "kobylisy", "ходов": "chodov", "стодулки": "stodulky", "стодулкі": "stodulky",
    "коширже": "kosire", "кошірже": "kosire", "мотол": "motol", "вышеград": "vysehrad",
    "вишеград": "vysehrad", "градчаны": "hradcany", "старе место": "stare mesto",
    "старе місто": "stare mesto", "нове место": "nove mesto", "нове місто": "nove mesto",
    "мала страна": "mala strana", "бубенеч": "bubenec", "летняны": "letnany", "летняни": "letnany",
    "чорний мост": "cerny most", "черный мост": "cerny most", "модржаны": "modrany",
    "модржани": "modrany", "бранік": "branik", "браник": "branik", "палмовка": "palmovka",
    "флоренц": "karlin", "хаe": "haje", "гае": "haje", "гає": "haje", "страшков": "strizkov",
}

# станції метро (основи слів, щоб ловити відмінки) → квартал
STATIONS = {
    "vysocansk": "vysocany", "ceskomoravsk": "liben", "palmovk": "palmovka", "florenc": "karlin",
    "krizikov": "karlin", "invalidovn": "karlin", "namesti miru": "vinohrady", "nam. miru": "vinohrady",
    "jiriho z podebrad": "vinohrady", "flora": "vinohrady", "zelivskeho": "vinohrady",
    "strasnick": "strasnice", "skalk": "strasnice", "pavlov": "nove mesto", "karlovo nam": "nove mesto",
    "muzeum": "nove mesto", "mustk": "stare mesto", "mustek": "stare mesto", "staromestsk": "stare mesto",
    "namesti republiky": "stare mesto", "prazskeho povstani": "nusle", "pankrac": "pankrac",
    "budejovick": "michle", "kacerov": "michle", "roztyl": "chodov", "opatov": "chodov", "andel": "smichov",
    "smichovske nadrazi": "smichov", "radlick": "radlice", "jinonic": "jinonice", "hradcansk": "dejvice",
    "dejvick": "dejvice", "borislavk": "veleslavin", "petriny": "brevnov", "vltavsk": "holesovice",
    "nadrazi holesovice": "holesovice", "ladvi": "kobylisy", "kolbenov": "vysocany", "hloubetin": "hloubetin",
    "nadrazi veleslavin": "veleslavin", "lihovar": "smichov", "nove butovice": "stodulky",
    "высочанск": "vysocany", "височанськ": "vysocany", "палмовк": "palmovka", "флоренц": "karlin",
    "анделе": "smichov", "андел": "smichov", "пражского повстания": "nusle", "празького повстання": "nusle",
}

DISPLAY = {
    "stare mesto": "Staré Město", "mala strana": "Malá Strana", "hradcany": "Hradčany", "nove mesto": "Nové Město",
    "vysehrad": "Vyšehrad", "zizkov": "Žižkov", "holesovice": "Holešovice", "letna": "Letná", "bubenec": "Bubeneč",
    "karlin": "Karlín", "liben": "Libeň", "krc": "Krč", "pankrac": "Pankrác", "podoli": "Podolí", "branik": "Braník",
    "hodkovicky": "Hodkovičky", "zabehlice": "Záběhlice", "smichov": "Smíchov", "andel": "Anděl", "kosire": "Košíře",
    "hlubocepy": "Hlubočepy", "zlichov": "Zlíchov", "brevnov": "Břevnov", "stresovice": "Střešovice",
    "veleslavin": "Veleslavín", "ruzyne": "Ruzyně", "vysocany": "Vysočany", "strizkov": "Střížkov",
    "hloubetin": "Hloubětín", "hrdlorezy": "Hrdlořezy", "vrsovice": "Vršovice", "strasnice": "Strašnice",
    "malesice": "Malešice", "hostivar": "Hostivař", "letnany": "Letňany", "cakovice": "Čakovice",
    "cerny most": "Černý Most", "haje": "Háje", "modrany": "Modřany", "kamyk": "Kamýk", "stodulky": "Stodůlky",
    "luziny": "Lužiny", "repy": "Řepy", "zlicin": "Zličín", "horni pocernice": "Horní Počernice",
    "uhrineves": "Uhříněves", "dablice": "Ďáblice",
}

DISTRICT_SCORE = {1: 20, 2: 20, 3: 19, 7: 19, 4: 16, 5: 16, 6: 16, 8: 16, 9: 12, 10: 14}
OUTSIDE_SCORE = 6       # Praha 11–22
UNKNOWN_SCORE = 10      # «Praha» без деталей

DISTRICT_RE = re.compile(r"(?:praha|прага|praga|prague)\s*-?\s*(\d{1,2})\b", re.I)


def detect(*texts: str) -> tuple[str, int | None, int, bool]:
    """Повертає (назва, номер району, бал 0–20, в_межах_критеріїв)."""
    joined = " ".join(t for t in texts if t)
    f = fold(joined)
    low = joined.lower()
    for alias, key in ALIASES.items():
        if alias in low:
            f += " " + key
    for stem, key in STATIONS.items():
        if stem in f or stem in low:
            f += " " + key
    best: tuple[str, int, int] | None = None
    for name, (num, score) in QUARTERS.items():
        if re.search(rf"\b{re.escape(name)}\b", f):
            if best is None or score > best[2]:
                best = (name, num, score)
    m = DISTRICT_RE.search(joined)
    dnum = int(m.group(1)) if m else None
    if best:
        name, num, score = best
        label = DISPLAY.get(name, name.title()) + f" (Praha {dnum or num})"
        return label, dnum or num, score, score >= 10
    if dnum:
        score = DISTRICT_SCORE.get(dnum, OUTSIDE_SCORE)
        return f"Praha {dnum}", dnum, score, dnum <= 10
    if re.search(r"praha|прага|prague", f):
        return "Praha", None, UNKNOWN_SCORE, True
    return "", None, 0, False
