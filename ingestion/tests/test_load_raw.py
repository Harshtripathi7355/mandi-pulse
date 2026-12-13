from __future__ import annotations

from datetime import date

import duckdb

from ingestion.load_raw import load_all, normalise_record
from ingestion.raw_zone import write_partition
from ingestion.tests.conftest import make_record

D1 = date(2026, 12, 13)
D2 = date(2026, 12, 14)


def _write(raw, d, n, **kw):
    recs = [make_record(i, **kw) for i in range(n)]
    write_partition(
        raw,
        "agmarknet",
        d,
        recs,
        {"source": "agmarknet", "ingest_date": d.isoformat(), "status": "success", "pages": 1},
    )
    return recs


def test_normalise_handles_title_case_and_extra_keys():
    rec = {"State": "Punjab", "Arrival_Date": "01/12/2026", "Modal_Price": 2100, "Foo": "bar"}
    out = normalise_record(rec)
    assert out["state"] == "Punjab"
    assert out["arrival_date"] == "01/12/2026"
    assert out["modal_price"] == "2100"  # kept as text
    assert out["market"] is None
    assert '"Foo": "bar"' in out["_extra"]
    assert len(out["_record_hash"]) == 32


def test_load_is_idempotent(tmp_path):
    raw, db = tmp_path / "raw", tmp_path / "w.duckdb"
    _write(raw, D1, 5)
    _write(raw, D2, 3)
    assert load_all(db, raw) == 8
    assert load_all(db, raw) == 8  # reload
    con = duckdb.connect(str(db))
    assert con.execute("select count(*) from raw.agmarknet_prices").fetchone()[0] == 8
    by_date = dict(
        con.execute("select _ingest_date, count(*) from raw.agmarknet_prices group by 1").fetchall()
    )
    assert by_date == {D1: 5, D2: 3}
    assert con.execute("select count(*) from raw.ingest_manifests").fetchone()[0] == 2
    src_file = con.execute(
        "select distinct _source_file from raw.agmarknet_prices where _ingest_date = ?", [D1]
    ).fetchone()[0]
    assert src_file == "agmarknet/ingest_date=2026-12-13/part-000.json.gz"


def test_reload_single_date_replaces_only_that_date(tmp_path):
    raw, db = tmp_path / "raw", tmp_path / "w.duckdb"
    _write(raw, D1, 5)
    _write(raw, D2, 3)
    load_all(db, raw)
    _write(raw, D1, 2, commodity="Onion")  # re-captured with different content
    load_all(db, raw, only_date=D1)
    con = duckdb.connect(str(db))
    rows = con.execute(
        "select _ingest_date, commodity, count(*) from raw.agmarknet_prices group by all order by 1"
    ).fetchall()
    assert rows == [(D1, "Onion", 2), (D2, "Wheat", 3)]


def test_missing_raw_dir_loads_nothing(tmp_path):
    assert load_all(tmp_path / "w.duckdb", tmp_path / "nope") == 0


def test_load_reference_handles_missing_and_empty_files(tmp_path):
    from ingestion.load_reference import load_reference

    empty = tmp_path / "empty.csv"
    empty.write_text("canonical_market_id,lat,lon,geocode_confidence,geocode_query\n")
    out = load_reference(tmp_path / "w.duckdb", tmp_path / "missing.csv", empty)
    assert out == {"aliases": 0, "geocodes": 0}
