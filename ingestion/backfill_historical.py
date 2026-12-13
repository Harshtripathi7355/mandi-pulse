"""Historical backfill from a data.gov.in resource that supports filtering by date.

Scope control (plan, Phase 1): a handful of commodities x 2-3 years, never all of India.
Each (arrival date) is written as one raw partition under its own source name
(default ``backfill_variety``), so backfilled rows are always distinguishable from daily captures
and re-running a date overwrites it (idempotent).

Defaults are the "Variety-wise Daily Market Prices Data of Commodity" resource and its filter
fields as confirmed with ``recon`` on 2026-12-13 (fields Arrival_Date, Commodity, Commodity_Code,
District, Grade, Market, Max_Price, Min_Price, Modal_Price, State, Variety).

Usage::

    python -m ingestion.backfill_historical recon --resource-id <id>
    python -m ingestion.backfill_historical run --resource-id <id> \\
        --commodity-field Commodity --date-field Arrival_Date --date-format %d/%m/%Y \\
        --commodities Wheat Onion Tomato --start 2024-01-01 --end 2024-01-31
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from ingestion.agmarknet_client import HISTORICAL_VARIETY_RESOURCE, AgmarknetClient
from ingestion.config import get_settings
from ingestion.raw_zone import partition_dir, records_checksum, write_partition

log = logging.getLogger("backfill")

DEFAULT_COMMODITIES = [
    "Wheat",
    "Paddy(Dhan)(Common)",  # spelling until 2024
    "Paddy(Common)",  # spelling from 2025
    "Onion",
    "Tomato",
    "Potato",
    "Soyabean",
    "Mustard",
    "Cotton",
]


def daterange(start: date, end: date):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def recon(client: AgmarknetClient) -> dict:
    page = client.fetch_page(0, limit=3)
    out = {
        "title": page.get("title"),
        "total": page.get("total"),
        "updated": page.get("updated") or page.get("updated_date"),
        "fields": [f.get("id") if isinstance(f, dict) else f for f in page.get("field") or []],
        "sample": (page.get("records") or [])[:2],
    }
    return out


def backfill_day(
    client: AgmarknetClient,
    raw_dir: Path,
    day: date,
    commodities: list[str],
    *,
    source: str,
    commodity_field: str,
    date_field: str,
    date_format: str,
    skip_existing: bool = True,
) -> tuple[str, int]:
    part = partition_dir(raw_dir, source, day)
    if skip_existing and (part / "_manifest.json").exists():
        return "skipped", 0
    started = datetime.now(UTC)
    records, pages = [], 0
    per_commodity = {}
    for commodity in commodities:
        result = client.fetch_all(
            filters={commodity_field: commodity, date_field: day.strftime(date_format)}
        )
        records.extend(result.records)
        pages += result.pages
        per_commodity[commodity] = len(result.records)
    manifest = {
        "source": source,
        "resource_id": client.resource_id,
        "ingest_date": day.isoformat(),
        "backfill_for_arrival_date": day.isoformat(),
        "pages": pages,
        "total_reported": len(records),
        "checksum_sha256": records_checksum(records),
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "status": "success" if records else "empty",
        "filters": {
            "commodity_field": commodity_field,
            "date_field": date_field,
            "date_format": date_format,
        },
        "rows_per_commodity": per_commodity,
    }
    # empty days (holidays, no trading) are recorded too, so the gap is explicit and not refetched
    write_partition(raw_dir, source, day, records, manifest)
    return manifest["status"], len(records)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    parser = argparse.ArgumentParser(description="Historical backfill")
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("recon")
    r.add_argument("--resource-id", default=HISTORICAL_VARIETY_RESOURCE)
    b = sub.add_parser("run")
    b.add_argument("--resource-id", default=HISTORICAL_VARIETY_RESOURCE)
    b.add_argument("--commodities", nargs="+", default=DEFAULT_COMMODITIES)
    b.add_argument("--commodity-field", default="Commodity")
    b.add_argument("--date-field", default="Arrival_Date")
    b.add_argument("--date-format", default="%d/%m/%Y")
    b.add_argument("--start", type=date.fromisoformat, required=True)
    b.add_argument("--end", type=date.fromisoformat, required=True)
    b.add_argument("--source", default="backfill_variety")
    b.add_argument("--raw-dir", type=Path, default=settings.raw_dir)
    b.add_argument("--refetch", action="store_true", help="overwrite days already backfilled")
    b.add_argument("--workers", type=int, default=3, help="days fetched in parallel")
    # data.gov.in answers in about a second but sometimes never answers a request at all;
    # a short read timeout plus the client's retries beats waiting 60 s for each of those.
    b.add_argument("--timeout", type=float, default=15.0, help="per-request timeout (s)")
    args = parser.parse_args(argv)

    if not settings.api_key:
        log.error("DATA_GOV_IN_API_KEY is not set")
        return 1
    if args.cmd == "recon":
        with AgmarknetClient(settings.api_key, args.resource_id, page_size=1000) as client:
            print(json.dumps(recon(client), indent=2, ensure_ascii=False))
        return 0

    totals = run_days(settings.api_key, args)
    print(json.dumps(totals))
    return 1 if totals["failed"] else 0


def run_days(api_key: str, args: argparse.Namespace) -> dict[str, int]:
    """Backfill every day in [start, end] with ``args.workers`` days in flight.

    Each worker thread keeps its own HTTP client. A day whose requests keep failing is logged
    and left unwritten (a re-run picks it up); it does not stop the other days.
    """
    local = threading.local()
    clients: list[AgmarknetClient] = []
    lock = threading.Lock()

    def client() -> AgmarknetClient:
        if getattr(local, "client", None) is None:
            local.client = AgmarknetClient(
                api_key, args.resource_id, page_size=1000, timeout=args.timeout
            )
            with lock:
                clients.append(local.client)
        return local.client

    def work(day: date) -> tuple[str, int]:
        return backfill_day(
            client(),
            args.raw_dir,
            day,
            args.commodities,
            source=args.source,
            commodity_field=args.commodity_field,
            date_field=args.date_field,
            date_format=args.date_format,
            skip_existing=not args.refetch,
        )

    totals = {"days": 0, "rows": 0, "empty": 0, "skipped": 0, "failed": 0}
    try:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(work, d): d for d in daterange(args.start, args.end)}
            for fut in as_completed(futures):
                day = futures[fut]
                totals["days"] += 1
                try:
                    status, n = fut.result()
                except Exception as exc:  # noqa: BLE001 - one bad day must not stop the rest
                    totals["failed"] += 1
                    log.error("%s failed: %s: %s", day, type(exc).__name__, exc)
                    continue
                totals["rows"] += n
                totals["empty"] += status == "empty"
                totals["skipped"] += status == "skipped"
                log.info("%s %s rows=%s", day, status, n)
    finally:
        for c in clients:
            c.close()
    return totals


if __name__ == "__main__":
    sys.exit(main())
