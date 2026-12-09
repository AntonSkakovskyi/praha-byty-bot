"""Розбір вільного тексту оголошень (чеська / українська / російська / англійська)."""
from __future__ import annotations

import re
from datetime import date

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
    r"adresa pro (cizinecky|mv|ministerstvo)", r"potvrzeni o (zajisteni )?(ubytovani|pobytu)",
    r"(s|se) trvalym prihlasenim", r"trvale bydliste (je )?(mozn|lze)", r"bez problem\w* .{0,20}(trval|prihlas)",
    r"address registration", r"(possible|can) .{0,15}regist",
    r"(можно|можлив\w*|можна|есть|є|возможна|с) .{0,15}(прописк|регистрац|реєстрац|прописат)",
    r"(прописк|регистрац|реєстрац)\w* (есть|є|возможн|можлив|да|так)", r"\bс пропиской\b|\bз пропискою\b",
    r"(прописк|регистрац|реєстрац)\w* (\w+ )?(предоставля|даю|даем|дамо|дадим|надаю|надаєм|оформ)",
    r"(предоставля\w*|даю|даем|дамо|дадим|надаю|надаємо|оформлю|оформим|оформимо) (\w+ )?(прописк|регистрац|реєстрац)",
)
# заперечення поруч із темою прописки в ТОМУ САМОМУ реченні перемагає будь-який позитив
_REG_NEG_WORD = (r"(\bneni\b(?! (potreba|nutn\w*|problem))|\bnelze\b|neposkytuj\w*|bohuzel|nebytov\w*|atelier\w*"
                 r"|\bnemozn\w*|\bnejde\b|\bnepodporuj\w*|\bnedovoluj\w*)")
_REG_TOPIC = r"(trval\w*|prechodn\w* pobyt\w*|prihlas\w*|nahlas\w*|bydlist\w*|adres\w* (pobytu|pro)|registrac\w*)"
REG_NEG = re.compile(
    _REG_NEG_WORD + r"[^.!?;]{0,70}?" + _REG_TOPIC + "|" + _REG_TOPIC + r"[^.!?;]{0,70}?" + _REG_NEG_WORD, re.I)
# паркувальна зона: «trvalé bydliště» там про паркувальну картку, а не про житло
PARKING_CTX = _rx(r"parkov|parkovac|(modr|zelen|fialov)\w* zon|rezidentn")
# вимога до ОРЕНДАРЯ мати trvalý pobyt: тимчасовий захист її не виконує
REQUIRES_PR = _rx(
    r"s trvalym pobytem (v|na uzemi) (cr\b|ceske republi\w*|cesku)",
    r"(podminkou|podminka|vyzadujeme|vyzaduje se|nutny|nutnost)[^.!?;]{0,30}trval\w* pobyt\w* v (cr\b|ceske|cesku)",
)
_SENTENCE = re.compile(r"[.!?;\n]+")


def _sentences(text: str) -> list[str]:
    # ділимо ДО fold: він склеює переноси рядків
    return [s for s in (norm(x) for x in _SENTENCE.split(text or "")) if s]


def registration(text: str) -> tuple[str, str]:
    """Прописка: ("no" | "yes" | "unknown", фраза). Перевіряє по реченнях; заперечення в реченні перемагає."""
    yes = ""
    for s in _sentences(text):
        if PARKING_CTX.search(s):
            continue
        m = REG_NEG.search(s) or REG_NO.search(s)
        if m:
            return "no", m.group(0).strip()
        m = REG_YES.search(s)
        if m and not yes:
            yes = m.group(0).strip()
    return ("yes", yes) if yes else ("unknown", "")


def requires_permanent_residence(text: str) -> str:
    """Фраза, де від орендаря вимагають trvalý pobyt v ČR (або "")."""
    for s in _sentences(text):
        if not PARKING_CTX.search(s):
            m = REQUIRES_PR.search(s)
            if m:
                return m.group(0).strip()
    return ""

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

# прямо й категорично «лише одна особа» — відсів незалежно від площі (на відміну від м'якого «vhodné pro jednu»)
ONE_STRICT = _rx(
    r"\b(vyhradne|pouze|jen|vylucne|vyslovne) (pro )?(jednu|1|jednoho|jedine) (\w+ ){0,2}(osob\w*|clovek\w*|najemnik\w*)",
    r"urcen\w* (vyhradne|pouze|jen|vylucne) pro (jednu|1|jednoho)\b",
    r"(только|лише|тільки|исключительно|виключно) (для )?(одного|одной|однієї|1) (человек|чоловік|особ|людин)",
    r"(only|strictly) (for )?(one|1|a single) (person|tenant)",
)

# прямо дозволено вдвох
TWO_YES = _rx(
    r"pro (2|dve|dva) (\w+ )?(osob|lid)", r"pro (par|paru|pary)\b", r"pro dva\b", r"(dvouluzkov|dvojluzkov)\w* pokoj",
    r"\b(nebo|i|az|max\.?|maximalne) 2 osoby\b", r"\b1 *(-|az|nebo|/) *2 (osob|lid)",
    r"(jednu|jednoho) (az|nebo|ci) (dve|dva)", r"za druhou osobu",
    r"for (2|two) (people|persons)", r"for a couple",
    r"для (двох|двоих|2 )", r"(2|двох|двоих|двое) (человек|людей|осіб|особи)", r"на двоих|на двох",
    # знайдено в реальних постах 30.11–05.12: «максимально для пары», «для 2х человек», «двухместная»
    r"(для|на) (пары|пари|пару|парі|двоих|двоє|двое)\b",
    r"(для|на|до|максимум|максимально|макс\.?) (двух|двох|двоих|2) ?-?(х|ох|ух)? (человек|людей|осіб|особ|чел\b|жильц|мешканц)",
    r"(максимум|максимально|макс\.?|не более|не більше) (для )?(двух|двох|двоих|2)\b",
    r"(можно|можна|подойдет|подходит|підійде|підходить|можливо) (\w+ ){0,2}(вдвоем|удвох|вдвох|паре|парі|двоим|двом)\b",
    r"семейн\w* пар|сімейн\w* пар", r"двухместн|двомісн",
    r"pro (dvojici|dvojice|manzele|manzelsky par|pary)\b",
    r"suitable for (a )?couples?", r"couples? (are )?(welcome|ok|allowed)",
    r"(up to|max\.?|maximum) (2|two) (people|persons|tenants)",
)

# «для одного або пари»: пара прямо дозволена
ONE_OR_PAIR = _rx(
    r"(jednotliv\w*|(1|jednu) osobu)[ ,]*(nebo|ci|i|a|/|pripadne|nebo pripadne|popripade)? *(pro )?(mlady |mlade )?(par\b|pary|paru)",
    # «Для одного человека или для пары», «подходит для 1 или 2 человек», «для однієї особи або пари»
    r"для (одного|одной|однієї|1)( человека| людини| особи| чоловіка| жильца)?[ ,]*(или|або|чи|либо) *"
    r"(для )?(пары|пари|пару|двоих|двох|двух|2)\b",
    r"(одного|одной|однієї|1) (человека|людини|особи|чоловіка|жильца)[ ,]*(или|або|чи|либо) *(для )?(пары|пари|пару|двоих|двох|двух)\b",
    r"\b1 ?[-–/] ?2 (человек|людей|осіб|особ|чел\b)",
    r"(single|individual|one person)[ ,]*(or|/) *(a )?(couple|two)\b", r"\b1 ?(-|or|/) ?2 (people|persons)",
)

# прикметник «велика / простора кімната» — для «на одного» це привід домовлятися, навіть без площі
BIG_ROOM_WORD = _rx(
    r"(больш|просторн|велик|простор|velk|prostorn|large|spacious|big)\w* (\w+ )?(комнат|кімнат|pokoj|room)",
)

# здають ліжко / місце в спільній кімнаті
BED_PLACE = _rx(
    r"luzko ve? (\w+ )?(dvou|dvoj|tri|ctyr|vice)luzkov", r"pronajem (luzek|luzka)\b",
    r"(два|2|двое|двоє) (человека|людини|особи) (в|у) (каждой |кожній )?(комнате|кімнаті)",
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


# --- платежі, вказані словами ---
FEES_STATED = _rx(
    r"(?:poplatky|sluzby|zalohy)(?: na \w+(?: a \w+)?)?(?: (?:vcetne|vc\.?) \w+(?: a \w+)?)?(?: jsou| cini| ve vysi| je| ?:)+ *"
    r"(\d{1,2}[ .]?\d{3}|\d{3,4})(?![0-9])",
)
# платежі (окремо від оренди) вже містять електрику / енергії
FEES_INCL_ENERGY = _rx(
    r"(poplatk\w*|popl\.|zaloh\w*|sluzb\w*)( jsou| je)? (vcetne|vc\.?) (zaloh na )?(elektri|energi)",
    r"poplatk\w* jsou souctem[^.]{0,60}(elektri|energi)",
)

# --- в одному оголошенні кілька кімнат: ціна саме тієї, що на двох ---
_NOT_DEPOSIT_GAP = r"(?:(?!kauc|jistot|deposit|pokoj pro)[^|]){0,50}?"
ROOM_FOR_TWO_PRICE = _rx(
    r"(?:dvouluzkov|dvojluzkov)\w* pokoj" + _NOT_DEPOSIT_GAP + r"(?<![0-9])(\d{2}[ .]?\d{3}) ?(?:kc|,-)",
    r"pokoj pro (?:dvojici|par\b|dva\b|2 osoby|dve osoby)" + _NOT_DEPOSIT_GAP + r"(?<![0-9])(\d{2}[ .]?\d{3}) ?(?:kc|,-)",
)

# --- комісія ---
# «без комісії», «RK nevolat»: ці фрази не повинні робити з власника агентство
COMMISSION_DENIED = _rx(
    r"(bez|zadn\w+|neplatite|nehradite|neuctujeme|neuctuji) +(zadn\w+ +)?(provize|provizi)( +(rk|realitni\w*( kancelar\w*)?))?"
    r"(?! +(pro|od) +(majitel|pronajimatel|vlastnik))",
    r"(provize|provizi)( rk)? +(neplati\w*|nehradi\w*|neuctuj\w*)",
    r"no (agency )?(commission|fee)\b", r"without commission", r"без (комисси|комісі)\w*",
)
_AGENCY_NOT_WELCOME = _rx(
    r"(rk|realitni kancelar\w*|realitk\w*)[^.!?]{0,20}(nevolat|nevolejte|nepsat|nepiste|ne volat)",
    r"(nevolat|nevolejte|ne volat|nepiste) +(prosim +)?(rk\b|realit\w*)", r"bez (rk\b|realitk\w*|realitni kancelar\w*)",
)
_GAP = r"(?:(?!kauc|jistot|deposit|залог|депозит|кауц|застав)[^.!?;0-9]){0,70}?"
_RENT_WORD = r"(?: )*(?:x )?(?:mesicni\w* |cisteho |hrubeho )?(?:najm|najem|month\w* (?:of )?rent|rent|аренд|оренд|месяч|місяч)\w*"
_COMMISSION_IN_RENTS = re.compile(
    fold(r"(?:provize|provizi|odmena rk|odmena za zprostredkovani|commission|комисси|комісі)") + _GAP
    + r"(?<![0-9])(?P<n>" + fold(r"jeden a pul|jednoho a pul|1[.,]5|poloviny|polovina|50 ?%|100 ?%|jednoho|jeden|jedno|one|одного|один|одна|dvou|two|1|2")
    + r")" + fold(_RENT_WORD) + r"(?P<vat> *\(?(?:\+|plus) *(?:\d{2} ?% *)?dph)?",
    re.I,
)
_RENTS = {fold(k): v for k, v in {
    "jeden a pul": 1.5, "jednoho a pul": 1.5, "1,5": 1.5, "1.5": 1.5, "poloviny": 0.5, "polovina": 0.5,
    "50%": 0.5, "50 %": 0.5, "dvou": 2, "two": 2, "2": 2}.items()}


def strip_commission_denials(text: str) -> str:
    return _AGENCY_NOT_WELCOME.sub(" ", COMMISSION_DENIED.sub(" ", norm(text)))


def commission_in_rents(text: str) -> tuple[float, str]:
    """«Provize ve výši jednoho nájmu + DPH» -> (1.21, фраза). Без суми в тексті інакше її не видно."""
    m = _COMMISSION_IN_RENTS.search(strip_commission_denials(text))
    if not m:
        return 0.0, ""
    months = _RENTS.get(m.group("n").strip(), 1.0)
    return months * (1.21 if m.group("vat") else 1.0), m.group(0).strip()


# --- дата заїзду словами ---
_MONTHS = ["ledna", "unora", "brezna", "dubna", "kvetna", "cervna", "cervence", "srpna", "zari", "rijna",
           "listopadu", "prosince"]
_FROM = r"(?:voln[yaeo]\w*|k nastehovani|nastehovani(?: je)?(?: mozne)?)(?: je)?(?: mozne)? od "
_FROM_WORD = re.compile(_FROM + r"(?:(\d{1,2})\. ?)?(" + "|".join(_MONTHS) + r")\b(?: (20\d\d))?")
_FROM_NUM = re.compile(_FROM + r"(\d{1,2})\. ?(\d{1,2})\.(?: ?(20\d\d))?")


def available_from_text(text: str, today: date | None = None) -> str | None:
    today = today or date.today()
    t = norm(text)
    m = _FROM_WORD.search(t)
    if m:
        day, month, year = int(m.group(1) or 1), _MONTHS.index(m.group(2)) + 1, m.group(3)
    else:
        m = _FROM_NUM.search(t)
        if not m:
            return None
        day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
    try:
        d = date(int(year or today.year), month, day)
        if not year and (today - d).days > 60:  # «od ledna» восени — це вже наступний рік
            d = d.replace(year=d.year + 1)
    except ValueError:
        return None
    return d.isoformat()


_AREA_RE = re.compile(r"(?<![0-9.,])(\d{2,3})(?:[.,]\d+)? ?(?:m2|m²)", re.I)


def flat_area(text: str) -> int | None:
    """Площа квартири з тексту, коли окремого поля немає (Bazoš)."""
    return next((v for v in (int(x) for x in _AREA_RE.findall(text or "")) if 12 <= v <= 150), None)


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
    r"(?:pokoj|комнат|кімнат|room)[^.;\d]{0,35}?(\d{1,2})(?:[.,]\d+)?\+? *(?:m2|m²|m\b|м2|м²|кв)"), re.I)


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
    r"kratkodob", r"short[- ]term", r"краткосрочн|короткостроков", r"na (1|2|3|jeden|dva) (mesic|tyd)", r"\bairbnb\b",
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


# «Hledáme nájemníka / pár / spolubydlící» пише власник — це пропозиція, а не запит
_SEEKING_TENANT = r"(?! +(\w+ +){0,3}(najemni\w*|najemc\w*|spolubydl\w*|par\b|paru\b|osob\w*|zajemc\w*|nekurak\w*))"
# кемпінги / табори / дачні будиночки — не житло для довгої оренди
CAMP = _rx(r"\bkemp(u|y|ech|em|ink\w*)?\b", r"\bcamping\b", r"areal[^.!?]{0,60}zimni\w* rezim\w*",
           r"\bchat(ka|ky|ku|ce|ek|kach)\b", r"кемпінг|кемпинг")
# міські конкурси на житло (обálková metoda, podání přihlášek) — не звичайна оренда
HOUSING_CONTEST = _rx(r"\bsoutez\w*", r"podani prihlas\w*", r"obalkov\w* metod\w*")

DEMAND = _rx(
    r"^\s*(#?ищу|#?шукаю|#?шукаємо|#?ищем|#?looking for)", r"^\s*(hledam|hledame)\b" + _SEEKING_TENANT,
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
# речення про заставу: «Kauce 1 měsíční nájem včetně poplatků» — це про заставу, а не про те, що оренда «з усім»
_DEPOSIT_CLAUSE = re.compile(fold(r"(kauc|jistot|vratn|deposit|залог|депозит|кауц|застав)[^!?;|]{0,50}"), re.I)
# «+ poplatky 4 900», «+ služby», «+ energie» — платежі прямо понад оренду
FEES_ON_TOP = _rx(r"\+ ?(poplatk|popl\.|sluzb|zaloh|energi|elektri|utilit|bills)", r"\+ ?(комун|коммун|платеж|енерг|энерг)")
# «kauce 1 měsíční nájem (včetně poplatků)» / «kauce ve výši dvou nájmů»
DEPOSIT_MONTHS = _rx(
    r"(?:kauc\w*|jistot\w*)(?: (?:ve vysi|cini|je|:))*[ :]*(1|2|3|jeden|jedna|jednoho|jedno|dva|dve|dvou|tri|trech)"
    r" ?(?:x )?(?:mesicni\w* )?(?:najm|najem|mesic)\w*( (?:vcetne|vc\.?|i s|se) (?:poplatk|sluzeb|zaloh|energi))?",
)
_MONTHS_WORDS = {"1": 1, "jeden": 1, "jedna": 1, "jednoho": 1, "jedno": 1, "2": 2, "dva": 2, "dve": 2, "dvou": 2,
                 "3": 3, "tri": 3, "trech": 3}


def without_deposit_clauses(text: str) -> str:
    """Текст без слів, що йдуть одразу після «kauce / залог» (до ~50 символів, у межах рядка)."""
    lines = " | ".join(norm(x) for x in (text or "").split("\n"))
    return _DEPOSIT_CLAUSE.sub(" ", lines)


def deposit_in_months(text: str) -> tuple[int, bool]:
    """(скільки місячних орендна застава, чи разом із платежами); (0, False), якщо не сказано."""
    m = DEPOSIT_MONTHS.search(norm(text))
    if not m:
        return 0, False
    return _MONTHS_WORDS.get(m.group(1), 0), bool(m.group(2))


NO_DEPOSIT = _rx(r"(bez|nulova) kauc", r"no deposit", r"без (залога|депозита|кауце|застави)")

# --- агентство ---
AGENCY_TXT = _rx(
    r"\bprovize\b", r"realitni kancelar|\brk\b", r"commission", r"комисси|комісі", r"риелтор|ріелтор|агентств",
    r"vam zprostredkuje", r"zprostredkujeme (vam )?pronajem", r"dumrealit", r"realitni (makler|spolecnost)",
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
_CTX_FEES = re.compile(r"popl\.|poplat|sluzb|energi|zaloh|utilit|bills|платеж|комун|услуг|послуг|енерг|энерг|коммун|сервис", re.I)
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
