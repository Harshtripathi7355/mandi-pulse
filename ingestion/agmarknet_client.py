"""HTTP client for the data.gov.in OGD API (Agmarknet daily mandi prices).

The API is paginated with ``offset``/``limit`` and returns a JSON envelope:

    {"total": 12345, "count": 1000, "offset": "0", "limit": "1000",
     "records": [...], "field": [...], "status": "ok", ...}

This client:
  * walks every page until all ``total`` records are read (or a page comes back empty)
  * retries transport errors, 429 and 5xx with exponential backoff (tenacity)
  * sleeps between pages to stay polite
  * never logs the API key
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)
from tenacity.wait import wait_base

log = logging.getLogger(__name__)
# httpx logs every request URL at INFO, and the URL carries the api-key query parameter.
logging.getLogger("httpx").setLevel(logging.WARNING)

BASE_URL = "https://api.data.gov.in/resource"

# "Current Daily Price of Various Commodities from Various Markets (Mandi)"
CURRENT_DAILY_PRICE_RESOURCE = "9ef84268-d588-465a-a308-a864a43d0070"
# "Variety-wise Daily Market Prices Data of Commodity": history since 2006, filterable by
# Commodity and Arrival_Date (dd/mm/yyyy). Used by ingestion.backfill_historical.
HISTORICAL_VARIETY_RESOURCE = "35985678-0d79-46b4-9ed6-6f13308a1d24"

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class ApiError(RuntimeError):
    """A non-retryable error returned by the API (bad key, bad resource, error envelope)."""


class RetryableApiError(RuntimeError):
    """A transient error (429/5xx) that is worth retrying."""


def _is_retryable(exc: BaseException) -> bool:
    return isinstance(exc, RetryableApiError | httpx.TransportError)


@dataclass
class FetchResult:
    records: list[dict[str, Any]]
    pages: int
    total_reported: int | None
    fields: list[dict[str, Any]] = field(default_factory=list)
    envelope_meta: dict[str, Any] = field(default_factory=dict)


def _to_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class AgmarknetClient:
    def __init__(
        self,
        api_key: str,
        resource_id: str = CURRENT_DAILY_PRICE_RESOURCE,
        *,
        page_size: int = 1000,
        sleep_between_pages: float = 0.5,
        timeout: float = 60.0,
        max_attempts: int = 6,
        retry_wait: wait_base | None = None,
        base_url: str = BASE_URL,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("api_key is required (set DATA_GOV_IN_API_KEY)")
        self.api_key = api_key
        self.resource_id = resource_id
        self.page_size = page_size
        self.sleep_between_pages = sleep_between_pages
        self.max_attempts = max_attempts
        self.retry_wait = retry_wait or wait_exponential(multiplier=2, min=2, max=60)
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            transport=transport,
            headers={"Accept": "application/json", "User-Agent": "mandi-pulse/0.1"},
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> AgmarknetClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ pages
    def fetch_page(
        self, offset: int, limit: int | None = None, filters: dict[str, str] | None = None
    ) -> dict[str, Any]:
        """Fetch one page, retrying transient failures."""
        caller = retry(
            reraise=True,
            stop=stop_after_attempt(self.max_attempts),
            wait=self.retry_wait,
            retry=retry_if_exception(_is_retryable),
            before_sleep=lambda rs: log.warning(
                "retrying page offset=%s after %s (attempt %s)",
                offset,
                type(rs.outcome.exception()).__name__ if rs.outcome else "?",
                rs.attempt_number,
            ),
        )(self._fetch_page_once)
        return caller(offset, limit or self.page_size, filters or {})

    def _fetch_page_once(self, offset: int, limit: int, filters: dict[str, str]) -> dict[str, Any]:
        params: dict[str, Any] = {
            "api-key": self.api_key,
            "format": "json",
            "offset": offset,
            "limit": limit,
        }
        for key, value in filters.items():
            params[f"filters[{key}]"] = value

        resp = self._client.get(f"/{self.resource_id}", params=params)
        if resp.status_code in RETRYABLE_STATUS:
            raise RetryableApiError(f"HTTP {resp.status_code} at offset={offset}")
        if resp.status_code >= 400:
            raise ApiError(f"HTTP {resp.status_code} at offset={offset}: {resp.text[:300]}")
        try:
            payload = resp.json()
        except ValueError as exc:
            # data.gov.in occasionally serves an HTML error page with status 200.
            raise RetryableApiError(f"non-JSON response at offset={offset}") from exc

        status = str(payload.get("status", "ok")).lower()
        if status not in {"ok", "success"}:
            raise ApiError(f"API status={status!r}: {payload.get('message')!r}")
        if not isinstance(payload.get("records", []), list):
            raise ApiError("API envelope has no 'records' list")
        return payload

    def iter_pages(self, filters: dict[str, str] | None = None) -> Iterator[dict[str, Any]]:
        offset = 0
        total: int | None = None
        while True:
            page = self.fetch_page(offset, filters=filters)
            records = page.get("records") or []
            if total is None:
                total = _to_int(page.get("total"))
            yield page
            if not records:
                break
            offset += len(records)
            if total is not None and offset >= total:
                break
            if len(records) < self.page_size and total is None:
                break
            time.sleep(self.sleep_between_pages)

    def fetch_all(self, filters: dict[str, str] | None = None) -> FetchResult:
        records: list[dict[str, Any]] = []
        pages = 0
        first: dict[str, Any] = {}
        for page in self.iter_pages(filters):
            if pages == 0:
                first = page
            pages += 1
            records.extend(page.get("records") or [])
        meta = {k: v for k, v in first.items() if k not in {"records", "field"}}
        return FetchResult(
            records=records,
            pages=pages,
            total_reported=_to_int(first.get("total")),
            fields=list(first.get("field") or []),
            envelope_meta=meta,
        )
