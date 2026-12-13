from __future__ import annotations

import os
import shutil
from datetime import date

import httpx
import respx
from tenacity import wait_none

from ingestion.agmarknet_client import BASE_URL, CURRENT_DAILY_PRICE_RESOURCE, AgmarknetClient
from ingestion.raw_zone import list_partitions, partition_dir, read_manifest, read_partition
from ingestion.snapshot import EXIT_EMPTY, EXIT_OK, run_snapshot
from ingestion.tests.conftest import envelope, make_record

URL = f"{BASE_URL}/{CURRENT_DAILY_PRICE_RESOURCE}"
D = date(2026, 12, 13)


def _client() -> AgmarknetClient:
    return AgmarknetClient("k", page_size=3, sleep_between_pages=0, retry_wait=wait_none())


@respx.mock
def test_snapshot_writes_partition_and_manifest(tmp_path, paged_api):
    side_effect, expected = paged_api(7)
    respx.get(URL).mock(side_effect=side_effect)
    code, manifest = run_snapshot(api_key="k", raw_dir=tmp_path, ingest_date=D, client=_client())
    assert code == EXIT_OK
    part = partition_dir(tmp_path, "agmarknet", D)
    assert read_partition(part) == expected
    m = read_manifest(part)
    assert m["rows"] == 7
    assert m["pages"] == 3
    assert m["status"] == "success"
    assert m["total_reported"] == 7
    assert m["profile"]["distinct_markets"] == 7
    assert m["profile"]["rows_per_arrival_date"] == {"13/12/2026": 7}
    assert len(m["checksum_sha256"]) == 64
    assert manifest["checksum_sha256"] == m["checksum_sha256"]


@respx.mock
def test_snapshot_is_idempotent(tmp_path, paged_api):
    side_effect, _ = paged_api(5)
    respx.get(URL).mock(side_effect=side_effect)
    run_snapshot(api_key="k", raw_dir=tmp_path, ingest_date=D, client=_client())
    part = partition_dir(tmp_path, "agmarknet", D)
    first_bytes = (part / "part-000.json.gz").read_bytes()
    run_snapshot(api_key="k", raw_dir=tmp_path, ingest_date=D, client=_client())
    assert len(read_partition(part)) == 5  # overwritten, not appended
    assert (part / "part-000.json.gz").read_bytes() == first_bytes  # deterministic
    assert len(list_partitions(tmp_path, "agmarknet")) == 1
    leftovers = [p.name for p in (tmp_path / "agmarknet").iterdir() if p.name.startswith(".")]
    assert leftovers == []


@respx.mock
def test_empty_response_never_overwrites(tmp_path, paged_api):
    side_effect, _ = paged_api(4)
    respx.get(URL).mock(side_effect=side_effect)
    run_snapshot(api_key="k", raw_dir=tmp_path, ingest_date=D, client=_client())

    respx.get(URL).mock(return_value=httpx.Response(200, json=envelope([], 0, 0)))
    code, manifest = run_snapshot(api_key="k", raw_dir=tmp_path, ingest_date=D, client=_client())
    assert code == EXIT_EMPTY
    assert manifest["status"] == "empty"
    assert len(read_partition(partition_dir(tmp_path, "agmarknet", D))) == 4


@respx.mock
def test_partial_when_fewer_rows_than_total(tmp_path):
    # API claims 10 rows but the second page is empty
    pages = [
        httpx.Response(200, json=envelope([make_record(i) for i in range(3)], 10, 0)),
        httpx.Response(200, json=envelope([], 10, 3)),
    ]
    respx.get(URL).mock(side_effect=pages)
    code, manifest = run_snapshot(api_key="k", raw_dir=tmp_path, ingest_date=D, client=_client())
    assert code == EXIT_OK
    assert manifest["status"] == "partial"


@respx.mock
def test_max_pages_marks_sample(tmp_path, paged_api):
    side_effect, _ = paged_api(9)
    respx.get(URL).mock(side_effect=side_effect)
    _, manifest = run_snapshot(
        api_key="k", raw_dir=tmp_path, ingest_date=D, client=_client(), max_pages=1
    )
    assert manifest["status"] == "sample"
    assert read_manifest(partition_dir(tmp_path, "agmarknet", D))["rows"] == 3


def test_list_partitions_ignores_leftover_backups(tmp_path):
    from ingestion.raw_zone import write_partition

    write_partition(tmp_path, "agmarknet", D, [make_record(1)], {"status": "success"})
    leftover = partition_dir(tmp_path, "agmarknet", D).with_name(f"ingest_date={D}.old")
    shutil.copytree(partition_dir(tmp_path, "agmarknet", D), leftover)
    assert [p.name for p in list_partitions(tmp_path, "agmarknet")] == [f"ingest_date={D}"]


def test_write_partition_retries_while_locked(tmp_path, monkeypatch):
    import ingestion.raw_zone as rz

    real_replace, calls = os.replace, []

    def flaky_replace(src, dst):
        calls.append(src)
        if len(calls) < 3:
            raise PermissionError("[WinError 5] Access is denied")
        real_replace(src, dst)

    monkeypatch.setattr(rz.os, "replace", flaky_replace)
    monkeypatch.setattr(rz.time, "sleep", lambda s: None)
    target = rz.write_partition(tmp_path, "agmarknet", D, [make_record(1)], {"status": "success"})
    assert len(calls) == 3 and len(read_partition(target)) == 1
