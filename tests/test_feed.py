import asyncio
import time
from unittest.mock import AsyncMock, Mock

import pytest

from qris_gateway import feed
from qris_gateway.feed import MutationFeed, SessionAlerts
from qris_gateway.shopee import ShopeeError, TokenInvalid


async def test_scoped_pages_and_cache_are_per_session(settings, monkeypatch):
    settings.legacy_mutation_max_pages = 5
    client = AsyncMock()
    now = int(time.time())
    calls = []

    async def page(start, end, size, cursor):
        calls.append(cursor)
        await asyncio.sleep(0)
        index = int(cursor or 0)
        row = {"transactionId": str(index), "amount": 12500, "status": 3, "createTime": now}
        return [row], str(index + 1) if index < 6 else ""

    client.list_transactions.side_effect = page
    monkeypatch.setattr(feed, "ShopeePartnerClient", lambda _: client)
    reader = MutationFeed(settings, SessionAlerts(settings))
    results = await asyncio.gather(*(reader.read("session-A", now - 30) for _ in range(5)))
    assert all(len(rows) == 7 for rows in results)
    assert len(calls) == 7
    await reader.read("session-B", now - 30)
    assert len(calls) == 14
    with pytest.raises(ShopeeError, match="belum lengkap"):
        await reader.read("session-A", None)
    assert len(calls) == 19


async def test_failure_and_repeated_cursor_never_cache_partial_results(settings, monkeypatch):
    client = AsyncMock()
    client.list_transactions.side_effect = [
        ([], "same"), ([], "same"), TokenInvalid("rejected"), ([], ""),
    ]
    monkeypatch.setattr(feed, "ShopeePartnerClient", lambda _: client)
    alerts = Mock()
    reader = MutationFeed(settings, alerts)
    with pytest.raises(ShopeeError, match="belum lengkap"):
        await reader.read("session-A", None)
    with pytest.raises(TokenInvalid):
        await reader.read("session-A", None)
    alerts.rejected.assert_called_once_with()
    assert await reader.read("session-A", None) == []
    assert client.aclose.await_count == 3


async def test_alerts_opt_in_and_rate_limited(settings, monkeypatch):
    alerts = SessionAlerts(settings)
    send = Mock()
    monkeypatch.setattr(alerts, "_send", send)
    alerts.rejected()
    assert not alerts.tasks
    settings.telegram_chat_id = settings.telegram_bot_token = "test"
    alerts.rejected()
    alerts.rejected()
    await asyncio.gather(*alerts.tasks)
    send.assert_called_once_with()
