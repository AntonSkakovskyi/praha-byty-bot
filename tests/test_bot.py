from bot import analyze, config, locality, notify, textparse as tp
from bot.models import Listing
from bot.sources import bazos, bezrealitky, telegram

CFG, CFG_ERRORS = config.load("config.yaml")


def L(**kw):
    base = dict(id="x:1", source="bezrealitky", url="https://example.com")
    base.update(kw)
    return Listing(**base)


# ---------- текст ----------
def test_prices_czech():
    p = tp.parse_prices("Nájemné 15 000 Kč + poplatky 3 500 Kč, vratná kauce 30 000 Kč, bez provize.")
    assert p["rent"] == 15000 and p["fees"] == 3500 and p["deposit"] == 30000


def test_prices_russian_tg():
    p = tp.parse_prices("Месячная аренда: 29 990 Kc/мес\nЗалог: 50 000 Kc\nАгентское вознаграждение: 35 000 Kč\nПлатежи: 5 010")
    assert p["rent"] == 29990 and p["deposit"] == 50000 and p["commission"] == 35000 and p["fees"] == 5010


def test_prices_per_person():
    p = tp.parse_prices("Кімната для двох, 9 500 Kč з особи, все включено")
    assert p["rent"] == 9500 and p["per_person"]


def test_registration_signals():
    assert tp.find(tp.REG_YES, "Možnost trvalého pobytu.")
    assert tp.find(tp.REG_YES, "можна прописатися")
    assert tp.find(tp.REG_NO, "Pronájem bez možnosti trvalého pobytu")
    assert tp.find(tp.REG_NO, "без прописки")
    assert not tp.find(tp.REG_YES, "Krásný byt u metra")


def test_two_people_signals():
    assert tp.find(tp.TWO_NO, "Byt je vhodný pouze pro jednu osobu")
    assert tp.find(tp.TWO_NO, "Кімната для дівчини")
    assert tp.find(tp.TWO_YES, "vhodné pro pár nebo 2 osoby")
    assert tp.find(tp.TWO_YES, "для двох людей")


def test_all_inclusive():
    assert tp.find(tp.ALL_INCL, "Cena včetně energií a internetu")
    assert tp.find(tp.ALL_INCL, "9500 с человека, всё включено")
    assert tp.find(tp.ENERGY_SEPARATE, "15 000 Kč + energie")


def test_short_term_and_demand():
    assert tp.find(tp.SHORT_TERM, "Krátkodobý pronájem na 2 měsíce")
    assert tp.find(tp.DEMAND, "#ищу квартиру 1+kk до 18000")


# ---------- район ----------
def test_locality():
    name, d, score, ok = locality.detect("Praha 3 - Žižkov")
    assert d == 3 and score >= 18 and ok
    name, d, score, ok = locality.detect("квартира на Смихове, 5 хв до метро")
    assert "Smíchov" in name and ok
    name, d, score, ok = locality.detect("Praha 14 - Černý Most")
    assert not ok


# ---------- оцінка ----------
def test_good_owner_flat_scores_high():
    l = L(title="Pronájem 1+kk 30 m²", disposition="1+kk", rent=14500, fees=2500, energy_included=True,
          agency=False, furnished="yes", deposit=14500, quarter="Vršovice", district="Praha 10",
          description="Možnost trvalého pobytu. Vhodné pro 2 osoby.")
    analyze.analyze(l, CFG)
    assert l.reject is None, l.reject
    assert l.total == 17000 and l.score >= 85
    assert l.signals["registration"] == "yes"


def test_energy_estimate_added():
    l = L(disposition="1+kk", rent=15000, fees=3000, agency=False, quarter="Nusle", description="")
    analyze.analyze(l, CFG)
    assert l.total == 15000 + 3000 + CFG["budget"]["energy_estimate"]


def test_reject_no_registration():
    l = L(disposition="1+1", rent=12000, fees=2000, agency=False, quarter="Karlín",
          description="Bez možnosti přihlášení k trvalému pobytu.")
    analyze.analyze(l, CFG)
    assert l.reject and "прописки" in l.reject


def test_reject_too_expensive():
    l = L(disposition="1+kk", rent=21000, fees=3000, agency=False, quarter="Vinohrady")
    analyze.analyze(l, CFG)
    assert l.reject and "дорого" in l.reject


def test_over_budget_only_if_exceptional():
    l = L(disposition="1+kk", rent=18500, fees=2500, energy_included=True, agency=False, furnished="yes",
          quarter="Vinohrady", description="Kauci lze rozložit do splátek. Možnost trvalého pobytu.")
    analyze.analyze(l, CFG)  # 21 000 разом, але все інше ідеально
    assert l.reject is None and any("над бюджетом" in w for w in l.warnings)


def test_room_for_woman_rejected():
    l = L(source="tg:@x", disposition="pokoj", is_room=True, rent=10000, district="Praha",
          description="Сдается комната для девушки на Жижкове, 10 000 Kč всё включено")
    analyze.analyze(l, CFG)
    assert l.reject


# ---------- парсери ----------
def test_bezrealitky_normalize():
    a = {"id": "123", "uri": "123-nabidka", "title": None, "type": "MANUAL_BZR_MAJITEL_PRONAJEM",
         "disposition": "DISP_1_KK", "surface": 28, "price": 14000, "charges": 3000, "serviceCharges": 1500,
         "utilityCharges": 1500, "deposit": 28000, "fee": 0, "currency": "CZK",
         "address": "Koněvova, Praha 3 - Žižkov", "cityDistrict": "Praha 3", "equipped": "VYBAVENY",
         "description": "Hezký byt", "availableFrom": 1765584000, "roommate": False, "reserved": False, "broker": None}
    l = bezrealitky.normalize(a)
    assert l.disposition == "1+kk" and l.fees == 3000 and l.energy_included and l.agency is False
    assert l.quarter == "Žižkov" and l.furnished == "yes" and l.available_from.startswith("2025-12")


TG_HTML = """
<div class="tgme_widget_message" data-post="sosedi_prague/16200"><div class="tgme_widget_message_text">
Сдается 1+kk возле метро Vysočanská, Praha 9<br>Ровно для 2 человек<br>9 500 Kč/месяц с человека всё включено + интернет<br>Депозит 12 500 Kč<br>Есть прописка
</div></div>
<div class="tgme_widget_message" data-post="sosedi_prague/16201"><div class="tgme_widget_message_text">#ищу квартиру 1+kk в Праге до 18 000, двое парней, без животных</div></div>
"""


def test_telegram_parse_and_analyze():
    items = telegram.parse_channel(TG_HTML, "sosedi_prague")
    assert len(items) == 2
    a, b = items
    assert a.rent == 19000 and a.deposit == 12500 and a.disposition == "1+kk"
    analyze.analyze(a, CFG)
    assert a.reject is None, a.reject
    assert a.signals["registration"] == "yes" and a.signals["two"] == "yes" and a.total == 19000
    analyze.analyze(b, CFG)
    assert b.reject and "шукаю" in b.reject


BAZOS_HTML = """
<div class="inzeraty inzeratyflex"><div class="inzeratynadpis">
<h2 class="nadpis"><a href="/inzerat/198765432/pronajem-bytu-11-praha-4-nusle.php">Pronájem bytu 1+1, Praha 4 - Nusle</a></h2>
<div class="popis">Pronajmu byt 1+1 40 m2 po rekonstrukci, zařízený. Nájem 13 000 Kč + poplatky 3 000 Kč.</div></div>
<div class="inzeratycena"><b>13 000 Kč</b></div><div class="inzeratylok">Praha 4<br>140 00</div></div>
"""


def test_bazos_parse():
    items = bazos.parse_list(BAZOS_HTML)
    assert len(items) == 1
    l = items[0]
    assert l.id == "bazos:198765432" and l.rent == 13000 and l.disposition == "1+1"
    analyze.analyze(l, CFG)
    assert l.reject is None, l.reject
    assert l.total == 13000 + 3000 + CFG["budget"]["energy_estimate"]


def test_main_flow_dry_run(monkeypatch, tmp_path, capsys):
    from bot import main, store
    from bot.sources import sreality, ulovdomov

    monkeypatch.setattr(store, "PATH", str(tmp_path / "state.json"))
    good = L(id="bezrealitky:1", title="Pronájem bytu 1+kk 30 m²", disposition="1+kk", rent=14000, fees=3000,
             energy_included=True, agency=False, furnished="yes", quarter="Žižkov", district="Praha 3",
             description="Možnost trvalého pobytu.")
    agency = L(id="bezrealitky:2", disposition="1+kk", rent=14000, agency=True, quarter="Žižkov")
    monkeypatch.setattr(bezrealitky, "fetch", lambda m: [good, agency])
    monkeypatch.setattr(sreality, "fetch", lambda m: (_ for _ in ()).throw(RuntimeError("API down")))
    monkeypatch.setattr(ulovdomov, "fetch", lambda m: [])
    monkeypatch.setattr(bazos, "fetch", lambda m: [])
    monkeypatch.setattr(telegram, "fetch_channel", lambda ch: telegram.parse_channel(TG_HTML, ch) if ch == "sosedi_prague" else [])

    main.run(dry_run=False)  # без токена notify друкує в консоль
    out = capsys.readouterr().out
    assert "Бот запущено" in out and "sreality: помилка" in out
    assert "bezrealitky.cz" in out or "Bezrealitky" in out
    assert out.count("[кнопка:") == 2  # квартира з bezrealitky + пост із Telegram

    # другий запуск: нічого нового не надсилає
    main.run(dry_run=False)
    out2 = capsys.readouterr().out
    assert "[кнопка:" not in out2


def test_agency_only_if_great():
    great = L(disposition="1+kk", rent=15000, fees=2500, energy_included=True, agency=True, commission=15000,
              furnished="yes", deposit=15000, quarter="Vinohrady", district="Praha 2",
              description="Možnost trvalého pobytu.")
    analyze.analyze(great, CFG)
    assert great.reject is None, great.reject
    assert any("комісія" in w for w in great.warnings)
    assert great.signals["move_in"] == 17500 + 15000 + 15000

    meh = L(disposition="1+kk", rent=16500, fees=2500, energy_included=True, agency=True,
            furnished="no", quarter="Kobylisy", district="Praha 8")
    analyze.analyze(meh, CFG)
    assert meh.reject and "агентство" in meh.reject



def test_shipped_config_is_valid():
    assert CFG_ERRORS == []


def test_config_errors_reported(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("budget:\n  max_total: 20 000\n  energy: 5\nsearch:\n  furnished: maybe\n  districts: [1, 30]\n"
                 "weights:\n  price: 50\n", encoding="utf-8")
    cfg, errs = config.load(str(p))
    text = " ".join(errs)
    assert "max_total" in text and "energy" in text and "furnished" in text and "districts" in text
    assert "сума" in text  # ваги не дають 100
    assert cfg["budget"]["max_total"] == 20000 and cfg["search"]["furnished"] == "any"


def test_config_broken_yaml(tmp_path):
    p = tmp_path / "c.yaml"
    p.write_text("budget:\n  max_total: [20000\n", encoding="utf-8")
    cfg, errs = config.load(str(p))
    assert errs and "не читається" in errs[0] and cfg["budget"]["max_total"] == 20000


def test_config_changes_behaviour():
    cfg, _ = config.load("config.yaml")
    cfg["search"]["districts"] = [1, 2]
    cfg["search"]["furnished"] = "required"
    l = L(disposition="1+kk", rent=14000, fees=2500, energy_included=True, agency=False, furnished="partial",
          quarter="Žižkov", district="Praha 3")
    analyze.analyze(l, cfg)
    assert l.reject == "не повністю вмебльована"
    l2 = L(disposition="1+kk", rent=14000, fees=2500, energy_included=True, agency=False, furnished="yes",
           quarter="Žižkov", district="Praha 3")
    analyze.analyze(l2, cfg)
    assert l2.reject is None or "поза критеріями" in l2.reject
    assert any("поза вашим списком" in w for w in l2.warnings)


def test_phone_and_message_format():
    l = L(title="Pronájem 1+kk", disposition="1+kk", area=30, rent=14000, fees=3000, energy_included=True,
          agency=False, furnished="yes", quarter="Žižkov", district="Praha 3",
          description="Možnost trvalého pobytu. Volejte 777 123 456.")
    analyze.analyze(l, CFG)
    assert l.phone == "+420 777 123 456"
    msg = notify.format_listing(l)
    assert "Рейтинг" in msg and "+420 777 123 456" in msg and "1+kk · 30 m²" in msg
    assert len(notify.format_listing(l, 600, notify.CAPTION_LIMIT)) <= notify.CAPTION_LIMIT


def test_telegram_photo_and_contact():
    html_ = ('<div class="tgme_widget_message" data-post="arendapraga/5"><a class="tgme_widget_message_photo_wrap" '
             'style="width:800px;background-image:url(\'https://cdn.telesco.pe/file/abc.jpg\')"></a>'
             '<div class="tgme_widget_message_text">Сдается 1+1 на Смихове, 16 000 Kč все включено. Пишите @Ivan_Praha</div></div>')
    (l,) = telegram.parse_channel(html_, "arendapraga")
    assert l.image == "https://cdn.telesco.pe/file/abc.jpg" and l.contact == "@Ivan_Praha"
