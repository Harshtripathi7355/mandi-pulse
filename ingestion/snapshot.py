"""Capture one full snapshot of the Agmarknet daily-price API into the raw zone.

Usage::

    python -m ingestion.snapshot                    # today's date (IST)
    python -m ingestion.snapshot --date 2026-12-20  # explicit ingest date
    python -m ingestion.snapshot --max-pages 2      # quick smoke run

The API keeps only a current window, so this has to run every day (GitHub Actions cron);
whatever is not captured today is gone tomorrow.
"""

from __future__ import annotations

import argparse
import collections
import logging
import sys
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ingestion.agmarknet_client import CURRENT_DAILY_PRICE_RESOURCE, AgmarknetClient
from ingestion.config import get_settings
from ingestion.raw_zone import partition_dir, records_checksum, write_partition

log = logging.getLogger("snapshot")

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_SOURCE = "agmarknet"

EXIT_OK = 0
EXIT_EMPTY = 2


def today_ist() -> date:
    return datetime.now(IST).date()


def summarise(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Small profile stored in the manifest (cheap recon without loading the data)."""

    def get(rec: dict[str, Any], key: str) -> Any:
        # field names have been seen in both lower and Title case across resources
        return rec.get(key, rec.get(key.title(), rec.get(key.capitalize())))

    arrival = collections.Counter(str(get(r, "arrival_date")) for r in records)
    return {
        "distinct_states": len({get(r, "state") for r in records}),
        "distinct_markets": len({(get(r, "state"), get(r, "market")) for r in records}),
        "distinct_commodities": len({get(r, "commodity") for r in records}),
        "rows_per_arrival_date": dict(sorted(arrival.items())),
    }


def run_snapshot(
    *,
    api_key: str,
    raw_dir: Path,
    ingest_date: date,
    resource_id: str = CURRENT_DAILY_PRICE_RESOURCE,
    source: str = DEFAULT_SOURCE,
    page_size: int = 1000,
    max_pages: int | None = None,
    client: AgmarknetClient | None = None,
) -> tuple[int, dict[str, Any]]:
    started = datetime.now(UTC)
    own_client = client is None
    client = client or AgmarknetClient(api_key, resource_id, page_size=page_size)
    try:
        records: list[dict[str, Any]] = []
        pages = 0
        first: dict[str, Any] = {}
        for page in client.iter_pages():
            if pages == 0:
                first = page
            pages += 1
            records.extend(page.get("records") or [])
            if max_pages and pages >= max_pages:
                break
    finally:
        if own_client:
            client.close()

    total_reported = first.get("total")
    try:
        total_reported = int(total_reported)
    except (TypeError, ValueError):
        total_reported = None

    if not records:
        status = "empty"
    elif max_pages:
        status = "sample"
    elif total_reported is not None and len(records) < total_reported:
        status = "partial"
    else:
        status = "success"

    manifest: dict[str, Any] = {
        "source": source,
        "resource_id": resource_id,
        "ingest_date": ingest_date.isoformat(),
        "pages": pages,
        "total_reported": total_reported,
        "checksum_sha256": records_checksum(records),
        "started_at": started.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(),
        "status": status,
        "api_meta": {
            k: first.get(k)
            for k in ("title", "updated", "updated_date", "version", "index_name", "created")
            if k in first
        },
        "fields": [f.get("id") if isinstance(f, dict) else f for f in first.get("field") or []],
        "profile": summarise(records),
    }

    if status == "empty":
        existing = partition_dir(raw_dir, source, ingest_date)
        log.error(
            "API returned 0 records; not touching %s (exists=%s)", existing, existing.exists()
        )
        return EXIT_EMPTY, manifest

    path = write_partition(raw_dir, source, ingest_date, records, manifest)
    log.info("wrote %s rows in %s pages to %s (status=%s)", len(records), pages, path, status)
    if status == "partial":
        log.warning(
            "API reported total=%s but only %s rows were read", total_reported, len(records)
        )
    return EXIT_OK, manifest


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    settings = get_settings()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", type=date.fromisoformat, default=None, help="ingest date")
    parser.add_argument("--resource-id", default=CURRENT_DAILY_PRICE_RESOURCE)
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument("--raw-dir", type=Path, default=settings.raw_dir)
    parser.add_argument("--page-size", type=int, default=1000)
    parser.add_argument("--max-pages", type=int, default=None)
    args = parser.parse_args(argv)

    if not settings.api_key:
        log.error("DATA_GOV_IN_API_KEY is not set (see .env.example)")
        return 1

    code, manifest = run_snapshot(
        api_key=settings.api_key,
        raw_dir=args.raw_dir,
        ingest_date=args.date or today_ist(),
        resource_id=args.resource_id,
        source=args.source,
        page_size=args.page_size,
        max_pages=args.max_pages,
    )
    rows = sum(manifest["profile"]["rows_per_arrival_date"].values())
    print(
        f"status={manifest['status']} rows={rows} pages={manifest['pages']}"
        f" total_reported={manifest['total_reported']}"
    )
    return code


if __name__ == "__main__":
    sys.exit(main())
