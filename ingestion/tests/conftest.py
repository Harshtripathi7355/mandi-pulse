from __future__ import annotations

from typing import Any

import pytest


def make_record(i: int, **overrides: Any) -> dict[str, Any]:
    rec = {
        "state": "Haryana",
        "district": "Sirsa",
        "market": f"Market {i}",
        "commodity": "Wheat",
        "variety": "Other",
        "grade": "FAQ",
        "arrival_date": "13/12/2026",
        "min_price": "2300",
        "max_price": "2500",
        "modal_price": "2425",
    }
    rec.update(overrides)
    return rec


def envelope(records: list[dict[str, Any]], total: int, offset: int) -> dict[str, Any]:
    return {
        "title": "Current Daily Price of Various Commodities from Various Markets (Mandi)",
        "status": "ok",
        "total": total,
        "count": len(records),
        "offset": str(offset),
        "limit": "3",
        "field": [{"id": "state", "name": "State", "type": "keyword"}],
        "records": records,
    }


@pytest.fixture
def paged_api():
    """Returns a respx side effect that serves ``n`` records in pages of ``limit``."""

    def factory(n: int):
        all_records = [make_record(i) for i in range(n)]

        def side_effect(request):
            import httpx

            offset = int(request.url.params["offset"])
            limit = int(request.url.params["limit"])
            page = all_records[offset : offset + limit]
            return httpx.Response(200, json=envelope(page, n, offset))

        return side_effect, all_records

    return factory
