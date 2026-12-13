from __future__ import annotations

import httpx
import pytest
import respx
from tenacity import wait_none

from ingestion.agmarknet_client import (
    BASE_URL,
    CURRENT_DAILY_PRICE_RESOURCE,
    AgmarknetClient,
    ApiError,
)
from ingestion.tests.conftest import envelope, make_record

URL = f"{BASE_URL}/{CURRENT_DAILY_PRICE_RESOURCE}"


def client(**kw) -> AgmarknetClient:
    kw.setdefault("page_size", 3)
    kw.setdefault("sleep_between_pages", 0)
    kw.setdefault("retry_wait", wait_none())
    return AgmarknetClient("test-key", **kw)


@respx.mock
def test_paginates_until_total(paged_api):
    side_effect, expected = paged_api(8)
    route = respx.get(URL).mock(side_effect=side_effect)
    result = client().fetch_all()
    assert result.records == expected
    assert result.pages == 3  # 3 + 3 + 2
    assert result.total_reported == 8
    assert [int(c.request.url.params["offset"]) for c in route.calls] == [0, 3, 6]


@respx.mock
def test_exact_multiple_of_page_size_stops(paged_api):
    side_effect, expected = paged_api(6)
    route = respx.get(URL).mock(side_effect=side_effect)
    result = client().fetch_all()
    assert len(result.records) == 6
    assert route.call_count == 2


@respx.mock
def test_empty_response():
    respx.get(URL).mock(return_value=httpx.Response(200, json=envelope([], 0, 0)))
    result = client().fetch_all()
    assert result.records == []
    assert result.pages == 1


@respx.mock
def test_sends_key_format_and_filters():
    route = respx.get(URL).mock(return_value=httpx.Response(200, json=envelope([], 0, 0)))
    client().fetch_all(filters={"state": "Punjab"})
    params = route.calls[0].request.url.params
    assert params["api-key"] == "test-key"
    assert params["format"] == "json"
    assert params["filters[state]"] == "Punjab"


@respx.mock
def test_retries_5xx_and_429_then_succeeds():
    ok = httpx.Response(200, json=envelope([make_record(1)], 1, 0))
    route = respx.get(URL).mock(side_effect=[httpx.Response(503), httpx.Response(429), ok])
    result = client().fetch_all()
    assert len(result.records) == 1
    assert route.call_count == 3


@respx.mock
def test_retries_transport_error():
    ok = httpx.Response(200, json=envelope([make_record(1)], 1, 0))
    route = respx.get(URL).mock(side_effect=[httpx.ConnectTimeout("boom"), ok])
    result = client().fetch_all()
    assert len(result.records) == 1
    assert route.call_count == 2


@respx.mock
def test_gives_up_after_max_attempts():
    respx.get(URL).mock(return_value=httpx.Response(502))
    with pytest.raises(Exception, match="502"):
        client(max_attempts=3).fetch_all()


@respx.mock
def test_403_is_not_retried():
    route = respx.get(URL).mock(return_value=httpx.Response(403, text="invalid key"))
    with pytest.raises(ApiError, match="403"):
        client().fetch_all()
    assert route.call_count == 1


@respx.mock
def test_error_envelope_raises():
    respx.get(URL).mock(
        return_value=httpx.Response(200, json={"status": "error", "message": "Invalid API key"})
    )
    with pytest.raises(ApiError, match="Invalid API key"):
        client().fetch_all()


@respx.mock
def test_html_200_is_retried():
    ok = httpx.Response(200, json=envelope([make_record(1)], 1, 0))
    route = respx.get(URL).mock(side_effect=[httpx.Response(200, text="<html>oops</html>"), ok])
    assert len(client().fetch_all().records) == 1
    assert route.call_count == 2


def test_requires_key():
    with pytest.raises(ValueError):
        AgmarknetClient("")
