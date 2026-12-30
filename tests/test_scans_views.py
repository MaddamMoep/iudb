from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from core.models import SiteSettings
from ingest.models import Paste
from ingest.services import submit
from scans.models import FilterPreset, GeoScan, Planet
from scans.properties import property_names
from scans.rating import gravity_note, rate, score_expression, score_info
from tests.helpers import fixture_text
from universe.models import SolarSystem

pytestmark = pytest.mark.django_db


@pytest.fixture
def scans(member):
    submit(fixture_text("synthetic_geo_report_new.txt"), member)
    submit(fixture_text("synthetic_geo_two_reports.txt"), member)
    submit(fixture_text("synthetic_geo_report_inline.txt"), member)


def test_rating_tiers_follow_score(scans):
    site = SiteSettings.load()
    assert (site.rating_very_good_points, site.rating_medium_points) == (325, 225)
    ratings = {p.coords: rate(p.latest_geoscan, site)[0] for p in Planet.objects.all()}
    # scores: 2:99:7 258.5, 2:100:3 262.5, 2:99:1 210.5; 2:101:4 is an ice planet without life
    assert ratings == {"2:99:7": "medium", "2:100:3": "medium", "2:99:1": "weak", "2:101:4": "ice"}
    site.rating_very_good_points = 260
    site.rating_medium_points = 220
    site.save()
    ratings = {p.coords: rate(p.latest_geoscan)[0] for p in Planet.objects.all()}
    assert ratings == {"2:99:7": "medium", "2:100:3": "very-good", "2:99:1": "weak", "2:101:4": "ice"}


def test_scan_list_filters_and_sorting(member_client, scans):
    response = member_client.get(reverse("scan_list"), {"min_life": 110, "sort": "life"})
    body = response.content.decode()
    assert response.status_code == 200
    assert body.index("2:99:7") < body.index("2:100:3")
    assert "2:99:1" not in body
    response = member_client.get(reverse("scan_list"), {"moon": "1"})
    assert "2:99:1" in response.content.decode()
    assert "2:99:7" not in response.content.decode()


def test_scan_list_minimum_and_gravity_filters(member_client, scans):
    best_iron = max(p.latest_geoscan.iron_density for p in Planet.objects.all())
    body = member_client.get(reverse("scan_list"), {"min_iron": int(best_iron)}).content.decode()
    shown = {p.coords for p in Planet.objects.all() if p.coords in body}
    assert shown == {p.coords for p in Planet.objects.all() if p.latest_geoscan.iron_density >= int(best_iron)}
    assert len(shown) < Planet.objects.count()
    for name, field in [("min_chem", "chem_density"), ("min_icedens", "ice_density")]:
        values = sorted(getattr(p.latest_geoscan, field) or 0 for p in Planet.objects.all())
        planets = member_client.get(reverse("scan_list"), {name: int(values[-1])}).context["page"]
        assert all((getattr(p.latest_geoscan, field) or 0) >= int(values[-1]) for p in planets), name
    gravities = sorted(p.latest_geoscan.gravity for p in Planet.objects.all() if p.latest_geoscan.gravity)
    low, high = gravities[0], gravities[-1]
    page = member_client.get(reverse("scan_list"), {"grav_from": f"{low:.2f}", "grav_to": f"{low:.2f}"}).context["page"]
    assert {p.latest_geoscan.gravity for p in page} == {low} and low < high


def test_scan_list_without_ice_amount(member_client, scans):
    """The game dropped "Natürliches Eisvorkommen": no column, filter or sort; old links still work."""
    body = member_client.get(reverse("scan_list")).content.decode()
    assert "Eisvork" not in body and 'name="min_ice"' not in body and 'sort=ice"' not in body
    best_iron = max(p.latest_geoscan.iron_density for p in Planet.objects.all())
    response = member_client.get(reverse("scan_list"), {"sort": "ice", "min_iron": int(best_iron)})
    assert all(p.latest_geoscan.iron_density >= int(best_iron) for p in response.context["page"])
    assert len(response.context["page"]) < Planet.objects.count()
    csv_header = member_client.get(reverse("scan_csv")).content.decode("utf-8-sig").splitlines()[0]
    assert "Eisvorkommen" not in csv_header


def test_scan_list_column_filter_row(member_client, scans):
    """Column filters sit under the headings and belong to the filter form; the panel keeps the rest."""
    body = member_client.get(reverse("scan_list"), {"min_iron": "50"}).content.decode()
    row = body.split('<tr class="column-filters"')[1].split("</tr>")[0]
    assert 'name="min_iron"' in row and 'value="50"' in row and 'form="scan-filter"' in row
    assert 'name="grav_from"' in row and 'name="occupancy"' in row
    panel = body.split('id="scan-filter"')[1].split("</form>")[0]
    assert 'name="galaxy"' in panel and 'name="min_iron"' not in panel
    assert body.count('id="id_min_iron"') == 1


def test_scan_list_marks_nebula_systems(member_client, scans):
    SolarSystem.objects.create(galaxy=2, system=99, feature="Gelber Nebel")
    body = member_client.get(reverse("scan_list")).content.decode()
    assert 'class="badge nebula-yellow" title="Gelber Nebel. Entstehung: radioaktiv.' in body
    assert body.count("nebula-yellow") == Planet.objects.filter(galaxy=2, system=99).count()


def test_htmx_returns_partial(member_client, scans):
    response = member_client.get(reverse("scan_list"), HTTP_HX_REQUEST="true")
    assert "<html" not in response.content.decode()
    assert "2:99:7" in response.content.decode()


def test_planet_detail_and_csv(member_client, scans):
    response = member_client.get(reverse("planet_detail", args=[2, 99, 7]))
    assert response.status_code == 200
    csv = member_client.get(reverse("scan_csv")).content.decode("utf-8-sig")
    assert csv.splitlines()[0].startswith("Koordinaten;Planetentyp")
    assert "2:99:7;Steinplanet;130;mittel;258,5;94;112;40;0,89;nein" in csv


def test_filter_by_special_property(member_client, member):
    submit(fixture_text("geo_report_gold_2026-12-08.txt"), member)
    submit(fixture_text("geo_report_spring_2026-12-08.txt"), member)
    body = member_client.get(reverse("scan_list"), {"special": "gold"}).content.decode()
    assert "3:42:5" in body and "3:42:10" not in body


# --- tick lists "Muss" and "Ohne" ---------------------------------------------------------------


@pytest.fixture
def properties(scans):
    """Planets with known special properties; returns position -> coordinates."""
    texts = [
        "Gold, Planetarer Ring",
        "Gold",
        "Natürliche Quelle (7,5 / h), Instabiler Kern",
        "Goldader",
        "Keine weiteren besonderen Eigenschaften.",
    ]
    paste = Paste.objects.first()
    coords = []
    for position, text in enumerate(texts, start=1):
        planet = Planet.objects.create(galaxy=8, system=20 + position, position=1)
        GeoScan.objects.create(planet=planet, paste=paste, reported_at=timezone.now(), specials=text)
        planet.refresh_latest()
        coords.append(planet.coords)
    SolarSystem.objects.create(galaxy=8, system=22, feature="Roter Nebel")
    return coords


def listed(client, **params):
    return {p.coords for p in client.get(reverse("scan_list"), {"galaxy": 8, **params}).context["page"]}


def test_property_names():
    assert property_names("Natürliche Quelle (7,5 / h), Gold") == ["Natürliche Quelle", "Gold"]
    assert property_names("Keine weiteren besonderen Eigenschaften.") == [] and property_names("") == []


def test_must_and_without(member_client, properties):
    ring, gold, spring, vein, nothing = properties
    assert listed(member_client, must=["Gold"]) == {ring, gold}  # not "Goldader"
    assert listed(member_client, must=["Gold", "Planetarer Ring"]) == {ring}
    assert listed(member_client, must="Natürliche Quelle") == {spring}
    assert listed(member_client, without=["Instabiler Kern", "Planetarer Ring"]) == {gold, vein, nothing}
    assert listed(member_client, must=["Gold"], without=["Planetarer Ring"]) == {gold}
    # the nebula of the system counts as well
    assert listed(member_client, must=["Gold", "Roter Nebel"]) == {gold}
    assert listed(member_client, without=["Roter Nebel"]) == {ring, spring, vein, nothing}
    # a property nobody has any more
    assert listed(member_client, must=["Weg"]) == set() and len(listed(member_client, without=["Weg"])) == 5


def test_property_lists_on_the_page(member_client, properties):
    response = member_client.get(reverse("scan_list"), {"must": ["Gold", "Planetarer Ring"], "sort": "score"})
    body = response.content.decode()
    names = [name for name, _ in response.context["form"].fields["must"].choices]
    assert names == sorted(names[:-1], key=str.casefold) + ["Roter Nebel"]
    assert {"Gold", "Natürliche Quelle", "Goldader"} <= set(names) and not any("(" in n or "Keine" in n for n in names)
    assert "Muss (2)</summary>" in body and "Ohne</summary>" in body
    assert body.count('name="must"') > len(names) and 'name="must" value="Gold"' in body
    # sort links keep both values
    assert "must=Gold&amp;must=Planetarer+Ring" in body
    csv = member_client.get(reverse("scan_csv"), {"galaxy": 8, "must": ["Gold"], "without": ["Roter Nebel"]})
    assert len(csv.content.decode("utf-8-sig").strip().splitlines()) == 2


def test_property_filter_in_presets(member_client, member, properties):
    data = {"name": "Kolonie", "must": ["Planetarer Ring", "Gold"], "without": "Instabiler Kern", "is_default": "on"}
    member_client.post(reverse("scan_preset_save"), data)
    preset = FilterPreset.objects.get(user=member)
    assert preset.query == "must=Gold&must=Planetarer+Ring&without=Instabiler+Kern"
    response = member_client.get(reverse("scan_list"), follow=True)
    assert [p.coords for p in response.context["page"]] == [properties[0]]
    assert response.context["current_preset"] == preset
    member_client.post(reverse("scan_preset_save"), {"name": "Lang", "must": ["x" * 1600]})
    assert not FilterPreset.objects.filter(name="Lang").exists()


@pytest.fixture
def real_scans(member):
    for name in ("geo_report_2026-12-09.txt", "geo_report_gold_2026-12-08.txt", "geo_report_spring_2026-12-08.txt"):
        submit(fixture_text(name), member)


def test_score_breakdown_real_reports(real_scans):
    site = SiteSettings.load()
    gold = score_info(Planet.objects.get(system=42, position=5).latest_geoscan, site)
    # 75 + 127 + 101 / 2 + 39 / 4 + Gold 30; 1.67 g needs no genetics
    assert gold.value == pytest.approx(292.25)
    assert ("Gold", 30.0) in gold.parts
    spring = score_info(Planet.objects.get(system=42, position=10).latest_geoscan, site)
    # 64.4 + 72.8 + 45.5 / 2 + 110 / 4 + Natürliche Quelle 5; "Wenig Rohstoffe" counts 0
    assert spring.value == pytest.approx(192.45)
    assert "Wenig Rohstoffe" not in [label for label, _ in spring.parts]
    plain = score_info(Planet.objects.get(system=43, position=2).latest_geoscan, site)
    # 180.25 - 7 GP * 10 for 2.68 g
    assert plain.value == pytest.approx(110.25)
    assert plain.parts[-1] == ("Gravitation 2,68 g (braucht 7 GP Genetik)", -70.0)


@pytest.mark.parametrize(
    "gravity, points, note",
    [
        (0.5, 0, ""),
        (2.0, 0, ""),
        (0.49, -20, "braucht 2 GP Genetik"),
        (0.02, -20, "braucht 2 GP Genetik"),
        (2.01, -70, "braucht 7 GP Genetik"),
        (5.0, -70, "braucht 7 GP Genetik"),
        (5.5, -120, "braucht 12 GP Genetik"),
        (12.0, -120, "braucht 12 GP Genetik"),
        (13.0, -120, "nicht besiedelbar"),
    ],
)
def test_gravity_counts_the_genetics_it_needs(real_scans, gravity, points, note):
    site = SiteSettings.load()
    scan = Planet.objects.get(system=43, position=2).latest_geoscan
    scan.gravity = gravity
    scan.save()
    assert gravity_note(gravity) == note
    assert score_info(scan, site).value == pytest.approx(180.25 + points)
    db = Planet.objects.annotate(s=score_expression(site, prefix="latest_geoscan__")).get(pk=scan.planet_id)
    assert db.s == pytest.approx(180.25 + points)
    site.rating_genetics_points = 0
    assert score_info(scan, site).value == pytest.approx(180.25)


def test_score_expression_matches_python(scans, real_scans):
    site = SiteSettings.load()
    site.rating_moon_points = 25
    site.save()
    planets = Planet.objects.annotate(db_score=score_expression(site, prefix="latest_geoscan__"))
    assert planets.count() == 7
    for planet in planets:
        assert planet.db_score == pytest.approx(score_info(planet.latest_geoscan, site).value), planet.coords


def test_moon_and_special_points_are_configurable(scans, real_scans):
    site = SiteSettings.load()
    site.rating_moon_points = 0
    site.rating_special_points = "gold = 100"
    site.save()
    gold = score_info(Planet.objects.get(system=42, position=5).latest_geoscan, site)
    assert gold.value == pytest.approx(362.25)
    moon = Planet.objects.get(system=99, position=1).latest_geoscan
    assert moon.has_moon
    assert "Mond" not in [label for label, _ in score_info(moon, site).parts]


def test_scan_list_sort_and_filter_by_score(member_client, real_scans):
    body = member_client.get(reverse("scan_list"), {"sort": "score"}).content.decode()
    assert body.index("3:42:5") < body.index("3:42:10") < body.index("3:43:2")
    body = member_client.get(reverse("scan_list"), {"min_score": 200}).content.decode()
    assert "3:42:5" in body and "3:43:2" not in body
    assert "So wird bewertet" in body


def test_rating_filter_follows_rate(member_client, scans, real_scans):
    site = SiteSettings.load()
    site.rating_outstanding_points = 290  # so that every tier occurs
    site.rating_very_good_points = 260
    site.rating_medium_points = 200
    site.save()
    matches = {
        "outstanding": {"outstanding"},
        "very-good": {"outstanding", "very-good"},
        "medium": {"outstanding", "very-good", "medium"},
        "weak": {"weak"},
        "ice": {"ice"},
    }
    assert {rate(p.latest_geoscan, site)[0] for p in Planet.objects.all()} == set(matches)
    for key, tiers in matches.items():
        body = member_client.get(reverse("scan_list"), {"rating": key}).content.decode()
        for planet in Planet.objects.all():
            expected = rate(planet.latest_geoscan, site)[0] in tiers
            assert (f">{planet.coords}<" in body) == expected, (key, planet.coords)


def test_planet_detail_shows_breakdown(member_client, real_scans):
    body = member_client.get(reverse("planet_detail", args=[3, 42, 5])).content.decode()
    assert "Punkte des aktuellen Scans" in body
    assert "Gold: 30,0" in body


def test_rating_stats_command(real_scans, scans):
    out = StringIO()
    call_command("rating_stats", stdout=out)
    text = out.getvalue()
    assert "6 mit Punkten, 1 Eisquellen, 0 ohne Messwerte" in text
    # 110.25, 192.45, 210.5, 258.5, 262.5, 292.25
    assert "Minimum 110 · Median 234 · Mittelwert 221 · Maximum 292" in text
    assert "herausragend     0  (0%)" in text
    assert "sehr gut         0  (0%)" in text
    assert "mittel           3  (50%)" in text
    assert "schwach          3  (50%)" in text
    out = StringIO()
    call_command("rating_stats", "--galaxy", "3", "--step", "50", stdout=out)
    text = out.getvalue()
    assert "3 mit Punkten" in text and "Galaxie 3" in text
    assert "150–199" in text


def test_scan_highscore(member_client, member, make_user, scans):
    other = make_user("zweiter")
    submit(fixture_text("galaxy_system_2026-12-09.txt"), other)
    submit("kein Spieltext", other)  # not recognized: does not count
    response = member_client.get(reverse("scan_highscore"))
    assert response.status_code == 200
    ranking = response.context["ranking"]
    assert [row["user"] for row in ranking] == [member, other]
    assert ranking[0]["geoscans"] == 4 and ranking[0]["pastes"] == 3
    assert (ranking[1]["geoscans"], ranking[1]["systems"], ranking[1]["pastes"]) == (0, 1, 1)
    Paste.objects.filter(submitted_by=member).update(submitted_at=timezone.now() - timedelta(days=10))
    ranking = member_client.get(reverse("scan_highscore"), {"period": "7"}).context["ranking"]
    assert [row["user"] for row in ranking] == [other]
    ranking = member_client.get(reverse("scan_highscore"), {"period": "all"}).context["ranking"]
    assert ranking[0]["user"] == member


# --- saved filter presets -----------------------------------------------------------------------


def test_save_and_load_preset(member_client, member, scans):
    data = {"name": "Gute", "min_life": "110", "galaxy": "", "sort": "life", "page": "3"}
    response = member_client.post(reverse("scan_preset_save"), data)
    preset = FilterPreset.objects.get(user=member)
    assert preset.query == "min_life=110&sort=life" and not preset.is_default
    assert response.url.endswith("?min_life=110&sort=life")
    body = member_client.get(reverse("scan_list"), {"min_life": "110", "sort": "life"}).content.decode()
    assert 'class="chip active" href="?min_life=110&amp;sort=life"' in body
    # same name overwrites
    member_client.post(reverse("scan_preset_save"), {"name": "Gute", "min_life": "120"})
    assert FilterPreset.objects.get(user=member).query == "min_life=120"


def test_default_preset_loads_on_plain_list(member_client, member, scans):
    member_client.post(reverse("scan_preset_save"), {"name": "A", "galaxy": "2", "is_default": "on"})
    member_client.post(reverse("scan_preset_save"), {"name": "B", "min_life": "110", "is_default": "on"})
    assert list(FilterPreset.objects.filter(is_default=True).values_list("name", flat=True)) == ["B"]
    response = member_client.get(reverse("scan_list"))
    assert response.status_code == 302 and response.url.endswith("?min_life=110")
    assert member_client.get(reverse("scan_list"), {"alle": ""}).status_code == 200
    preset = FilterPreset.objects.get(name="B")
    member_client.post(reverse("scan_preset_default", args=[preset.pk]))
    assert not FilterPreset.objects.filter(is_default=True).exists()
    assert member_client.get(reverse("scan_list")).status_code == 200


def test_default_preset_redirect_keeps_known_fields_only(member_client, member, scans):
    query = "next=//evil.example&min_life=110"
    preset = FilterPreset.objects.create(user=member, name="Alt", query=query, is_default=True)
    response = member_client.get(reverse("scan_list"))
    assert response.status_code == 302 and response.url == reverse("scan_list") + "?min_life=110"
    preset.query = "next=//evil.example"
    preset.save()
    assert member_client.get(reverse("scan_list")).status_code == 200


def test_presets_are_personal(client, member, make_user, scans):
    preset = FilterPreset.objects.create(user=member, name="Meins", query="galaxy=2")
    other = make_user("anderer")
    client.force_login(other)
    assert "Meins" not in client.get(reverse("scan_list")).content.decode()
    assert client.post(reverse("scan_preset_delete", args=[preset.pk])).status_code == 404
    assert client.post(reverse("scan_preset_default", args=[preset.pk])).status_code == 404
    client.force_login(member)
    client.post(reverse("scan_preset_delete", args=[preset.pk]))
    assert not FilterPreset.objects.exists()


def test_guest_cannot_save_presets(client, guest, scans):
    client.force_login(guest)
    assert "Filter speichern" not in client.get(reverse("scan_list")).content.decode()
    assert client.post(reverse("scan_preset_save"), {"name": "X"}).status_code == 403
    assert not FilterPreset.objects.exists()


def test_htmx_refreshes_preset_bar(member_client, member, scans):
    FilterPreset.objects.create(user=member, name="Leben", query="min_life=110")
    response = member_client.get(reverse("scan_list"), {"min_life": "110"}, HTTP_HX_REQUEST="true")
    body = response.content.decode()
    assert 'id="preset-bar" class="preset-bar" hx-swap-oob="true"' in body
    assert 'name="min_life" value="110"' in body and "chip active" in body


# --- colonizable gravity range ------------------------------------------------------------------


def coords_in(response):
    return {planet.coords for planet, _, _ in response.context["rows"]}


def test_fits_me_filters_by_profile_gravity(member_client, member, scans):
    gravities = {p.coords: p.latest_geoscan.gravity for p in Planet.objects.select_related("latest_geoscan")}
    member.gravity_min, member.gravity_max = 0.9, 1.1
    member.save()
    response = member_client.get(reverse("scan_list"), {"fits_me": "on"})
    expected = {c for c, g in gravities.items() if g is not None and 0.9 <= g <= 1.1}
    assert expected and coords_in(response) == expected
    member.gravity_min = None  # empty: game default 0.5 g
    member.save()
    response = member_client.get(reverse("scan_list"), {"fits_me": "on"})
    assert coords_in(response) == {c for c, g in gravities.items() if g is not None and 0.5 <= g <= 1.1}


def test_fits_me_uses_game_default_without_range(member_client, member, scans):
    gravities = {p.coords: p.latest_geoscan.gravity for p in Planet.objects.select_related("latest_geoscan")}
    response = member_client.get(reverse("scan_list"), {"fits_me": "on"})
    expected = {c for c, g in gravities.items() if g is not None and 0.5 <= g <= 2}
    assert expected and coords_in(response) == expected
    assert "Gravitation 0,5 g bis 2 g (Profil)" in response.content.decode()


def test_profile_gravity_range(member_client, member):
    url = reverse("profile")
    response = member_client.post(url, {"home_planet": "", "gravity_min": "0,8", "gravity_max": "1,6"})
    assert response.status_code == 302
    member.refresh_from_db()
    assert (member.gravity_min, member.gravity_max) == (0.8, 1.6)
    assert member.gravity_updated_at is not None
    response = member_client.post(url, {"home_planet": "", "gravity_min": "2", "gravity_max": "1"})
    assert response.status_code == 200 and "Muss mindestens so groß sein" in response.content.decode()
    response = member_client.post(url, {"home_planet": "", "gravity_min": "3", "gravity_max": ""})  # above 2 g
    assert response.status_code == 200 and "Muss mindestens so groß sein" in response.content.decode()
    member_client.post(url, {"home_planet": "", "gravity_min": "", "gravity_max": ""})
    member.refresh_from_db()
    assert (member.gravity_min, member.gravity_max) == (None, None)
    assert member.gravity_range == (0.5, 2.0)


def test_planet_detail_shows_nebula(member_client, real_scans):
    SolarSystem.objects.create(galaxy=3, system=42, feature="Roter Nebel")
    body = member_client.get(reverse("planet_detail", args=[3, 42, 5])).content.decode()
    assert '<span class="badge nebula-red">Roter Nebel</span>' in body
    assert "Scannerwarnzeit +100 %" in body and "Zählt nicht in die Punkte." in body
    body = member_client.get(reverse("planet_detail", args=[3, 43, 2])).content.decode()
    assert "Scannerwarnzeit" not in body
    assert '<span class="note">braucht 7 GP Genetik</span>' in body


def test_migration_takes_game_special_points_only_if_unchanged():
    from importlib import import_module

    from django.apps import apps

    from core.models import DEFAULT_SPECIAL_POINTS, OLD_SPECIAL_POINTS

    migration = import_module("core.migrations.0012_rating_from_game")
    assert migration.NEW == DEFAULT_SPECIAL_POINTS and migration.OLD == OLD_SPECIAL_POINTS
    site = SiteSettings.load()
    site.rating_special_points = OLD_SPECIAL_POINTS.replace("\n", "\r\n")  # as a browser form saves it
    site.save()
    migration.take_game_values(apps, None)
    site.refresh_from_db()
    assert site.rating_special_points == DEFAULT_SPECIAL_POINTS
    site.rating_special_points = "Gold = 50"
    site.save()
    migration.take_game_values(apps, None)
    site.refresh_from_db()
    assert site.rating_special_points == "Gold = 50"
