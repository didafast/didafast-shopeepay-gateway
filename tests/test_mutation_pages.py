"""Exercise the real partner response parser through the checkout endpoint."""

import time
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from qris_gateway.api import create_app
from qris_gateway.config import Settings
from qris_gateway.shopee import ShopeePartnerClient


@pytest.fixture
def checkout(settings, monkeypatch):
    # Disable only the background poller. Checkout still uses the real client
    # with its upstream HTTP calls replaced by deterministic page responses.
    settings.unset = ("SHOPEE_TOKEN",)
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: settings))
    post = AsyncMock()
    monkeypatch.setattr(ShopeePartnerClient, "_post", post)
    with TestClient(create_app()) as client:
        def read(*pages):
            post.side_effect = [{"code": 0, "data": page} for page in pages]
            return client.post(
                "/shopeepay-v2/api/mutasi",
                headers={"X-API-Key": settings.api_key},
                json={"token": "test-session", "start_time": int(time.time()) - 120},
            )

        yield read, post


def first_page():
    return {
        "list": [
            {"transactionId": "test-paid", "amount": 12345,
             "status": 3, "createTime": int(time.time()) - 30},
        ],
        "next_position": "last",
    }


@pytest.mark.parametrize("last", [
    {"list": []}, {"list": None}, {}, {"next_position": "", "has_more": False},
])
def test_terminal_page_preserves_preceding_payment(checkout, last):
    read, post = checkout
    response = read(first_page(), last)
    assert response.status_code == 200
    rows = response.json()["data"]["transactions"]
    assert [(row["transactionId"], row["amount"]) for row in rows] == [("test-paid", 12345)]
    assert [call.args[1]["data"]["next_position"] for call in post.await_args_list] == ["", "last"]


def test_empty_first_page_never_creates_a_payment(checkout):
    read, _ = checkout
    assert read({}).status_code == 502
    assert read({"list": None}).json()["data"]["transactions"] == []


def test_two_distinct_payments_remain_distinct_across_pages(checkout):
    read, _ = checkout
    first = first_page()
    row = first["list"][0]
    response = read(first, {"list": [row, dict(row, transactionId="other")]})
    rows = response.json()["data"]["transactions"]
    assert [item["transactionId"] for item in rows] == ["test-paid", "other"]


@pytest.mark.parametrize("bad", [
    None, "invalid", {"list": "invalid"}, {"list": [None]}, {"error": "unavailable"},
    {"list": None, "next_position": "more"}, {"list": None, "has_more": True},
    {"list": None, "total": 3}, {"list": [], "hasMore": True}, {"next_position": {}},
])
def test_invalid_page_does_not_expose_or_cache_partial_result(checkout, bad):
    read, post = checkout
    failed = read(first_page(), bad)
    assert failed.status_code == 502
    assert "test-paid" not in failed.text
    retry = read({"list": []})
    assert retry.json()["data"]["transactions"] == []
    assert post.await_count == 3
