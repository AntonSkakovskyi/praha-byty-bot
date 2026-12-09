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
    assert tp.find(tp.ONE_ONLY, "Byt je vhodný pouze pro jednu osobu")
    assert tp.find(tp.FEMALE_ONLY, "Кімната для дівчини")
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
    l = L(disposition="1+kk", rent=19500, fees=2500, energy_included=True, agency=False, furnished="yes",
          quarter="Vinohrady", description="Kauci lze rozložit do splátek. Možnost trvalého pobytu. Vhodné pro 2 osoby.")
    analyze.analyze(l, CFG)  # 22 000 разом (над max_total), але все інше ідеально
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
    cfg, _ = config.load("config.yaml")
    cfg["search"]["agency_min_score"] = 65  # тест перевіряє логіку, а не поточні пороги з config.yaml
    monkeypatch.setattr(config, "load", lambda *a: (cfg, []))
    good = L(id="bezrealitky:1", title="Pronájem bytu 1+kk 30 m²", disposition="1+kk", rent=14000, fees=3000,
             energy_included=True, agency=False, furnished="yes", quarter="Žižkov", district="Praha 3",
             description="Možnost trvalého pobytu.")
    agency = L(id="bezrealitky:2", disposition="1+kk", rent=14000, agency=True, quarter="Žižkov")
    monkeypatch.setattr(bezrealitky, "fetch", lambda m: [good, agency])
    monkeypatch.setattr(sreality, "fetch", lambda m: (_ for _ in ()).throw(RuntimeError("API down")))
    monkeypatch.setattr(ulovdomov, "fetch", lambda m: [])
    monkeypatch.setattr(bazos, "fetch", lambda m: [])
    monkeypatch.setattr(telegram, "fetch_channel", lambda ch, *a: telegram.parse_channel(TG_HTML, ch) if ch == "sosedi_prague" else [])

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


# ---------- реальні оголошення з першого запуску (30.11.2026) ----------
def room(desc, **kw):
    base = dict(disposition="pokoj", is_room=True, rent=10000, fees=2000, agency=False, furnished="yes",
                quarter="Vinohrady", district="Praha 2", description=desc)
    base.update(kw)
    return analyze.analyze(L(**base), CFG)


def test_student_of_any_gender_ok():
    assert not tp.find(tp.FEMALE_ONLY, "Pokoj pro studentku nebo studenta")


def test_female_only_dative_rejected():
    l = room("K nájmu nabízíme pokoj v bytě 1 pracující ženě bez zvířat, zařízeno", quarter="Karlín", area=64)
    assert l.reject == "лише для жінки"


def test_flatmates_and_both_genders_not_female_only():
    for d in ("Byt sdílíte se dvěma spolubydlícími (1 žena a 1 muž).", "Pokoj pro ženu nebo muže."):
        assert room(d).reject is None, d


def test_small_for_one_person_rejected():
    l = analyze.analyze(L(disposition="1+kk", area=20, rent=10000, fees=3900, all_inclusive=True, agency=False,
                          quarter="Žižkov", description="Pro 1 nenáročnou osobu, cena 13900 Kč je komplet všechno."), CFG)
    assert l.reject and "однієї" in l.reject


def test_big_single_room_is_negotiable():
    l = room("Jednolůžkový pokoj s balkonem, zařízený.", area=18, rent=13900, fees=3000)
    assert l.reject is None and l.signals["two"] == "negotiate"
    assert any("домовитися" in w for w in l.warnings)


def test_room_area_from_text_beats_flat_area():
    l = room("Nabízím světlý pokoj o rozloze 12m2 ve zvýšeném přízemí.", area=64)
    assert l.signals["two"] == "doubtful"
    assert tp.room_area("Samostatný pokoj cca 20 m² – Praha 9") == 20
    assert tp.room_area("Pokoj v bytě 3+1 o 80 m2") is None


def test_unknown_room_ranks_below_confirmed_for_two():
    unknown = room("Zařízený pokoj ve sdíleném bytě.")
    confirmed = room("Pokoj pro pár nebo 2 osoby.")
    double = room("Pokoj s manželskou postelí.")
    assert confirmed.score > double.score > unknown.score
    assert confirmed.score - unknown.score == CFG["two_penalty"]["unknown_room"]


def test_parking_is_not_couple():
    assert not tp.find(tp.TWO_YES, "Vhodné i pro parkování")


def test_all_inclusive_keeps_separate_fees():
    # Prosek: оренда 14 000 + платежі 2 000, в описі «16 000 Kč včetně služeb a energií»
    l = room("16 000 Kč měsíčně včetně služeb a energií", rent=14000, fees=2000, all_inclusive=False,
             quarter="Prosek", district="Praha 9")
    assert l.total == 16000


def test_late_move_in_penalised_and_float_rent():
    late = room("Zařízený pokoj.", available_from="2026-12-31", rent=10500.0)
    ok = room("Zařízený pokoj.", available_from="2026-12-05", rent=10500.0)
    assert ok.score - late.score == CFG["search"]["late_move_penalty"]
    assert late.rent == 10500 and ".0" not in late.total_note


def test_overflow_queued_and_unchecked_not_lost(monkeypatch, tmp_path, capsys):
    from bot import main, runlog, store
    from bot.sources import sreality, ulovdomov

    monkeypatch.setattr(store, "PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr(runlog, "DIR", str(tmp_path / "logs"))
    cfg, _ = config.load("config.yaml")
    cfg["notify"].update(first_run_top=2, max_per_run=2, max_details_per_run=3)
    monkeypatch.setattr(config, "load", lambda: (cfg, []))
    monkeypatch.setattr(main.http, "polite_pause", lambda *a: None)

    def mk(i, source):
        return L(id=f"{source}:{i}", source=source, disposition="1+kk", rent=12000 + i * 10, fees=2000,
                 area=30 + i, agency=False, quarter="Žižkov", district="Praha 3")

    monkeypatch.setattr(sreality, "fetch", lambda m: [mk(i, "sreality") for i in range(5)])
    monkeypatch.setattr(sreality, "detail", lambda l: l)
    for mod in (bezrealitky, ulovdomov, bazos):
        monkeypatch.setattr(mod, "fetch", lambda m: [])
    monkeypatch.setattr(telegram, "fetch_channel", lambda ch, *a: [])

    def run_once():
        main.run()
        return sum(x.startswith("[кнопка:") for x in capsys.readouterr().out.splitlines())

    # база: 3 перевірені одразу (2 в чат, 1 в таблицю), ще 2 наступним запуском; нічого не губиться
    assert [run_once(), run_once(), run_once()] == [2, 2, 0]
    assert store.load()["queue"] == [] and len(store.load()["catalog"]) == 5

    # після бази: 3 нових при ліміті 2 — третє чекає в черзі
    monkeypatch.setattr(sreality, "fetch", lambda m: [mk(i, "sreality") for i in range(8)])
    assert [run_once(), run_once(), run_once()] == [2, 1, 0]
    assert store.load()["queue"] == []
    reports = sorted((tmp_path / "logs").glob("run-*.md"))
    assert reports and "## Прохідні варіанти" in reports[0].read_text(encoding="utf-8")


def test_table_keeps_weak_matches_and_is_formula_safe(monkeypatch, tmp_path, capsys):
    from openpyxl import load_workbook
    from bot import main, runlog, store
    from bot.sources import sreality, ulovdomov

    monkeypatch.setattr(store, "PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr(runlog, "DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(main.http, "polite_pause", lambda *a: None)
    cfg, _ = config.load("config.yaml")
    cfg["notify"]["few_candidates"] = 0  # тут перевіряємо таблицю, без добору слабших у чат
    monkeypatch.setattr(config, "load", lambda: (cfg, []))
    base = dict(disposition="pokoj", is_room=True, rent=10000, fees=2000, agency=False, furnished="yes",
                quarter="Vinohrady", district="Praha 2")
    strong = L(id="bezrealitky:1", description="Pokoj pro pár.", **base)
    weak = L(id="bezrealitky:2", area=12, url="https://example.com/2",
             description='=HYPERLINK("http://evil","x") pokoj\x07', **{**base, "rent": 11000, "furnished": None})
    border = L(id="bezrealitky:3", area=12, description="Pokoj pouze pro jednu osobu.", **{**base, "rent": 9000})
    female = L(id="bezrealitky:4", description="Pokoj pro slečnu.", **{**base, "rent": 8000})
    monkeypatch.setattr(bezrealitky, "fetch", lambda m: [strong, weak, border, female])
    for mod in (sreality, ulovdomov, bazos):
        monkeypatch.setattr(mod, "fetch", lambda m: [])
    monkeypatch.setattr(telegram, "fetch_channel", lambda ch, *a: [])

    main.run()
    assert capsys.readouterr().out.count("[кнопка:") == 1  # у чат лише сильний
    (path,) = (tmp_path / "logs").glob("zhytlo-*.xlsx")
    wb = load_workbook(path)
    ok, look = wb["Прохідні"], wb["Перевірити очима"]
    assert ok.max_row == 3 and look.max_row == 1  # «для жінки» і «лише для однієї» на аркуш не йдуть
    assert {ok.cell(r, 2).value for r in (2, 3)} == {"надіслано в TG", "лише в таблиці"}
    assert all(c.data_type != "f" for ws in wb for line in ws.iter_rows() for c in line)


# ---------- пропуски, знайдені в чаті після reset 30.11 ----------
def test_one_or_two_women_is_female_only():
    d = "Nemovitost představuje praktickou volbu pro jednu nebo dvě ženy."
    assert room(d, area=16, quarter="Nusle").reject == "лише для жінки"
    assert room("Vhodné pro jednu nebo dvě osoby.").signals["two"] == "yes"


def test_short_term_week_range_rejected():
    l = room("Сдаётся квартира на 2~3 недели для 1-2 человек в центре Праги")
    assert l.reject.startswith("короткострокова оренда")


def test_room_area_prefers_description_over_title():
    l = room("Nabízím světlý pokoj o rozloze 12m2.", title="Pronájem pokoje 16 m²", area=16)
    assert l.signals["two"] == "doubtful"


def test_conflicting_one_and_two_is_not_confirmed():
    l = room("Pokoj pro jednotlivce. Jiný pokoj pro pár.")
    assert l.signals["two"] == "likely" and "суперечливо" in l.signals["two_why"]


def test_confirmed_two_shows_matched_phrase():
    l = room("Vhodné pro 2 osoby.")
    assert "«pro 2 osob" in notify.format_listing(l)


def test_old_telegram_posts_skipped():
    post = ('<div class="tgme_widget_message" data-post="a/1"><div class="tgme_widget_message_text">'
            'Сдается 1+1 на Смихове, 16 000 Kč все включено, долгосрочно</div>'
            '<time datetime="2026-06-10T10:00:00+00:00"></time></div>')
    assert telegram.parse_channel(post, "a") == []


# ---------- знайдено в звіті першого повного запуску ----------
def test_foreigners_do_not_call():
    assert room("Preferujeme Čechy a Slováky. Cizinci a RK prosím nevolat!").reject == "не здають іноземцям"
    assert room("Jsem přímý majitel. Cizincům dám potvrzení o pobytu.").reject is None


def test_no_registration_atelier():
    l = room("Nebytový prostor, který není určen k přihlášení trvalého či přechodného pobytu.")
    assert l.reject == "без можливості прописки"


def test_individual_or_couple_is_allowed():
    for d in ("Ideální pro jednotlivce nebo pár.", "Vhodný pro jednotlivce, páry i přátele.",
              "Idealni bydleni pro jednotlivce ci mlady par.", "Vhodné pro jednu osobu, nebo případně pár."):
        l = analyze.analyze(L(disposition="1+kk", area=22, rent=14000, fees=2000, agency=False,
                              quarter="Žižkov", description=d), CFG)
        assert l.reject is None and l.signals["two"] == "yes", d


def test_bed_in_shared_room_goes_to_table():
    for d in ("8 000 Kč / měs. — lůžko ve třílůžkovém pokoji. 9 500 Kč — lůžko ve dvoulůžkovém pokoji",
              "Сдам место в комнате для парня. В комнате проживает еще один человек."):
        l = room(d)
        assert l.signals["two"] == "doubtful" and l.score < CFG["notify"]["telegram_min_score"], d


def test_second_person_changes_total():
    a = room("Vhodné pro 1 osobu. Příplatek za druhou osobu 1.500,-Kč/měs.", rent=13500, fees=3000, energy_included=True)
    assert a.total == 18000
    b = room("Domluvit se na dvojitém obsazení pro dvě osoby na pokoj za příplatek 1000 Kč.", rent=11000, energy_included=True)
    assert b.total == 14000
    c = room("apartmán pro 1 osobu - 19 000Kč; apartmán pro 2 osoby 11 000 Kč/osoba.", rent=7000, fees=4000)
    assert c.total == 22000


def test_students_only_rejected():
    assert room("Podmínkou je doložení potvrzení o studiu.").reject == "лише для студентів"
    assert room("Pro studenty a pracující.").reject is None


def test_airbnb_forbidden_is_not_short_term():
    for d in ("Byt není vhodný pro krátkodobé pronájmy.", "Žádné Airbnb!", "Airbnb není možné."):
        assert tp.short_term_phrase(d) == "", d
    assert tp.short_term_phrase("Krátkodobý pronájem bytu.")


def test_auto_mode_is_not_manual(monkeypatch, tmp_path):
    from bot import main, runlog, store
    docs = []
    monkeypatch.setattr(runlog, "DIR", str(tmp_path))
    monkeypatch.setattr(store, "PATH", str(tmp_path / "s.json"))
    monkeypatch.setattr(main.notify, "send_document", lambda *a: docs.append(a) or True)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    for mode, expected in (("auto", 0), ("check", 1)):
        docs.clear()
        monkeypatch.setenv("RUN_MODE", mode)
        main.save_reports(runlog.RunLog(), CFG, {"seen": {}}, False, False, 0, 0.0)
        assert len(docs) == expected, mode


# ---------- UlovDomov: parameters тепер список ----------
def test_ulovdomov_offer_with_parameter_list():
    from bot.sources import ulovdomov
    offer = {"status": "ACTIVE", "description": "Byt 1+kk.", "priceNote": None,
             "monthlyFeePrice": {"value": 5079}, "depositPrice": {"value": 20398},
             "owner": {"type": "Tvůjsprávce s.r.o", "phone": "+420602000111"},
             "photos": [{"path": "https://photo.ulovdomov.cz/a"}],
             "parameters": [{"name": "furnished", "value": "partial"}, {"name": "floorArea", "value": 39},
                            {"name": "readyDate", "value": "2026-12-01"}, {"name": "priceCommission", "value": False}]}
    l = ulovdomov.parse_offer(L(source="ulovdomov", agency=False, rent=15319), offer)
    assert (l.furnished, l.area, l.available_from, l.fees, l.deposit) == ("partial", 39.0, "2026-12-01", 5079, 20398)
    assert l.agency is False and l.commission is None  # назва фірми сама по собі не робить її агентством
    assert l.phone and any("Tvůjsprávce" in w for w in l.warnings)
    offer["parameters"] = [{"name": "priceCommission", "value": True}, {"name": "priceCommissionValue", "value": 15000}]
    l = ulovdomov.parse_offer(L(source="ulovdomov", agency=False), offer)
    assert l.agency and l.commission == 15000


# ---------- комісія, платежі, ціна за двох, дата словами ----------
def test_commission_written_in_words_overrides_owner_flag():
    l = L(disposition="1+kk", area=26, rent=14000, deposit=28000, agency=False, quarter="Jinonice",
          district="Praha 5", description="Poplatky včetně elektřiny činí 4 099 Kč měsíčně pro dvě osoby a jsou "
          "zúčtovatelné. Provize za zprostředkování ve výši jednoho nájmu + DPH. Vratná kauce ve výši dvou "
          "měsíčních nájmů.")
    analyze.analyze(l, CFG)
    assert l.agency and l.commission == 16940
    assert l.total == 18099 and l.signals["move_in"] == 18099 + 28000 + 16940


def test_commission_denials_are_not_agency():
    for text in ("Neplatíte provizi, kauce jeden nájem.", "Bez provize, kauce ve výši jednoho nájmu.",
                 "Provize RK, vratná kauce ve výši dvou nájmů."):
        assert tp.commission_in_rents(text)[0] == 0, text
    for text in ("Nabízím bez provize.", "RK prosím nevolat.", "BEZ PROVIZE RK !"):
        l = L(source="bazos", disposition="1+kk", rent=15000, agency=None, description=text)
        analyze.enrich_from_text(l)
        assert l.agency is None, text
    l = L(source="bazos", disposition="1+kk", rent=15000, agency=None,
          description="Dumrealit.cz Vám zprostředkuje pronájem. Byt je volný od ledna k nastěhování.")
    analyze.enrich_from_text(l)
    assert l.agency and l.available_from.endswith("-01-01")


def test_available_from_words():
    from datetime import date
    today = date(2026, 11, 30)
    assert tp.available_from_text("Byt je volný od ledna.", today) == "2027-01-01"
    assert tp.available_from_text("K nastěhování od 15. 12.", today) == "2026-12-15"
    assert tp.available_from_text("Volný od 1. listopadu", today) == "2026-11-01"
    assert tp.available_from_text("Nájem od ledna zdražuje.", today) is None


def test_short_popl_and_fees_with_energy():
    l = L(source="bazos", disposition="1+1", rent=12000, agency=None, quarter="Kobylisy", district="Praha 8",
          description="+popl. 5600, pronájem bytu. Uvedené poplatky jsou součtem zúčtovatelných záloh na "
          "elektřinu i na veškeré domovní služby.")
    analyze.analyze(l, CFG)
    assert l.fees == 5600 and l.total == 17600


def test_room_for_two_has_its_own_price():
    l = L(source="sreality", disposition="pokoj", is_room=True, rent=14500, all_inclusive=True, agency=True,
          quarter="Vršovice", district="Praha 10",
          description="Velký pokoj pro dvojici s balkonem - (Pokoj č. 1) 18 500 Kč Střední pokoj - (Pokoj č. 2) "
          "14 500 Kč Ceny jsou včetně poplatků. BEZ PROVIZE RK!")
    analyze.analyze(l, CFG)
    assert l.rent == 18500 and l.total == 18500 and l.signals["two"] == "yes"
    assert l.signals["move_in"] == 2 * 18500  # без вигаданої комісії


# ---------- копії однієї квартири ----------
LONG = ("Nabízím k {} pronájmu moderní vkusně zařízený byt o rozloze dvacet osm metrů v novostavbě cihlového domu "
        "v prvním patře s prostorným balkonem a výhledem do přírody, ideální pro jednotlivce i pár, kteří hledají "
        "komfortní bydlení s dobrou dostupností do centra a veškerou občanskou vybaveností v okolí domu.")


def _row(source, desc, status="table", **kw):
    from bot import table
    base = dict(source=source, url=f"https://{source}.example/{kw.pop('n', 1)}", disposition="1+kk", rent=16000,
                area=28, quarter="Hostivař", description=desc)
    base.update(kw)
    l = L(**base)
    l.id = l.url
    l.total = 20000
    l.reject = base.get("reject")
    return table.row(l, status, "30.11 10:00", 1.0)


def test_copy_from_other_site_keeps_its_warnings():
    from bot import dedupe, table
    a = _row("bezrealitky", LONG.format("dlouhodobému"), "sent", agency=False)
    b = _row("sreality", LONG.format("krátkodobému"), "rejected", available_from="2027-01-01")
    b["reject"] = "короткострокова оренда («kratkodob»)"
    catalog = {a["url"]: a, b["url"]: b}
    (item,) = table.merged(catalog, "2026-12-22")
    assert item["url"] == a["url"] and b["url"] in item["copies"]
    assert "короткострокова" in item["copy_notes"] and "01.01.2027" in item["copy_notes"]
    assert len(dedupe.group(catalog)) == 1


def test_similar_units_are_not_merged():
    from bot import dedupe
    a = _row("bezrealitky", LONG.format("dlouhodobému"), n=1, area=27)
    b = _row("bezrealitky", LONG.format("dlouhodobému"), n=2, area=25)
    groups = dedupe.group({a["url"]: a, b["url"]: b})
    assert len(groups) == 2 and any(g["maybe"] for g in groups.values())  # лише позначка «можливо»


def test_rewritten_text_same_rent_area_quarter_is_copy():
    from bot import dedupe
    a = _row("sreality", "Byt tři minuty od metra.", area=34)
    b = _row("bazos", "Pronajmu byt u metra.", area=34)
    assert len(dedupe.group({a["url"]: a, b["url"]: b})) == 1


def test_later_copy_of_sent_flat_not_resent_but_announced(monkeypatch, tmp_path, capsys):
    from bot import main, runlog, store
    from bot.sources import sreality, ulovdomov

    monkeypatch.setattr(store, "PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr(runlog, "DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(main.http, "polite_pause", lambda *a: None)
    base = dict(disposition="1+kk", rent=15000, fees=2000, area=28, furnished="yes",
                quarter="Vinohrady", district="Praha 2")
    first = L(id="bezrealitky:1", url="https://example.com/a", agency=False,
              description=LONG.format("dlouhodobému"), **base)
    copy = L(id="sreality:2", source="sreality", url="https://example.com/b", agency=True, commission=18150,
             description=LONG.format("dlouhodobému"), **base)
    monkeypatch.setattr(bezrealitky, "fetch", lambda m: [first])
    monkeypatch.setattr(sreality, "fetch", lambda m: [])
    monkeypatch.setattr(sreality, "detail", lambda l: l)
    for mod in (ulovdomov, bazos):
        monkeypatch.setattr(mod, "fetch", lambda m: [])
    monkeypatch.setattr(telegram, "fetch_channel", lambda ch, *a: [])
    main.run()
    assert capsys.readouterr().out.count("[кнопка:") == 1

    monkeypatch.setattr(sreality, "fetch", lambda m: [copy])
    main.run()
    out = capsys.readouterr().out
    assert "[кнопка:" not in out
    assert "копії вже надісланих" in out and "комісія 18 150" in out and "https://example.com/a" in out
    main.run()
    assert "копії вже надісланих" not in capsys.readouterr().out  # попередження лише один раз


def test_broken_source_does_not_eat_the_limit(monkeypatch, tmp_path, capsys):
    from bot import main, runlog, store
    from bot.sources import sreality, ulovdomov

    monkeypatch.setattr(store, "PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr(runlog, "DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(main.http, "polite_pause", lambda *a: None)
    cfg, _ = config.load("config.yaml")
    cfg["notify"]["max_details_per_run"] = 8
    monkeypatch.setattr(config, "load", lambda: (cfg, []))

    def mk(i, source, rent):
        return L(id=f"{source}:{i}", url=f"https://example.com/{source}/{i}", source=source, disposition="1+kk",
                 rent=rent, fees=2000, area=30 + i % 20, agency=False, quarter="Žižkov", district="Praha 3")

    calls = []

    def boom(l):
        calls.append(l.id)
        raise AttributeError("'list' object has no attribute 'get'")

    # зламане джерело дешевше, тож іде першим у черзі на відкриття
    monkeypatch.setattr(ulovdomov, "fetch", lambda m: [mk(i, "ulovdomov", 11000 + i) for i in range(20)])
    monkeypatch.setattr(ulovdomov, "detail", boom)
    monkeypatch.setattr(sreality, "fetch", lambda m: [mk(i, "sreality", 17000 + i * 10) for i in range(3)])
    monkeypatch.setattr(sreality, "detail", lambda l: l)
    for mod in (bezrealitky, bazos):
        monkeypatch.setattr(mod, "fetch", lambda m: [])
    monkeypatch.setattr(telegram, "fetch_channel", lambda ch, *a: [])

    main.run()
    out = capsys.readouterr().out
    state = store.load()
    assert len(calls) == main.BROKEN_AFTER and sum(k.startswith("sreality") for k in state["seen"]) == 3
    assert not any(k.startswith("ulovdomov") for k in state["seen"])  # нічого не загублено
    assert "не вдається відкрити" in out and state["baseline"] is False

    calls.clear()
    main.run()
    assert "не вдається відкрити" not in capsys.readouterr().out  # сповіщення один раз
    assert not set(calls) & {k for k, v in state["failed"].items()}  # спершу ті, що ще не падали


# ---------- поріг чату: коли сильних мало, добираємо слабші ----------
def test_weak_ones_fill_chat_only_when_few_strong():
    from bot import main

    def ranked(*scores):
        return [L(id=f"x:{i}", score=v) for i, v in enumerate(scores)]

    n = dict(telegram_min_score=65, few_candidates=5, few_candidates_min_score=50)

    def split(*scores):
        pool, rest = main.split_for_chat(ranked(*scores), n)
        return [l.score for l in pool], [l.score for l in rest]

    assert split(84, 65, 64, 60, 55, 52, 50) == ([84, 65, 64, 60, 55], [52, 50])  # добір до п'яти
    assert split(90, 80, 75, 70, 66, 64) == ([90, 80, 75, 70, 66], [64])  # сильних досить
    assert split(90, 85, 80, 75, 70, 65, 64) == ([90, 85, 80, 75, 70, 65], [64])
    assert split(60, 49) == ([60], [49])
    n["few_candidates"] = 0
    assert split(64) == ([], [64])
    assert CFG["notify"]["telegram_min_score"] == 65 and CFG["notify"]["few_candidates"] == 5


# ---------- прописка: заперечення в тому самому реченні перемагає (розслідування 05.12) ----------
REG_NO_PHRASES = [
    "Přihlášení k trvalému pobytu zde není možné.",
    "Upozorňujeme, že není možné zřízení trvalého pobytu.",
    "V této jednotce není možné zřídit trvalý pobyt ani doložit adresu pro účely získání povolení k pobytu.",
    "Neposkytujeme trvalý pobyt na adrese bytu.",
    "Trvalé bydliště zde bohužel nelze.",
    "Není možné si zde přihlásit adresu pobytu pro cizince či adresu trvalého pobytu.",
    "Prostor je veden jako nebytový prostor, a proto zde není možné přihlásit se k trvalému pobytu.",
]
REG_YES_PHRASES = [
    "Cizincům dám potvrzení o pobytu.", "Dam potvrzeni o pobytu",
    "Nabízíme možnost dlouhodobého bydlení s trvalým přihlášením.",
    "Trvalé bydliště je možné.", "Trvalý pobyt je možný.", "Možnost bezplatného přihlášení k pobytu.",
    "Залог 14 000 Kč, прописку предоставляют.", "Надаємо реєстрацію для МВС.",
]
REG_PARKING_PHRASES = [
    "Parkování na ulici - modré zóny - lze mít trvalé bydliště pro parkovací kartu.",
    "Pro parkovací zónu je potřeba zřídit si trvalý pobyt.",
]


def test_registration_negation_wins():
    for d in REG_NO_PHRASES:
        assert tp.registration(d)[0] == "no", d
        assert room(d).reject == "без можливості прописки", d


def test_registration_positive_phrases():
    for d in REG_YES_PHRASES:
        assert tp.registration(d)[0] == "yes", d
        l = room(d)
        assert l.reject is None and l.signals["registration"] == "yes", d


def test_registration_parking_context_ignored():
    for d in REG_PARKING_PHRASES:
        assert tp.registration(d)[0] == "unknown", d
    # позитив в іншому реченні не зачіпає заперечення в цьому
    assert tp.registration("Byt je krásný. Trvalý pobyt zde není možný.")[0] == "no"
    assert tp.registration("Bez problému trvalý pobyt.")[0] == "yes"


def test_requires_permanent_residence_rejected():
    for d in ("Byt je vhodný pro jednu osobu s trvalým pobytem v ČR.",
              "Hledáme nekuřácký pár, zaměstnaný, s trvalým pobytem v ČR."):
        assert room(d, area=25).reject == "потрібен trvalý pobyt v ČR", d
    cfg, _ = config.load("config.yaml")
    cfg["search"]["reject_requires_permanent_residence"] = False
    l = analyze.analyze(L(disposition="pokoj", is_room=True, rent=10000, fees=2000, agency=False, furnished="yes",
                          quarter="Vinohrady", district="Praha 2",
                          description="Hledáme nekuřácký pár s trvalým pobytem v ČR."), cfg)
    assert l.reject is None
    assert CFG["search"]["reject_requires_permanent_residence"] is True


def test_owner_seeking_tenant_is_not_demand():
    for d in ("Hledáme nového nájemníka do bytu 1+kk.", "Hledám spolubydlící do pokoje.", "Hledáme nekuřácký pár."):
        assert not tp.find(tp.DEMAND, d), d
    assert tp.find(tp.DEMAND, "Hledám byt 1+kk v Praze do 18 000")
    assert tp.find(tp.DEMAND, "Hledáme pronájem bytu pro dva")


# ---------- «výhradně / pouze / jen pro jednu osobu» — відсів незалежно від площі ----------
def test_strictly_one_person_rejected_even_if_big():
    for d in ("Nabídka bytu je určena výhradně pro jednu osobu.", "Byt pronajmu pouze pro 1 osobu.",
              "Jen pro jednu nekuřáckou osobu.", "Квартира только для одного человека."):
        l = analyze.analyze(L(disposition="1+kk", area=40, rent=14000, fees=2000, agency=False,
                              quarter="Žižkov", description=d + " Manželská postel."), CFG)
        assert l.reject and "однієї" in l.reject, d
    soft = room("Pokoj je vhodný pro jednu osobu.", area=20)
    assert soft.reject is None and soft.signals["two"] == "negotiate"
    assert room("Pouze pro jednu osobu nebo pár.").signals["two"] == "yes"


# ---------- Telegram: діагностика і пагінація ----------
def _tg_post(pid, text, when="2026-12-04T10:00:00+00:00", ch="c"):
    body = f'<div class="tgme_widget_message_text">{text}</div>' if text is not None else \
        '<a class="tgme_widget_message_photo_wrap" style="background-image:url(\'https://x/y.jpg\')"></a>'
    return f'<div class="tgme_widget_message" data-post="{ch}/{pid}">{body}<time datetime="{when}"></time></div>'


def _tg_page(posts, before=None):
    more = f'<a class="tme_messages_more js-messages_more" data-before="{before}"></a>' if before else ""
    return more + "".join(posts)


LONG_TG = "Сдается 1+kk на Жижкове, 15 000 Kč все включено, долгосрочно, пишите в личку"


def test_telegram_stats_explain_zero():
    from datetime import datetime, timezone
    html_ = _tg_page([_tg_post(1, None), _tg_post(2, "коротко"), _tg_post(3, LONG_TG, "2026-06-01T10:00:00+00:00"),
                      _tg_post(4, LONG_TG)])
    items, stats, min_id, oldest, more = telegram.parse_page(html_, "c", now=datetime(2026, 12, 5, tzinfo=timezone.utc))
    assert [l.id for l in items] == ["tg:c/4"] and items[0].published.startswith("2026-12-04")
    assert (stats["raw"], stats["no_text"], stats["short"], stats["too_old"], stats["parsed"]) == (4, 1, 1, 1, 1)
    assert min_id == 1 and not more and stats["newest_id"] == 4
    why = telegram.describe("c", {**stats, "pages": 1}, datetime(2026, 12, 5, tzinfo=timezone.utc))
    assert "без тексту 1" in why and "розібрано 1" in why and "неактивний" not in why
    dead = telegram.describe("c", {**telegram.new_stats(), "raw": 4, "too_old": 4, "newest_id": 5022,
                                   "newest_date": "2026-07-21T13:01:11+00:00"}, datetime(2026, 12, 5, tzinfo=timezone.utc))
    assert "21.07.2026" in dead and "неактивний" in dead


def test_telegram_pagination_stops_at_last_seen_and_limit(monkeypatch):
    from datetime import datetime, timedelta, timezone
    fresh = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    calls = []

    def page(url):  # кожна сторінка: 2 свіжі пости, id спадають
        calls.append(url)
        top = int(url.split("before=")[1]) if "before=" in url else 101
        return _tg_page([_tg_post(top - 2, LONG_TG, fresh), _tg_post(top - 1, LONG_TG, fresh)], before=top - 2)

    monkeypatch.setattr(telegram.http, "get_text", page)
    monkeypatch.setattr(telegram.http, "polite_pause", lambda *a: None)
    got = telegram.fetch_channel("c", last_id=95)
    assert len(calls) == 3 and calls[1].endswith("?before=99")  # 99-100, 97-98, 95-96 → далі вже бачене
    assert {l.id for l in got} == {"tg:c/96", "tg:c/97", "tg:c/98", "tg:c/99", "tg:c/100"}
    assert telegram.last_stats["c"]["seen_before"] == 1
    calls.clear()
    telegram.fetch_channel("c")
    assert len(calls) == telegram.MAX_PAGES


def test_collect_records_last_id_and_diagnostics(monkeypatch):
    from bot import main
    cfg, _ = config.load("config.yaml")
    cfg["sources"] = {k: k == "telegram" for k in cfg["sources"]}
    cfg["telegram_channels"] = ["c"]
    seen_args = []

    def fake(ch, last_id=0):
        seen_args.append(last_id)
        telegram.last_stats[ch] = {**telegram.new_stats(), "pages": 1, "raw": 3, "too_old": 3, "newest_id": 42,
                                   "newest_date": "2026-07-21T13:01:11+00:00"}
        return []

    monkeypatch.setattr(telegram, "fetch_channel", fake)
    state, report = {"errors": {}, "tg_last_id": {"c": 7}}, {}
    main.collect(cfg, state, report)
    assert seen_args == [7] and state["tg_last_id"]["c"] == 42
    assert report["tg:@c"] == 0 and "неактивний" in report["_tg"]["tg:@c"]


# ---------- щоденний пульс ----------
def test_run_kind(monkeypatch):
    from bot import pulse
    for event, mode, kind in (("schedule", "", "schedule"), ("workflow_dispatch", "auto", "external"),
                              ("workflow_dispatch", "check", "manual"), (None, None, "local")):
        for k, v in (("GITHUB_EVENT_NAME", event), ("RUN_MODE", mode)):
            monkeypatch.delenv(k, raising=False) if v is None else monkeypatch.setenv(k, v)
        assert pulse.run_kind() == kind, (event, mode)


def test_pulse_once_a_day_after_nine():
    from datetime import datetime
    from bot import pulse
    state = {}
    assert not pulse.due(state, datetime(2026, 12, 5, 8, 59))
    assert pulse.due(state, datetime(2026, 12, 5, 9, 4))
    state["pulse_date"] = "2026-12-05"
    assert not pulse.due(state, datetime(2026, 12, 5, 15, 0))
    assert pulse.due(state, datetime(2026, 12, 6, 9, 30))


def test_pulse_text_counts_and_gap_warning():
    from bot import pulse
    now = 1_000_000.0
    state = {}
    for ts, kind, new, sent in ((now - 30 * 3600, "schedule", 99, 9),  # старше доби — не рахуємо
                                (now - 5 * 3600, "schedule", 10, 1), (now - 3 * 3600, "manual", 5, 2),
                                (now - 600, "external", 1, 0)):
        pulse.record(state, ts, kind, new, sent, {"sreality": 850, "bazos": "помилка: 500",
                                                  "_tg": {"tg:@c": "постів 4"}, "tg:@c": 0})
    text = pulse.text(state, now)
    assert "Запусків: 3" in text and "за розкладом GitHub 1" in text and "зовнішнім cron 1" in text
    assert "вручну 1" in text and "Нових оголошень: 16" in text and "надіслано: 3" in text
    assert "2 год 50 хв" in text and "cron-job.org" in text
    assert "sreality: 850" in text and "bazos: помилка" in text and "tg:@c: 0 (постів 4)" in text
    calm = {}
    for i in range(6):
        pulse.record(calm, now - i * 600, "external", 0, 0, {})
    assert "cron-job.org" not in pulse.text(calm, now)


def test_pulse_sent_by_main_once(monkeypatch, tmp_path, capsys):
    from datetime import datetime
    from bot import main, pulse, runlog, store
    from bot.sources import sreality, ulovdomov
    monkeypatch.setattr(store, "PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr(runlog, "DIR", str(tmp_path / "logs"))
    for mod in (sreality, ulovdomov, bazos):
        monkeypatch.setattr(mod, "fetch", lambda m: [])
    monkeypatch.setattr(bezrealitky, "fetch", lambda m: [L(id="bezrealitky:9", disposition="1+kk", rent=14000,
                                                            agency=False, quarter="Žižkov")])
    monkeypatch.setattr(telegram, "fetch_channel", lambda ch, *a: [])
    monkeypatch.setattr(pulse, "local_now", lambda: datetime(2026, 12, 5, 9, 14))
    main.run()  # перший запуск: замість пульсу — звіт «Бот запущено»
    assert "Пульс" not in capsys.readouterr().out
    main.run()
    assert "Пульс" in capsys.readouterr().out
    main.run()
    assert "Пульс" not in capsys.readouterr().out
    assert len(store.load()["runs"]) == 3


# ---------- «Перевірити очима»: лише майже прохідні ----------
def test_review_sheet_only_near_misses():
    from bot import table
    cfg, _ = config.load("config.yaml")
    b, s, n = cfg["budget"], cfg["search"], cfg["notify"]
    assert (n["review_over_budget"], n["review_score_gap"], n["review_late_days"]) == (1000, 10, 30)
    edge = b["exceptional_max_total"] + n["review_over_budget"]
    low = s["min_score"] - n["review_score_gap"]
    from datetime import date, timedelta
    late_ok = (date.fromisoformat(s["move_in_latest"]) + timedelta(days=30)).isoformat()
    late_no = (date.fromisoformat(s["move_in_latest"]) + timedelta(days=31)).isoformat()
    cases = [
        (dict(reject=f"дорого (~{edge} Kč разом)", total=edge), True),
        (dict(reject=f"дорого (~{edge + 1} Kč разом)", total=edge + 1), False),
        (dict(reject="поза критеріями і не винятковий (60 б.)", score=low), True),
        (dict(reject="агентство/комісія, а варіант не винятковий (39 б.)", score=low - 1), False),
        (dict(reject=f"низький бал ({low})", score=low), True),
        (dict(reject=f"вільна лише з {late_ok}", available=late_ok), True),
        (dict(reject=f"вільна лише з {late_no}", available=late_no), False),
        (dict(reject="лише для жінки", score=90), False),
        (dict(reject="короткострокова оренда («kratkodob»)", total=15000), False),
        (dict(reject="без можливості прописки"), False),
        (dict(reject="потрібен trvalý pobyt v ČR"), False),
        (dict(reject="лише для студентів"), False),
        (dict(reject="це запит «шукаю», а не пропозиція"), False),
        (dict(reject="лише для однієї особи («pouze pro jednu osobu»)", score=70), False),
    ]
    for row, shown in cases:
        item = {"status": "rejected", "score": None, "total": None, "available": "", **row}
        assert table.near_miss(item, cfg) is shown, row["reject"]
    assert table.near_miss({"status": "sent", "reject": ""}, cfg)


# ---------- шум: кемпінги, конкурси на міське житло, застарілі оголошення ----------
def test_camps_rejected():
    for d in ("Pronájem chatky v kempu u Vltavy.", "Areál je v zimním režimu, ubytování v buňkách.",
              "Nabízíme ubytování v kempu, chatka pro 2 osoby."):
        assert room(d).reject == "кемпінг / табір", d
    assert room("Byt u Kempinski hotelu? Ne, klidná ulice.").reject is None


def test_city_housing_contest_rejected():
    for d in ("Městská část vyhlašuje soutěž o nájem bytu.", "Termín podání přihlášek je do 15. 12.",
              "Byt bude pronajat obálkovou metodou."):
        assert room(d).reject == "міський конкурс на житло", d


def test_stale_available_date_without_publish_date():
    from datetime import date, timedelta
    old = (date.today() - timedelta(days=200)).isoformat()
    l = room("Zařízený pokoj.", available_from=old)
    assert l.reject and l.reject.startswith("можливо, неактуальне")
    fresh_pub = room("Zařízený pokoj.", available_from=old, published=date.today().isoformat())
    assert fresh_pub.reject is None and any("давно минула" in w for w in fresh_pub.warnings)
    recent = (date.today() - timedelta(days=90)).isoformat()
    assert room("Zařízený pokoj.", available_from=recent).reject is None


# ---------- дата публікації з кожного джерела ----------
def test_published_from_sources(monkeypatch):
    from bot.sources import sreality, ulovdomov
    a = {"id": "1", "uri": "1-x", "type": "MANUAL_BZR_MAJITEL_PRONAJEM", "disposition": "DISP_1_KK", "price": 14000,
         "currency": "CZK", "datePosted": 1764936000}
    assert bezrealitky.normalize(a).published.startswith("2025-12-05")
    assert "datePosted" in bezrealitky.FIELDS
    card = BAZOS_HTML.replace('Pronájem bytu 1+1, Praha 4 - Nusle</a></h2>',
                              'Pronájem bytu 1+1, Praha 4 - Nusle</a></h2><span class=velikost10> - [5.12. 2026]</span>')
    assert bazos.parse_list(card)[0].published == "2026-12-05"
    offer = {"status": "ACTIVE", "publishedAt": "2026-12-05T14:30:53", "owner": {"phone": "602222282"}}
    l = ulovdomov.parse_offer(L(source="ulovdomov"), offer)
    assert l.published == "2026-12-05T14:30:53" and l.phone == "+420 602 222 282"

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"result": {"advert_description": "Byt.", "since": "2026-10-22", "edited": "2026-12-05",
                                           "user": {"user_phones": [{"phone": "+420222703030"}]}}}
    monkeypatch.setattr(sreality.http, "request", lambda *a, **k: R())
    l = sreality.detail_v1(L(id="sreality:1", source="sreality"))
    assert l.published == "2026-10-22" and l.phone == "+420 222 703 030"


def test_published_ago_in_message():
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 12, 5, 15, 0, tzinfo=timezone.utc)
    assert notify.ago("2026-12-05T12:10:00+00:00", now) == "опубліковано 2 год тому"
    assert notify.ago("2026-12-05T14:50:00+00:00", now) == "опубліковано щойно"
    assert notify.ago("2026-12-02T10:00:00+00:00", now) == "опубліковано 3 дн. тому"
    assert notify.ago("2026-12-05", now) == "опубліковано сьогодні"
    assert notify.ago("2026-12-04", now) == "опубліковано вчора"
    assert notify.ago("2026-11-20", now) == "опубліковано 15 дн. тому"
    assert notify.ago(None, now) == "" and notify.ago("bad", now) == ""
    l = L(disposition="1+kk", rent=14000, published=(datetime.now(timezone.utc) - timedelta(hours=5)).isoformat())
    assert "🕒 опубліковано 5 год тому" in notify.format_listing(l)


# ---------- рішення 05.12: агентство без комісії для орендаря — половина балів «власника» ----------
def test_agency_without_tenant_commission_gets_half_owner_points():
    base = dict(disposition="1+kk", rent=15000, fees=2500, energy_included=True, furnished="yes",
                quarter="Vinohrady", district="Praha 2")
    owner = analyze.analyze(L(agency=False, description="Byt.", **base), CFG)
    free = analyze.analyze(L(agency=True, description="Nabízíme bez provize. Byt.", **base), CFG)
    paid = analyze.analyze(L(agency=True, description="Byt.", **base), CFG)
    flagged = L(agency=True, description="Byt.", **base)
    flagged.signals["tenant_no_commission"] = True
    analyze.analyze(flagged, CFG)
    half = CFG["weights"]["owner"] / 2
    assert free.signals["breakdown"]["owner"] == half == flagged.signals["breakdown"]["owner"]
    assert paid.signals["breakdown"]["owner"] == 0 and owner.signals["breakdown"]["owner"] == CFG["weights"]["owner"]
    assert free.score - paid.score == half
    assert flagged.signals["move_in"] == flagged.total + 15000  # комісію не додаємо
    assert any("без комісії" in w for w in flagged.warnings)


def test_sources_flag_tenant_no_commission(monkeypatch):
    from bot.sources import sreality

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"result": {"advert_description": "Byt.", "premise": {"id": 1},
                                           "tenant_not_pay_commission": True}}
    monkeypatch.setattr(sreality.http, "request", lambda *a, **k: R())
    l = sreality.detail_v1(L(id="sreality:1", source="sreality"))
    assert l.agency and l.signals.get("tenant_no_commission")


def test_budget_decision_21000():
    assert CFG["budget"]["max_total"] == 21000 and CFG["budget"]["exceptional_max_total"] == 22000



# ---------- «для двох» у постах (фрази з реальних постів 30.11–05.12) ----------
def test_two_people_phrases_from_posts():
    yes = ["Максимально для пары и 2х детей.", "Максимально для 2х человек", "Подходит для проживания максимум 2 человек.",
           "Квартира для пары, без животных", "Можно вдвоем.", "Підійде парі або двом друзям",
           "Отлично подходит семейной паре", "В двухместных квартирах своя кухня", "Byt je vhodný pro dvojici.",
           "Suitable for a couple.", "Up to 2 people."]
    for text in yes:
        l = L(source="tg:@x", disposition="1+kk", description=text)
        assert analyze.capacity(l, text)[0] == "yes", text
    for text in ("Для одного человека или для пары, с хорошим ремонтом", "Подходит для 1 или 2 человек",
                 "Подходит для одного человека или пары.", "Підходить для однієї особи або пари"):
        l = L(source="tg:@x", disposition="1+kk", description=text)
        assert analyze.capacity(l, text) [0] == "yes", text
    # про сусідів, а не про нас — «вдвох» не означає
    for text in ("Нас двое, ищем третьего человека", "В двух других комнатах проживают двое молодых парней",
                 "двухкомнатная квартира в тихом районе"):
        l = L(source="tg:@x", disposition="pokoj", is_room=True, description=text)
        assert analyze.capacity(l, text)[0] != "yes", text
    text = "Квартира двухкомнатная, два человека в каждой комнате"
    assert analyze.capacity(L(source="tg:@x", is_room=True, disposition="pokoj", description=text), text)[0] == "doubtful"


def test_big_room_for_one_is_negotiable_without_area():
    text = "Сдается уютная большая комната в квартире 2+1. Подходит для одного человека."
    l = L(source="tg:@x", disposition="pokoj", is_room=True, description=text)
    st, why = analyze.capacity(l, text)
    assert st == "negotiate" and "больш" in why
    assert tp.room_area("Сдаётся большая светлая комната (20+ м²)") == 20


# ---------- повний текст анонсу з inzerko.cz ----------
INZERKO_HTML = """<html><head><meta property="og:image" content="https://img.example/1.jpg"></head><body>
<div>Тип объявления:</div><div>Долгосрочная аренда</div>
<ul><li class="w-full"><span class="text-gray-500"> Стоимость: </span><span class="html"> 13 400 Kč </span></li>
<li><span class="text-gray-500">Залог:</span><span class="html">13 400 Kč</span></li>
<li><span class="text-gray-500">Арендодатель:</span><span class="html">Частный</span></li>
<li><span class="text-gray-500">Площадь:</span><span class="html">19 m²</span></li>
<li><span class="text-gray-500">Тип жилья:</span><span class="html">Комната</span></li>
<li><span class="text-gray-500">Мебель:</span><span class="html">Да</span></li>
<li><span class="text-gray-500">Пометка к цене:</span><span class="html">С коммуналкой</span></li></ul>
<div><h2>Описание:</h2><ul><li><span class="html">Светлая непроходная комната в Праге 9, Vysočany.
Подойдет паре или одному человеку. Можно оформить прописку.</span></li></ul></div></body></html>"""

TG_TEASER = """<div class="tgme_widget_message" data-post="sosedi_prague/16680"><div class="tgme_widget_message_text">
Непроходная комната<br>Город: CZ, Prague Стоимость: 13 400 Kč<br>Светлая непроходная комната в Праге 9, между Vysočanská и Prosek. Рядом мага...<br>Ознакомиться с полным текстом объявления 👇</div>
<div class="tgme_widget_message_inline_keyboard"><a class="tgme_widget_message_inline_button" href="https://inzerko.cz/show/neproxodnaia-komnata-6?locale=ru">Посмотреть объявление</a></div></div>"""


def test_telegram_teaser_gets_full_text(monkeypatch):
    (l,) = telegram.parse_channel(TG_TEASER, "sosedi_prague")
    assert l.more_url.startswith("https://inzerko.cz/show/neproxodnaia-komnata-6")
    asked = []

    class R:
        status_code, text = 200, INZERKO_HTML

        def raise_for_status(self):
            pass

    monkeypatch.setattr(telegram.http, "request", lambda m, u, **k: asked.append(u) or R())
    monkeypatch.setattr(telegram.http, "polite_pause", lambda *a: None)
    full = telegram.detail(l)
    assert asked == ["https://inzerko.cz/show/neproxodnaia-komnata-6?locale=ru"]
    assert (full.rent, full.deposit, full.area, full.is_room, full.furnished, full.agency) == (
        13400, 13400, 19.0, True, "yes", False)
    analyze.analyze(full, CFG)
    assert full.signals["two"] == "yes" and full.all_inclusive and full.signals["registration"] == "yes"


def test_telegram_full_text_failure_keeps_teaser(monkeypatch):
    (l,) = telegram.parse_channel(TG_TEASER, "sosedi_prague")

    def boom(*a, **k):
        raise OSError("timeout")

    monkeypatch.setattr(telegram.http, "request", boom)
    full = telegram.detail(l)
    assert "Рядом мага" in full.description and any("коротким анонсом" in w for w in full.warnings)


# ---------- reset: усі прохідні в чат; зняті позначаються ----------
def _site(monkeypatch, tmp_path, cfg_update=None):
    from bot import main, runlog, store
    from bot.sources import sreality, ulovdomov
    monkeypatch.setattr(store, "PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr(runlog, "DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(main.http, "polite_pause", lambda *a: None)
    monkeypatch.setattr(main.time, "sleep", lambda *a: None)
    cfg, _ = config.load("config.yaml")
    cfg["notify"].update(cfg_update or {})
    monkeypatch.setattr(config, "load", lambda: (cfg, []))
    for mod in (sreality, ulovdomov, bazos, bezrealitky):
        monkeypatch.setattr(mod, "fetch", lambda m: [])
    monkeypatch.setattr(telegram, "fetch_channel", lambda ch, *a: [])
    return main, store


def _flat(i, source="sreality"):
    return L(id=f"{source}:{i}", source=source, url=f"https://example.com/{source}/{i}", disposition="1+kk",
             rent=11000 + i * 150, fees=2000, area=25 + i * 3 % 40, agency=False, furnished="yes",
             quarter=["Žižkov", "Karlín", "Vinohrady", "Libeň"][i % 4], district="Praha 3",
             description=f"Byt číslo {i} pro pár.")


def test_reset_sends_everything_that_fits(monkeypatch, tmp_path, capsys):
    from bot.sources import sreality
    main, store = _site(monkeypatch, tmp_path, {"max_details_per_run": 40})
    monkeypatch.setattr(sreality, "fetch", lambda m: [_flat(i) for i in range(45)])
    monkeypatch.setattr(sreality, "detail", lambda l: l)
    main.run()
    out = capsys.readouterr().out
    assert out.count("[кнопка:") == 40 and "надсилаю усі 40" in out  # не 30
    main.run()  # решта бази — теж уся в чат, а не в таблицю
    assert capsys.readouterr().out.count("[кнопка:") == 5


def test_send_budget_overflow_goes_to_queue(monkeypatch, tmp_path, capsys):
    from bot.sources import sreality
    main, store = _site(monkeypatch, tmp_path)
    monkeypatch.setattr(sreality, "fetch", lambda m: [_flat(i) for i in range(6)])
    monkeypatch.setattr(sreality, "detail", lambda l: l)
    clock = iter(range(0, 100000, 200))  # кожне повідомлення «займає» 200 с
    monkeypatch.setattr(main.time, "time", lambda: next(clock))
    main.run()
    sent = capsys.readouterr().out.count("[кнопка:")
    assert 0 < sent < 6 and len(store.load()["queue"]) == 6 - sent


def test_removed_listing_message_is_edited(monkeypatch, tmp_path, capsys):
    from bot import notify
    from bot.sources import sreality
    main, store = _site(monkeypatch, tmp_path)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "c")
    calls = []

    def fake_call(method, payload, file_path=None):
        calls.append((method, payload))
        return {"message_id": 100 + len(calls)} if method.startswith("send") else True

    monkeypatch.setattr(notify, "_call", fake_call)
    flats = {"sreality": [_flat(1), _flat(2)], "bezrealitky": [_flat(3, "bezrealitky")]}
    monkeypatch.setattr(sreality, "fetch", lambda m: list(flats["sreality"]))
    monkeypatch.setattr(bezrealitky, "fetch", lambda m: list(flats["bezrealitky"]))
    alive = {"sreality:1"}
    monkeypatch.setattr(sreality, "detail", lambda l: l if l.id in alive or not store.load().get("seen") else None)
    main.run()
    st = store.load()
    assert set(st["sent_msgs"]) == {"sreality:1", "sreality:2", "bezrealitky:3"}
    photo = {k: v["photo"] for k, v in st["sent_msgs"].items()}

    # sreality:1 випало зі списку (наприклад, змінилась ціна), але сторінка жива; sreality:2 і bezrealitky:3 зняли
    flats["sreality"], flats["bezrealitky"] = [], []
    monkeypatch.setattr(sreality, "fetch", lambda m: [_flat(9)])
    monkeypatch.setattr(bezrealitky, "fetch", lambda m: [_flat(8, "bezrealitky")])
    monkeypatch.setattr(sreality, "detail", lambda l: l if l.id in ("sreality:1", "sreality:9") else None)
    calls.clear()
    main.run()
    assert not [c for c in calls if c[0].startswith("edit")]  # один пропуск — ще не підстава
    calls.clear()
    main.run()
    edits = {p["message_id"]: (m, p.get("caption") or p.get("text")) for m, p in calls if m.startswith("edit")}
    st = store.load()
    assert {k for k, v in st["sent_msgs"].items() if v.get("removed")} == {"sreality:2", "bezrealitky:3"}
    assert len(edits) == 2 and all("БІЛЬШЕ НЕМАЄ НА САЙТІ" in text for _, text in edits.values())
    assert "зарезервовано" in edits[st["sent_msgs"]["bezrealitky:3"]["msg"]][1]
    assert all(m == ("editMessageCaption" if photo[k] else "editMessageText")
               for k, v in st["sent_msgs"].items() if v.get("removed") for m in [edits[v["msg"]][0]])
    assert st["catalog"]["sreality:2"]["status"] == "removed"
    calls.clear()
    main.run()
    assert not [c for c in calls if c[0].startswith("edit")]  # уже позначені не чіпаємо


def test_reset_keeps_sent_messages(monkeypatch, tmp_path):
    main, store = _site(monkeypatch, tmp_path)
    store.save({"seen": {"a": 1e12}, "errors": {}, "queue": [1], "sent_msgs": {"x:1": {"msg": 5, "ts": 1e12}}})
    monkeypatch.setenv("RUN_MODE", "reset")
    main.run()
    st = store.load()
    assert "x:1" in st["sent_msgs"] and "a" not in st["seen"] and st.get("queue") == []


def test_bazos_redirect_means_removed(monkeypatch):
    class R:
        status_code, text, url = 200, "<html>seznam</html>", "https://reality.bazos.cz/pronajmu/byt/"

    monkeypatch.setattr(bazos.http, "request", lambda *a, **k: R())
    l = L(id="bazos:123", source="bazos", url="https://reality.bazos.cz/inzerat/123/x.php")
    assert bazos.detail(l) is None


# ---------- фото: Sreality без параметра розміру віддає 401; запасне завантаження файлом ----------
def test_sreality_image_gets_size_params():
    from bot.sources import sreality
    u = sreality.image_url("//d18-a.sdn.cz/d_18/c_img_qI_B/abc/7e42.jpeg")
    assert u.startswith("https://d18-a.sdn.cz/") and u.endswith(sreality.IMAGE_PARAMS)
    keep = "https://d18-a.sdn.cz/x.jpeg?fl=res,400,300,3|shr,,20|jpg,90"
    assert sreality.image_url(keep) == keep and sreality.image_url("https://other/x.jpg") == "https://other/x.jpg"


def test_photo_uploaded_when_telegram_cannot_fetch_url(monkeypatch):
    calls = []

    def fake_call(method, payload, file_path=None, files=None):
        calls.append((method, bool(files)))
        if method == "sendPhoto" and not files:
            return None  # «failed to get HTTP URL content»
        return {"message_id": 77}

    class R:
        ok, status_code, content, headers = True, 200, b"\xff\xd8jpeg", {"content-type": "image/jpeg"}

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(notify, "_call", fake_call)
    monkeypatch.setattr(notify.http, "request", lambda *a, **k: R())
    l = L(disposition="1+kk", rent=14000, image="https://img.example/x.jpg")
    assert notify.send_listing(l) == {"msg": 77, "photo": True}
    assert calls == [("sendPhoto", False), ("sendPhoto", True)]

    R.ok, R.status_code, R.headers = False, 401, {"content-type": "text/html"}
    calls.clear()
    assert notify.send_listing(l) == {"msg": 77, "photo": False}  # фото так і не вийшло — текстом
    assert calls == [("sendPhoto", False), ("sendMessage", False)]



# ---------- Mostecká (Sreality 1679253580, 09.12): «včetně poplatků» було про заставу ----------
MOSTECKA = ("Nabízíme Vám příležitost pronajmout si moderní slunný byt ve 4. patře historického domu. "
            "Kauce 1 měsíční nájem včetně poplatků. Volné od 1. 2. 2027.\n"
            "+ poplatky 4900,- kč, provize RK 20000,- kč")


def test_deposit_phrase_is_not_all_inclusive():
    from datetime import date
    l = L(source="sreality", disposition="1+kk", area=27, rent=20000, fees=4900, commission=20000, agency=True,
          furnished="yes", quarter="Malá Strana", district="Praha 1", available_from="2023-02-19",
          description=MOSTECKA)
    analyze.enrich_from_text(l)
    assert not l.all_inclusive
    assert l.deposit == 24900  # один місяць разом із платежами
    if date.today().isoformat() < "2027-02-01":
        assert l.available_from == "2027-02-01" and "2023-02-19" in l.signals["available_note"]
    l = L(source="sreality", disposition="1+kk", area=27, rent=20000, fees=4900, commission=20000, agency=True,
          furnished="yes", quarter="Malá Strana", district="Praha 1", description=MOSTECKA.replace("Volné od 1. 2. 2027.", ""))
    analyze.analyze(l, CFG)
    assert l.total >= 20000 + 4900 and "усе включено" not in l.total_note
    assert l.reject  # понад бюджет


def test_real_all_inclusive_still_works():
    for text in ("Cena 15 000 Kč včetně energií.", "Nájem vč. poplatků 16 000 Kč, kauce 2 nájmy."):
        l = L(source="sreality", disposition="1+kk", rent=15000, description=text)
        analyze.enrich_from_text(l)
        assert l.all_inclusive, text
    assert tp.deposit_in_months("Vratná kauce ve výši dvou nájmů.") == (2, False)
