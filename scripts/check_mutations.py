"""Read-only checkout diagnostic. No database, login, notifications or payment claims."""

import argparse
import asyncio
import logging
import re

from qris_gateway.config import Settings
from qris_gateway.feed import MutationFeed, SessionAlerts
from qris_gateway.shopee import ShopeeError, ShopeePartnerClient, TokenInvalid


class DiagnosticClient(ShopeePartnerClient):
    async def _post(self, path, body):
        response = await super()._post(path, body)
        data = response.get("data")
        if isinstance(data, dict):
            rows = data.get("list")
            shape = type(rows).__name__ if "list" in data else "absent"
            count = len(rows) if isinstance(rows, list) else "-"
            fields = sorted(k for k in data if re.fullmatch(r"[A-Za-z_]{1,32}", k))
            print("HAL", "code_zero", response.get("code") == 0,
                  "fields", fields[:16], "list", shape, "rows", count,
                  "next", bool(data.get("next_position")))
        else:
            print("HAL data", type(data).__name__)
        return response


async def check(start, amount):
    settings = Settings.load(env_file=None)
    if settings.mock_mode or not settings.shopee_token:
        print("ERROR periksa MOCK_MODE dan SHOPEE_TOKEN")
        return 1
    settings.telegram_bot_token = ""
    client = DiagnosticClient(settings)
    try:
        feed = MutationFeed(settings, SessionAlerts(settings), mock=client)
        rows = await feed.read(settings.shopee_token, start)
        matches = [row["time"] for row in rows if row["amount"] == amount]
        print("MUTASI sukses", len(rows), "nominal sama", len(matches), "WIB", matches[:5])
        return 0
    except TokenInvalid:
        print("ERROR sesi ditolak")
    except ShopeeError as exc:
        reasons = ("Format daftar mutasi", "Format posisi", "Riwayat mutasi", "Rentang invoice")
        print("ERROR", next((r for r in reasons if str(exc).startswith(r)), "upstream"))
    finally:
        await client.aclose()
    return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("start", type=int, help="Unix seconds at invoice creation")
    parser.add_argument("amount", type=int, help="Invoice total in rupiah")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    try:
        result = asyncio.run(check(args.start, args.amount))
    except Exception as exc:
        print("ERROR", type(exc).__name__)
        result = 1
    raise SystemExit(result)
