"""Short-lived ShopeePay snapshots for overlapping invoice checks."""

import asyncio
import hashlib
import http.client
import json
import logging
import time
from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from .config import Settings
from .db import TX_SUCCESS, to_transactions
from .shopee import ShopeeError, ShopeePartnerClient, TokenInvalid

JAKARTA = timezone(timedelta(hours=7))
log = logging.getLogger(__name__)


class SessionAlerts:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.next_alert = 0.0
        self.tasks = set()

    def rejected(self):
        s = self.settings
        if s.mock_mode or not s.telegram_bot_token or not s.telegram_chat_id:
            return
        if time.monotonic() < self.next_alert:
            return
        self.next_alert = time.monotonic() + 900
        task = asyncio.create_task(asyncio.to_thread(self._send))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def _send(self):
        # Keep bot credentials out of HTTP request logs. Never forward upstream errors.
        s = self.settings
        conn = http.client.HTTPSConnection("api.telegram.org", timeout=5)
        try:
            body = json.dumps({
                "chat_id": s.telegram_chat_id,
                "text": "Sesi ShopeePay ditolak. Periksa cookie dan token merchant. "
                        "Verifikasi pembayaran mungkin tertunda.",
            })
            conn.request("POST", f"/bot{s.telegram_bot_token}/sendMessage", body,
                         {"Content-Type": "application/json"})
            if conn.getresponse().status != 200:
                log.warning("Telegram menolak notifikasi sesi")
        except Exception:
            log.warning("Notifikasi sesi tidak terkirim")
        finally:
            conn.close()


class MutationFeed:
    def __init__(self, settings: Settings, alerts: SessionAlerts, mock=None):
        self.settings = settings
        self.alerts = alerts
        self.mock = mock
        self.cache = OrderedDict()
        self.locks = [asyncio.Lock() for _ in range(32)]

    async def read(self, token: str, start_time: int | None):
        now = int(time.time())
        s = self.settings
        earliest = now - s.legacy_mutation_lookback
        if start_time is not None and start_time < earliest:
            raise ShopeeError("Rentang invoice di luar riwayat mutasi")
        # Round down only. Invoices within the same hour can share one fetch.
        start = earliest if start_time is None else max(earliest, min(now, start_time) // 3600 * 3600)
        digest = hashlib.sha256(token.encode()).digest()
        key = (digest, start if start_time is not None else None)
        async with self.locks[digest[0] % len(self.locks)]:
            cached = self.cache.get(key)
            if cached and cached[0] > time.monotonic():
                return cached[1]
            self.cache.pop(key, None)
            client = self.mock or ShopeePartnerClient(replace(s, shopee_token=token))
            try:
                rows = await self._pages(client, start, now, start_time is not None)
            except TokenInvalid:
                self.alerts.rejected()
                raise
            finally:
                if not self.mock:
                    await client.aclose()
            if not self.mock and s.mutation_cache_seconds > 0:
                self.cache[key] = (time.monotonic() + s.mutation_cache_seconds, rows)
                if len(self.cache) > 32:
                    self.cache.popitem(last=False)
            return rows

    async def _pages(self, client, start, end, scoped):
        s = self.settings
        cursor = ""
        seen = set()
        result = {}
        # Older installations often set the legacy limit to five pages.
        limit = s.invoice_max_pages if scoped else s.legacy_mutation_max_pages
        for _ in range(limit):
            page, cursor = await client.list_transactions(start, end, s.poll_page_size, cursor)
            for txn in to_transactions(page):
                if txn.status != TX_SUCCESS or txn.amount <= 0 or not start <= txn.create_time <= end:
                    continue
                result[txn.txn_id] = {
                    "id": txn.txn_id, "transactionId": txn.txn_id,
                    "time": datetime.fromtimestamp(txn.create_time, JAKARTA).strftime("%Y-%m-%d %H:%M:%S"),
                    "issuer": "ShopeePay/QRIS", "amount": txn.amount, "status": "success",
                }
            if not cursor:
                return list(result.values())
            if cursor in seen:
                break
            seen.add(cursor)
        raise ShopeeError("Riwayat mutasi belum lengkap, ulangi verifikasi")
