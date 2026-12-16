from __future__ import annotations

import pytest

from entity_resolution.geocode import GeocodeCache, geocode_markets
from entity_resolution.match_markets import (
    RawMarket,
    _decision_key,
    load_state_names,
    resolve,
    score,
    standard_state,
)
from entity_resolution.normalize import (
    has_boilerplate,
    market_id,
    normalize_market_name,
    slug,
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("SIRSA APMC", "sirsa"),
        ("Fatehabad (F&V)", "fatehabad"),
        ("Fatehabad (F & V)", "fatehabad"),
        ("Athur(Uzhavar Sandhai )", "athur"),
        ("Lasalgaon(Niphad)", "lasalgaon niphad"),
        ("  Kurukshetra   Grain Market ", "kurukshetra"),
        ("Azadpur Market Yard", "azadpur"),
        ("", ""),
        (None, ""),
    ],
)
def test_normalize(raw, expected):
    assert normalize_market_name(raw) == expected


def test_market_id_and_slug():
    assert market_id("Madhya Pradesh", "Dewas", "Dewas") == "madhya-pradesh__dewas__dewas"
    assert slug("Lasalgaon(Niphad)") == "lasalgaon-niphad"
    assert slug("Bélgaum") == "belgaum"


def test_has_boilerplate():
    assert has_boilerplate("Sirsa APMC")
    assert not has_boilerplate("Lasalgaon(Niphad)")


def test_score_exact_after_normalisation():
    assert score("Sirsa", "SIRSA APMC") == 100
    assert 75 <= score("Sirsa", "Sirasa") < 100
    assert score("Sirsa", "Hisar") < 75


def test_score_numbering_and_yard_type():
    # different numbering: never the same market
    assert score("Mannargudi I(Uzhavar Sandhai )", "Mannargudi II(Uzhavar Sandhai )") == 0
    # same town, different yard type: review band at most, never auto-merged
    assert 75 <= score("Sendhwa APMC", "Sendhwa(F&V) APMC") <= 90
    assert score("Faridabad APMC", "New Grain Market , Faridabad APMC") <= 90
    # the shared Uzhavar Sandhai suffix no longer makes different towns look alike
    assert score("Athur(Uzhavar Sandhai )", "Mettur(Uzhavar Sandhai )") < 75
    assert score("Mecheri(Uzhavar Sandhai)", "Mecheri (Uzhavar Sandhai )") == 100
    assert score("Fatehabad", "Fatehabad (F & V)") <= 90
    # a sub yard is a separate site (real data, Gujarat/Morbi, scored 100 before)
    assert 75 <= score("Vankaner", "Vankaner(Sub yard)") <= 90


def _m(market, n=1, state="Haryana", district="Sirsa"):
    return RawMarket(state, district, market, n)


def test_blocking_never_merges_across_districts():
    aliases, _ = resolve([_m("Sirsa"), _m("Sirsa", district="Hisar")])
    assert len({a.canonical_market_id for a in aliases}) == 2


def test_renamed_district_links_same_markets():
    # Belgaum was renamed Belagavi: the same mandis appear under both district names
    old = [_m(x, 5, "Karnataka", "Belgaum") for x in ("Gokak APMC", "Athani", "Bailahongal")]
    new = [_m(x, 5, "Karnataka", "Belagavi") for x in ("Gokak", "Athani APMC", "Nippani")]
    aliases, review = resolve(old + new)
    ids = {(a.district, a.market): a.canonical_market_id for a in aliases}
    assert ids[("Belgaum", "Gokak APMC")] == ids[("Belagavi", "Gokak")]
    assert ids[("Belgaum", "Athani")] == ids[("Belagavi", "Athani APMC")]
    # names found in one district only stay separate
    assert len(set(ids.values())) == 4
    methods = {(a.district, a.market): a.method for a in aliases}
    assert "district_merge" in {methods[("Belgaum", "Gokak APMC")], methods[("Belagavi", "Gokak")]}
    assert review == []


def test_district_merge_needs_shared_names_yard_type_and_numbering():
    # one common town name is not enough to link two districts
    aliases, _ = resolve([_m("Rampur", 1, "UP", "A"), _m("Rampur", 1, "UP", "B")])
    assert len({a.canonical_market_id for a in aliases}) == 2
    # linked districts, but different yard type or numbering: never merged across districts
    markets = [
        _m("Gokak", 1, "K", "Belgaum"),
        _m("Athani", 1, "K", "Belgaum"),
        _m("Nandgad(F&V)", 1, "K", "Belgaum"),
        _m("Kudchi I", 1, "K", "Belgaum"),
        _m("Gokak", 1, "K", "Belagavi"),
        _m("Athani", 1, "K", "Belagavi"),
        _m("Nandgad", 1, "K", "Belagavi"),
        _m("Kudchi II", 1, "K", "Belagavi"),
    ]
    aliases, _ = resolve(markets)
    assert len({a.canonical_market_id for a in aliases}) == 6
    # different states are never linked
    aliases, _ = resolve(
        [_m(x, 1, "S1", "D") for x in ("Gokak", "Athani")]
        + [_m(x, 1, "S2", "D") for x in ("Gokak", "Athani")]
    )
    assert len({a.canonical_market_id for a in aliases}) == 4


def test_district_merge_veto_and_stable_ids():
    markets = [
        _m("Gokak", 9, "Karnataka", "Belgaum"),
        _m("Athani", 1, "Karnataka", "Belgaum"),
        _m("Gokak", 1, "Karnataka", "Belagavi"),
        _m("Athani", 1, "Karnataka", "Belagavi"),
    ]
    veto = {_decision_key("Karnataka", "Belagavi|Belgaum", "Athani", "Athani"): False}
    aliases, _ = resolve(markets, decisions=veto)
    assert len({a.canonical_market_id for a in aliases}) == 3
    prev = {_m("Gokak", 1, "Karnataka", "Belagavi").key: "karnataka__belagavi__gokak"}
    aliases, _ = resolve(markets, previous=prev)
    gokak = {a.canonical_market_id for a in aliases if a.market == "Gokak"}
    assert gokak == {"karnataka__belagavi__gokak"}


def test_state_names_seed_unifies_source_spellings():
    # the daily API says "Keralam", the historical resource "Kerala": one block, one state
    names = load_state_names()
    assert standard_state("Keralam", names) == standard_state("Kerala", names) == "Kerala"
    assert standard_state(" keralam ", names) == "Kerala"
    assert standard_state("Uttrakhand", names) == "Uttarakhand"
    assert standard_state("Punjab", names) == "Punjab"


def test_auto_merge_review_and_singletons():
    aliases, review = resolve([_m("Sirsa", 10), _m("SIRSA APMC", 3), _m("Sirasa"), _m("Ellenabad")])
    ids = {a.market: a.canonical_market_id for a in aliases}
    assert ids["Sirsa"] == ids["SIRSA APMC"] == "haryana__sirsa__sirsa"
    assert ids["Sirasa"] != ids["Sirsa"]  # in the review band, not auto-merged
    assert ids["Ellenabad"] == "haryana__sirsa__ellenabad"
    assert {(p.market_a, p.market_b) for p in review} == {
        ("Sirasa", "SIRSA APMC"),
        ("Sirasa", "Sirsa"),
    }


def test_review_queue_reason_and_order():
    _, review = resolve([_m("Bhopal", 50), _m("Bhopal(F&V)", 5), _m("Sirsa", 9), _m("Sirasa", 2)])
    assert [(p.reason, p.market_a, p.market_b) for p in review] == [
        ("spelling", "Sirasa", "Sirsa"),
        ("yard_type", "Bhopal", "Bhopal(F&V)"),
    ]
    assert (review[0].rows_a, review[0].rows_b) == (2, 9)


def test_review_queue_skips_pairs_merged_transitively():
    decisions = {_decision_key("Haryana", "Sirsa", "Sirasa", "Sirsa"): True}
    aliases, review = resolve([_m("Sirsa"), _m("SIRSA APMC"), _m("Sirasa")], decisions=decisions)
    assert len({a.canonical_market_id for a in aliases}) == 1
    assert review == []


def test_human_no_overrides_auto_merge():
    decisions = {_decision_key("Haryana", "Sirsa", "Sirsa", "SIRSA APMC"): False}
    aliases, _ = resolve([_m("Sirsa"), _m("SIRSA APMC")], decisions=decisions)
    assert len({a.canonical_market_id for a in aliases}) == 2


def test_canonical_name_prefers_clean_spelling():
    aliases, _ = resolve([_m("SIRSA APMC", 100), _m("Sirsa", 1)])
    assert {a.canonical_market_name for a in aliases} == {"Sirsa"}


def test_ids_are_stable_across_runs():
    prev = {_m("Sirsa APMC").key: "haryana__sirsa__old-id"}
    aliases, _ = resolve([_m("Sirsa", 50), _m("Sirsa APMC", 1)], previous=prev)
    assert {a.canonical_market_id for a in aliases} == {"haryana__sirsa__old-id"}


def test_geocode_uses_cache_state_check_and_fallback(tmp_path):
    calls = []

    def fake_fetch(q):
        calls.append(q)
        if q == "Sirsa, Sirsa, Haryana, India":
            # wrong state first, right state second
            return [
                {"lat": "1", "lon": "1", "address": {"state": "Rajasthan"}},
                {"lat": "29.53", "lon": "75.03", "address": {"state": "Haryana"}},
            ]
        if q.startswith("Nowhere,"):
            return []
        if q == "Sirsa, Haryana, India":
            return [{"lat": "29.5", "lon": "75.0", "address": {"state": "Haryana"}}]
        return []

    markets = [
        {
            "canonical_market_id": "a",
            "canonical_market_name": "Sirsa",
            "district": "Sirsa",
            "state": "Haryana",
        },
        {
            "canonical_market_id": "b",
            "canonical_market_name": "Nowhere",
            "district": "Sirsa",
            "state": "Haryana",
        },
    ]
    cache = GeocodeCache(tmp_path / "cache.csv")
    rows = geocode_markets(markets, cache, fake_fetch)
    assert rows[0]["lat"] == 29.53 and rows[0]["geocode_confidence"] == "market"
    assert rows[1]["geocode_confidence"] == "district_centroid" and rows[1]["lat"] == 29.5
    cache.save()

    calls.clear()
    rows2 = geocode_markets(markets, GeocodeCache(tmp_path / "cache.csv"), fake_fetch)
    assert calls == []  # everything served from the cache
    assert rows2 == rows


def test_geocode_query_cleaning():
    from entity_resolution.geocode import _state_matches, canonical_state, place_name

    assert place_name("Sendhwa(F&V) APMC") == "Sendhwa"
    assert place_name("Athur(Uzhavar Sandhai )") == "Athur"
    assert place_name("Kozhikode(Calicut)") == "Kozhikode"
    assert place_name("Azadpur") == "Azadpur"
    assert canonical_state("NCT of Delhi") == "Delhi"
    assert _state_matches({"address": {"state": "Delhi"}}, "NCT of Delhi")
    assert _state_matches({"address": {"state": "Kerala"}}, "Keralam")


def test_geocode_limit_keeps_markets_pending(tmp_path):
    markets = [
        {
            "canonical_market_id": str(i),
            "canonical_market_name": f"M{i}",
            "district": "D",
            "state": "S",
        }
        for i in range(3)
    ]
    rows = geocode_markets(markets, GeocodeCache(tmp_path / "c.csv"), lambda q: [], limit=1)
    assert len(rows) == 3
    assert [r["geocode_confidence"] for r in rows] == ["not_found", "pending", "pending"]


def test_evaluation_metrics_and_sampling():
    from entity_resolution.evaluate import candidate_pairs, metrics, sample_pairs

    rows = [
        {"score": 100, "label": "Y"},  # tp
        {"score": 95, "label": "N"},  # fp
        {"score": 80, "label": "Y"},  # fn at 92
        {"score": 40, "label": "N"},  # tn
    ]
    m = metrics(rows, 92)
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (1, 1, 1, 1)
    assert m["precision"] == 0.5 and m["recall"] == 0.5 and m["f1"] == 0.5

    markets = [_m(x) for x in ["Sirsa", "SIRSA APMC", "Sirasa", "Ellenabad", "Kalanwali"]]
    pairs = candidate_pairs(markets + [_m("Hisar", district="Hisar")])
    assert len(pairs) == 10  # C(5,2) within Sirsa; Hisar is alone in its block
    sample = sample_pairs(pairs, 4)
    assert len(sample) == 4
    assert sample == sorted(sample, key=lambda p: -p[2])


def test_output_does_not_depend_on_input_order():
    markets = [
        _m("JASDAN APMC", 3, "Gujarat", "Rajkot"),
        _m("Jasdan APMC", 3, "Gujarat", "Rajkot"),
        _m("Jasdan", 9, "Gujarat", "Rajkot"),
        _m("Gokak", 1, "Karnataka", "Belgaum"),
        _m("Athani", 1, "Karnataka", "Belgaum"),
        _m("Gokak APMC", 1, "Karnataka", "Belagavi"),
        _m("Athani", 1, "Karnataka", "Belagavi"),
    ]
    first = resolve(markets)
    assert resolve(list(reversed(markets))) == first
    assert resolve(markets[3:] + markets[:3]) == first
