"""Розбір вільного тексту оголошень (чеська / українська / російська / англійська)."""
from __future__ import annotations

import re

from .locality import fold


def _rx(*parts: str) -> re.Pattern:
    # шаблони приводимо до того ж вигляду, що й текст (без діакритики, ї→і, й→и)
    return re.compile("|".join(fold(p) for p in parts), re.I)


# --- прописка / реєстрація адреси ---
REG_NO = _rx(
    r"(neni|nejsou) (urcen\w*|mozn\w*|vhodn\w*) k (prihlaseni|nahlaseni|hlaseni) (k )?(trval|prechodn)",
    r"nelze[^.]{0,40}(trval\w*|prechodn\w*) pobyt", r"(trval\w*|prechodn\w*) pobyt (zde |bohuzel )?(neni mozn|nelze)",
    r"bez (moznosti )?(trvaleho )?(pobytu|prihlaseni|nahlaseni|registrace)",
    r"nelze (se )?(prihlasit|nahlasit|registrovat)", r"(prihlaseni|nahlaseni|trvaly pobyt) (k pobytu )?(neni )?(mozn[eéy]|nelze)",
    r"bez trvaleho", r"no (address )?registration", r"without registration",
    r"без (возможности )?(прописки|регистрац)", r"без (можливості )?(прописки|реєстрац)",
    r"(прописк|регистрац|реєстрац)\w* (нет|немає|невозможн|неможлив)",
)
REG_YES = _rx(
    r"(moznost|lze|mozno|je mozne) .{0,25}(trvaly pobyt|trvaleho pobytu|prihlas|nahlas|registrac)",
    r"trvaly pobyt (je )?(mozny|mozno|lze|ano|ok)", r"prihlaseni k (trvalemu )?pobytu", r"nahlaseni (adresy|pobytu)",
    r"adresa pro (cizinecky|mv|ministerstvo)", r"potvrzeni o (zajisteni )?ubytovani",
    r"address registration", r"(possible|can) .{0,15}regist",
    r"(можно|можлив\w*|можна|есть|є|возможна|с) .{0,15}(прописк|регистрац|реєстрац|прописат)",
    r"(прописк|регистрац|реєстрац)\w* (есть|є|возможн|можлив|да|так)", r"\bс пропиской\b|\bз пропискою\b",
)

# --- кількість мешканців ---
_NOT_ALSO_MEN = r"(?!\s*(nebo|ci|i|a|/|or|and)\s*(muz|chlap|par|student|man|men|male|boy))"

# лише для жінок — нам не підходить за жодних умов
FEMALE_ONLY = _rx(
    r"\b(pro|1|jednu|jedne|hledame|hledam) +((1|jednu|jedne|pracujici|studujici|nekuracku|nekuracce|slusnou|slusne|mladou|mlade|klidnou|klidne) +){0,3}"
    r"(zenu|zene|slecnu|slecne|studentku|studentce|divku|divce|damu|dame|holku|holce)\b" + _NOT_ALSO_MEN,
    r"\bpro (zeny|slecny|studentky|divky|holky)\b" + _NOT_ALSO_MEN,
    r"\b(pro|jednu|1) +(jednu +|1 +)?((nebo|az|ci) +|- *)?(dve|2) +(zeny|slecny|studentky|divky|holky)\b" + _NOT_ALSO_MEN,
    r"для (двух|двоих|двох|1-2) (девуш|девоч|дівчат|дівчин|женщин|жінок)",
    r"\b(pouze|jen|vyhradne) (pro )?(zen|slecn|divk|holk)",
    r"(only )?for (a )?(girl|woman|female)s?\b" + _NOT_ALSO_MEN, r"\b(female|girls?) only\b",
    r"для (девушк|дівчин|женщин|жінк)", r"для одн(ой|ієї) (девушк|дівчин)",
)

# написано «на одного» або односпальне ліжко — залежно від площі це відсів або «спробувати домовитися»
ONE_ONLY = _rx(
    r"pro (jednu|1) (\w+ ){0,2}osob(u|a)\b",
    r"\b(pouze|jen|vyhradne) (pro )?(1|jednoho|jednu)\b(?! *(-|az|nebo|/))",
    r"pro jednotlivce", r"jednoluzkov",
    r"for (one|1|a single) person", r"single (person|occupancy|room|bed)\b", r"only for one",
    r"для (одного|одной|1) (человек|чоловік|особ|людин)", r"для однієї (особи|людини)",
    r"одноместн|одномісн",
)

# прямо дозволено вдвох
TWO_YES = _rx(
    r"pro (2|dve|dva) (\w+ )?(osob|lid)", r"pro (par|paru|pary)\b", r"pro dva\b", r"(dvouluzkov|dvojluzkov)\w* pokoj",
    r"\b(nebo|i|az|max\.?|maximalne) 2 osoby\b", r"\b1 *(-|az|nebo|/) *2 (osob|lid)",
    r"(jednu|jednoho) (az|nebo|ci) (dve|dva)", r"za druhou osobu",
    r"for (2|two) (people|persons)", r"for a couple",
    r"для (двох|двоих|2 )", r"(2|двох|двоих|двое) (человек|людей|осіб|особи)", r"на двоих|на двох",
)

# «для одного або пари»: пара прямо дозволена
ONE_OR_PAIR = _rx(
    r"(jednotliv\w*|(1|jednu) osobu)[ ,]*(nebo|ci|i|a|/|pripadne|nebo pripadne|popripade)? *(pro )?(mlady |mlade )?(par\b|pary|paru)",
)

# здають ліжко / місце в спільній кімнаті
BED_PLACE = _rx(
    r"luzko ve? (\w+ )?(dvou|dvoj|tri|ctyr|vice)luzkov", r"pronajem (luzek|luzka)\b",
    r"койко ?-? ?место", r"ліжко ?-? ?місц", r"место в (\w+ )?комнате", r"місце (в|у) (\w+ )?кімнаті",
)

# ціна залежить від кількості людей
SECOND_SURCHARGE = _rx(
    r"(?:za druhou osobu|dvojit\w* obsazeni[^.]{0,60}?priplatek\w*)[^0-9]{0,12}?(\d{1,2}[ .]?\d{3})(?!\d)",
)
PRICE_PER_PERSON_FOR_TWO = _rx(r"(?:2 osoby|dve osoby)[^0-9]{0,8}?(\d{1,2}[ .]?\d{3}) ?(?:kc)? ?(?:/|za) ?osob")
FEES_PER_PERSON = _rx(r"(?:sluzby|poplatky|zalohy)[^0-9]{0,20}?(\d[ .]?\d{3}|\d{3}) ?(?:kc|,-)? ?(?:/|za|na) ?(?:1 )?osob")

STUDENTS_ONLY = _rx(r"potvrzeni o studiu", r"(pouze|jen|vyhradne) (pro )?studenty(?! (a|i|nebo) )")
PREFER_LOCALS = _rx(r"preferujeme (pouze )?(cechy|cechy a slovaky|ceske)")


def amount(rx: re.Pattern, text: str) -> int | None:
    m = rx.search(norm(text))
    if not m:
        return None
    return int(re.sub(r"\D", "", next(g for g in m.groups() if g)))


# непрямий натяк: спальних місць на двох
DOUBLE_BED = _rx(
    r"manzelsk\w* (postel|luzk)", r"dvouluzkov\w* postel", r"\bdvouluzko\b", r"\b(dve|2x?) (postele|luzka)\b",
    r"double bed|two beds|(king|queen)[- ]size", r"двуспальн|двоспальн|две кровати|два ліжка",
)

# готель / гуртожиток — окреме попередження
HOTEL = _rx(r"na hotelu", r"pokoj\w* (v|na) hotel", r"ubytovn", r"\bhostel", r"общежит|гуртожит|убытовн|убитовн")

_ROOM_AREA_RE = re.compile(fold(
    r"(?:pokoj|комнат|кімнат|room)[^.;\d]{0,35}?(\d{1,2})(?:[.,]\d+)? *(?:m2|m²|m\b|м2|м²|кв)"), re.I)


def room_area(text: str) -> int | None:
    """Площа саме кімнати з тексту (поле area в кімнатах часто означає всю квартиру)."""
    found = [int(m.group(1)) for m in _ROOM_AREA_RE.finditer(norm(text))]
    return min((v for v in found if 5 <= v <= 45), default=None)


# --- тільки для чехів / без іноземців ---
FOREIGN_NO = _rx(
    r"cizinci[^.!?]{0,25}(nevolat|nevolejte|ne volat|nepsat|nepiste)", r"(nevolat|nevolejte)[^.!?]{0,10}cizinc",
    r"necizinc|ne ?cizinc|bez cizincu|nepronajimam(e)? cizinc", r"(pouze|jen) (pro )?(cechy|cesk[eé] obcan)",
    r"no foreigners", r"(без|не для) (иностранц|іноземц|украинц|українц)",
)

# --- короткострокове / попит замість пропозиції ---
SHORT_TERM = _rx(
    r"kratkodob", r"short[- ]term", r"na (1|2|3|jeden|dva) (mesic|tyd)", r"\bairbnb\b",
    r"на (\d|один|одну|два|две|дві|три|пару) (недел|тиж|месяц|місяц)", r"посуточн|подобов",
    r"на \d *[-–—~] *\d (недел|тиж|нед\b|месяц|місяц)",
    r"до \d{1,2}\.\d{1,2}\b.{0,20}(временно|тимчасово)",
)
_SHORT_NEGATED = _rx(
    r"\b(ne|neni|zadn\w+|zakaz\w*|bez|nikoliv|nikoli|nechceme|nepronajim\w*|nejedna se o)\b[^.!?;]{0,40}(kratkodob\w*|airbnb)[^.!?;]*",
    r"(kratkodob\w*|airbnb)[^.!?;]{0,40}(neni mozn\w*|nelze|zakazan\w*|vyloucen\w*|nikoliv|\bne\b)",
)


def short_term_phrase(text: str) -> str:
    """Фраза про короткий строк, без урахування заперечень на кшталт «ne pro Airbnb»."""
    m = SHORT_TERM.search(_SHORT_NEGATED.sub(" ", norm(text)))
    return m.group(0).strip() if m else ""


DEMAND = _rx(
    r"^\s*(#?ищу|#?шукаю|#?шукаємо|#?ищем|hledam|hledame|#?looking for)",
    r"#(ищу|шукаю|hledam|ищем)",
)

# --- меблі ---
FURN_NO = _rx(r"nezarizen|nevybaven|unfurnished|без мебел|без меблів|немебл")
FURN_PART = _rx(r"castecne (zarizen|vybaven)|partly furnished|partially furnished|частично мебл|частково мебл")
FURN_YES = _rx(r"(plne )?zarizen|vybaven[yý]|furnished|меблирован|мебльован|с мебелью|з меблями|є меблі|есть мебель")

# --- що включено в ціну ---
ALL_INCL = _rx(
    r"vse v cene", r"vcetne (vsech )?(energi|poplatk|sluzeb|nakladu)", r"vc\.? (energi|poplatk)",
    r"cena (je )?(vcetne|i s|se) (vsim|energiemi|poplatky)", r"(se|i s) vsim", r"energie v cene",
    r"all[- ]inclusive", r"including (all|utilities|bills)", r"bills included",
    r"вс[её] включено", r"включая (все|комун)", r"включно з (усім|комун)", r"з усіма (платежами|комун)",
    r"со всеми (платежами|комун)", r"(платежи|комунальн\w*|комуналка) включен", r"вкл\.? (все|комун)",
    r"\bвсе вкл", r"з комуналкою|с коммуналкой|с комуналкой",
)
ENERGY_SEPARATE = _rx(
    r"\+ ?energi", r"energie (se )?(plat[ií]|hrad[ií]) (zvlast|samostatne|najemnik)", r"energie zvlast",
    r"elektrin\w* (zvlast|prevod|prepis|na najemnik)", r"(prevod|prepis)\w* energi",
    r"electricity (separately|extra|not included)", r"\+ ?electricity",
    r"электричеств\w* (отдельно|переписыва|по счетчик)", r"електрик\w* (окремо|переписує|за лічильник)",
    r"\+ ?(свет|світло|электр|електр)",
)

# --- застава ---
DEPOSIT_INSTALLMENTS = _rx(
    r"(kauci|kauce) .{0,30}(splatk|rozlozit|rozdelit|po castech)", r"(bez|nulova) kauc",
    r"(deposit|kauce) (in|ve) (installments|splatkach)", r"no deposit",
    r"(залог|депозит|кауце|кауц\w*) .{0,25}(частями|частинами|розстроч|рассроч|в два|у два)",
    r"без (залога|депозита|кауце|застави)",
)
NO_DEPOSIT = _rx(r"(bez|nulova) kauc", r"no deposit", r"без (залога|депозита|кауце|застави)")

# --- агентство ---
AGENCY_TXT = _rx(
    r"\bprovize\b", r"realitni kancelar|\brk\b", r"commission", r"комисси|комісі", r"риелтор|ріелтор|агентств",
)

PER_PERSON = _rx(
    r"(na|za|/) ?osob", r"per person", r"/ ?person", r"(с|з|за|на) (человек|людин|особ|чел)",
    r"/ ?(чел|особ)",
)

ROOM_TXT = _rx(r"\bpokoj\b|spolubydl|\broom\b|flatshare|комнат[ау]\b|кімнат[ау]\b|подселени|койко")

DISP_RE = re.compile(r"\b([1-6])\s*\+\s*(kk|кк|1)\b", re.I)
GARSON_RE = re.compile(r"garsoni|garsonka|студи[яю]|studio", re.I)

PRICE_RE = re.compile(
    r"(?<![\d.,])(?:(\d{1,2}(?:[  .,]\d{3})|\d{4,5})(?!\d)"
    r"|(\d{1,3}(?:[.,]\d)?)(?:k|\s?(?:к|тис|тыс))(?![a-zа-яіє]))"
    r"\s*(?:,-|kc|czk|крон|кр\b|€|eur)?",
    re.I,
)


def norm(text: str) -> str:
    """Латиниця без діакритики; кирилиця лишається як є (fold не чіпає її літер, крім й→и)."""
    return fold(text)


def find(rx: re.Pattern, text: str) -> bool:
    return bool(rx.search(norm(text)))


def quote(rx: re.Pattern, text: str) -> str:
    """Фраза, яка спрацювала (без діакритики), щоб рішення бота можна було перевірити."""
    m = rx.search(norm(text))
    return m.group(0).strip() if m else ""


def disposition_from_text(text: str) -> str:
    m = DISP_RE.search(text)
    if m:
        return f"{m.group(1)}+{'1' if m.group(2) == '1' else 'kk'}"
    if GARSON_RE.search(text):
        return "garsoniéra"
    if ROOM_TXT.search(norm(text)):
        return "pokoj"
    return ""


_CTX_DEPOSIT = re.compile(r"kauc|jistot|vratn|deposit|залог|депозит|кауц|застав", re.I)
_CTX_COMMISSION = re.compile(r"proviz|commission|комисс|коміс|вознагражд|винагород|агентск|агентськ", re.I)
_CTX_FEES = re.compile(r"poplat|sluzb|energi|zaloh|utilit|bills|платеж|комун|услуг|послуг|енерг|энерг|коммун|сервис", re.I)
_CTX_RENT = re.compile(r"cena|najem|najemne|rent|price|ціна|цена|аренда|оренда|стоимость|вартість|/ ?mes|/ ?міс|/ ?мес|month", re.I)


def _last(rx: re.Pattern, s: str) -> int:
    """Позиція кінця останнього збігу (-1, якщо немає)."""
    pos = -1
    for m in rx.finditer(s):
        pos = m.end()
    return pos


def parse_prices(text: str) -> dict:
    """Шукає в тексті оренду, платежі, заставу, комісію. Повертає dict з int або None."""
    out = {"rent": None, "fees": None, "deposit": None, "commission": None, "per_person": False, "eur": False}
    t = norm(text)
    for m in PRICE_RE.finditer(t):
        if m.group(1):
            val = int(re.sub(r"\D", "", m.group(1)))
        else:
            val = int(float(m.group(2).replace(",", ".")) * 1000)
        tail = m.group(0).lower()
        if "€" in tail or "eur" in tail:
            out["eur"] = True
            val *= 25
        if not (1000 <= val <= 120000):
            continue
        before = t[max(0, m.start() - 35): m.start()]
        after = t[m.end(): m.end() + 25]
        # рік / телефон / площа — пропускаємо
        if re.search(r"m2|m²|м2|кв\.?\s*м|metr", after[:6]) or (2000 <= val <= 2035 and not tail.strip().endswith(("kc", "kč", "czk", ",-"))):
            continue
        ctx = before[-22:]
        near_before, near_after = before[-20:], after[:18]
        if _CTX_DEPOSIT.search(ctx):
            out["deposit"] = out["deposit"] or val
        elif _CTX_COMMISSION.search(ctx):
            out["commission"] = out["commission"] or val
        elif val < 10000 and (
            _last(_CTX_FEES, near_before) > _last(_CTX_RENT, near_before)
            or (out["rent"] is not None and _CTX_FEES.search(near_after) and not _CTX_RENT.search(near_after[:8]))
        ):
            out["fees"] = (out["fees"] or 0) + val
        elif out["rent"] is None and val >= 3000:
            out["rent"] = val
            if PER_PERSON.search(after[:20]) or PER_PERSON.search(before[-12:]):
                out["per_person"] = True
    return out


# --- контакти ---
PHONE_RE = re.compile(
    r"(?<![\d+])(?:(?:\+|00)\s?(420|421|380)[\s.-]?)?([2-79]\d{2})[\s.-]?(\d{3})[\s.-]?(\d{3})(?!\d)"
)
TG_USER_RE = re.compile(r"(?<![\w@])@([A-Za-z][A-Za-z0-9_]{4,31})\b")


def format_phone(cc: str | None, a: str, b: str, c: str) -> str:
    return f"+{cc or '420'} {a} {b} {c}"


UA_PHONE_RE = re.compile(r"(?<![\d])(?:\+|00)?380[\s.-]?\(?(\d{2})\)?[\s.-]?(\d{3})[\s.-]?(\d{2})[\s.-]?(\d{2})(?!\d)")


def extract_phone(text: str) -> str | None:
    """Чеський (+420) / словацький / український номер з тексту."""
    m = UA_PHONE_RE.search(text or "")
    if m:
        return "+380 {} {} {} {}".format(*m.groups())
    for m in PHONE_RE.finditer(text or ""):
        cc, a, b, c = m.groups()
        if cc is None and a[0] not in "67" and not re.search(r"tel|тел|☎|📞|phone|mob|kontakt|контакт", text[max(0, m.start() - 25):m.start()], re.I):
            continue  # без коду країни беремо лише мобільні (6xx, 7xx) або з підписом «tel»
        return format_phone(cc, a, b, c)
    return None


def extract_tg_user(text: str, skip: set[str] = frozenset()) -> str | None:
    for m in TG_USER_RE.finditer(text or ""):
        u = m.group(1)
        if u.lower() not in skip and not u.lower().endswith("bot"):
            return "@" + u
    return None


def find_phone_in_json(obj, depth: int = 0) -> str | None:
    """Шукає телефон у будь-якій вкладеній структурі JSON (ключі phone/telefon/phones)."""
    if depth > 8 or obj is None:
        return None
    if isinstance(obj, dict):
        if "number" in obj and ("code" in obj or "type" in obj):
            p = extract_phone(f"+{obj.get('code') or '420'} {obj['number']}")
            if p:
                return p
        for k, v in obj.items():
            kl = str(k).lower()
            if ("phone" in kl or "telefon" in kl) and isinstance(v, (str, int)):
                p = extract_phone("tel " + str(v))
                if p:
                    return p
        for v in obj.values():
            p = find_phone_in_json(v, depth + 1)
            if p:
                return p
    elif isinstance(obj, list):
        for v in obj[:10]:
            p = find_phone_in_json(v, depth + 1)
            if p:
                return p
    return None
