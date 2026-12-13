from __future__ import annotations

from datetime import date

import httpx
import respx
from tenacity import wait_none

from ingestion.agmarknet_client import BASE_URL, AgmarknetClient
from ingestion.backfill_historical import backfill_day, recon
from ingestion.raw_zone import partition_dir, read_manifest, read_partition
from ingestion.tests.conftest import envelope, make_record

RID = "hist-resource"
URL = f"{BASE_URL}/{RID}"


def _client():
    return AgmarknetClient("k", RID, page_size=10, sleep_between_pages=0, retry_wait=wait_none())


@respx.mock
def test_backfill_day_filters_and_partition(tmp_path):
    def side_effect(request):
        p = request.url.params
        assert p["filters[Arrival_Date]"] == "05/01/2024"
        commodity = p["filters[Commodity]"]
        recs = [make_record(i, commodity=commodity, arrival_date="05/01/2024") for i in range(2)]
        return httpx.Response(200, json=envelope(recs, 2, 0))

    route = respx.get(URL).mock(side_effect=side_effect)
    status, n = backfill_day(
        _client(),
        tmp_path,
        date(2024, 1, 5),
        ["Wheat", "Onion"],
        source="backfill_variety",
        commodity_field="Commodity",
        date_field="Arrival_Date",
        date_format="%d/%m/%Y",
    )
    assert (status, n) == ("success", 4)
    assert route.call_count == 2
    part = partition_dir(tmp_path, "backfill_variety", date(2024, 1, 5))
    assert {r["commodity"] for r in read_partition(part)} == {"Wheat", "Onion"}
    assert read_manifest(part)["rows_per_commodity"] == {"Wheat": 2, "Onion": 2}

    # second call skips the day (idempotent, no API calls)
    status, _ = backfill_day(
        _client(),
        tmp_path,
        date(2024, 1, 5),
        ["Wheat", "Onion"],
        source="backfill_variety",
        commodity_field="Commodity",
        date_field="Arrival_Date",
        date_format="%d/%m/%Y",
    )
    assert status == "skipped"
    assert route.call_count == 2


@respx.mock
def test_empty_day_is_recorded(tmp_path):
    respx.get(URL).mock(return_value=httpx.Response(200, json=envelope([], 0, 0)))
    status, n = backfill_day(
        _client(),
        tmp_path,
        date(2024, 1, 26),
        ["Wheat"],
        source="b",
        commodity_field="c",
        date_field="d",
        date_format="%d/%m/%Y",
    )
    assert (status, n) == ("empty", 0)
    assert read_manifest(partition_dir(tmp_path, "b", date(2024, 1, 26)))["status"] == "empty"


@respx.mock
def test_recon_reports_fields():
    payload = envelope([make_record(1)], 99, 0)
    payload["field"] = [{"id": "State"}, {"id": "Arrival_Date"}]
    respx.get(URL).mock(return_value=httpx.Response(200, json=payload))
    out = recon(_client())
    assert out["fields"] == ["State", "Arrival_Date"]
    assert out["total"] == 99


@respx.mock
def test_run_days_parallel_continues_past_a_failed_day(tmp_path):
    import argparse

    from ingestion.backfill_historical import run_days
    from ingestion.raw_zone import list_partitions

    def side_effect(request):
        day = request.url.params["filters[Arrival_Date]"]
        if day == "02/01/2024":
            return httpx.Response(403, text="forbidden")  # not retryable: fails at once
        return httpx.Response(200, json=envelope([make_record(1, arrival_date=day)], 1, 0))

    respx.get(URL).mock(side_effect=side_effect)
    args = argparse.Namespace(
        resource_id=RID,
        timeout=5.0,
        workers=3,
        raw_dir=tmp_path,
        commodities=["Onion"],
        source="backfill_variety",
        commodity_field="Commodity",
        date_field="Arrival_Date",
        date_format="%d/%m/%Y",
        refetch=False,
        start=date(2024, 1, 1),
        end=date(2024, 1, 4),
    )
    totals = run_days("k", args)
    assert totals == {"days": 4, "rows": 3, "empty": 0, "skipped": 0, "failed": 1}
    written = [p.name for p in list_partitions(tmp_path, "backfill_variety")]
    assert written == [f"ingest_date=2024-01-0{d}" for d in (1, 3, 4)]

    # a re-run only fetches the failed day
    respx.get(URL).mock(return_value=httpx.Response(200, json=envelope([make_record(1)], 1, 0)))
    assert run_days("k", args)["skipped"] == 3
