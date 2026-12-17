from __future__ import annotations

import base64
import json
import time
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from qris_gateway.api import _token_from_cookie, create_app
from qris_gateway.config import Settings


def _jwt(payload: dict[str, object]) -> str:
    def enc(value: dict[str, object]) -> str:
        raw = json.dumps(value, separators=(",", ":")).encode()
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    return f"{enc({'alg': 'none', 'typ': 'JWT'})}.{enc(payload)}.signature"


def test_token_from_direct_token() -> None:
    assert _token_from_cookie("B:token-uji") == "B:token-uji"


def test_token_from_shopee_cookie() -> None:
    token = "B:token-cookie-uji"
    cookie = (
        "foo=bar; __shopee_partner_website_x_token_live="
        + _jwt({"token": token, "exp": int(time.time()) + 3600})
        + "; theme=light"
    )
    assert _token_from_cookie(cookie) == token


def test_legacy_routes_are_compatible(monkeypatch, settings: Settings) -> None:
    settings.mock_mode = True
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: settings))
    headers = {"X-API-Key": settings.api_key}

    with TestClient(create_app()) as client:
        unauthorized = client.post(
            "/shopeepay-v2/api/qris/generate",
            json={"amount": 10_000, "static_qr": settings.qris_static},
        )
        assert unauthorized.status_code == 401

        qr = client.post(
            "/shopeepay-v2/api/qris/generate",
            json={"amount": 10_000, "static_qr": settings.qris_static},
            headers=headers,
        )
        assert qr.status_code == 200
        assert qr.json()["success"] is True
        assert qr.json()["amount"] == 10_000
        assert qr.json()["qr_url"].startswith("data:image/png;base64,")

        token = "B:token-login-uji"
        login = client.post(
            "/shopeepay-v2/api/auth/login",
            json={
                "cookie": "__shopee_partner_website_x_token_live="
                + _jwt({"token": token, "exp": int(time.time()) + 3600})
            },
            headers=headers,
        )
        assert login.status_code == 200
        assert login.json() == {
            "success": True,
            "token": token,
            "data": {"token": token},
        }

        paid_at = int(time.time())
        injected = client.post(
            "/mock/pay",
            json={"amount": 12_345, "issuer": "DANA"},
            headers=headers,
        )
        assert injected.status_code == 200

        mutations = client.post(
            "/shopeepay-v2/api/mutasi",
            json={"token": token},
            headers=headers,
        )
        assert mutations.status_code == 200
        body = mutations.json()
        assert body["success"] is True
        assert body["data"]["transactions"][0]["amount"] == 12_345
        assert body["data"]["transactions"][0]["status"] == "success"
        assert body["data"]["transactions"][0]["issuer"] == "ShopeePay/QRIS"
        parsed = datetime.strptime(
            body["data"]["transactions"][0]["time"], "%Y-%m-%d %H:%M:%S"
        ).replace(tzinfo=timezone(timedelta(hours=7)))
        assert abs(int(parsed.timestamp()) - paid_at) < 60

def test_merchant_qr_is_unchanged_and_opt_in(monkeypatch, settings):
    from qris_gateway.qris import describe
    from qris_gateway.service import render_qr_png

    settings.mock_mode = True
    monkeypatch.setattr(Settings, "load", classmethod(lambda cls: settings))
    with TestClient(create_app()) as client:
        def generate(**extra):
            return client.post("/shopeepay-v2/api/qris/generate",
                json={"amount": 12500, "static_qr": settings.qris_static, **extra},
                headers={"X-API-Key": settings.api_key}).json()

        original = generate()
        assert "static_qr_url" not in original
        qr = generate(include_static=True)
        assert qr["qr_url"] == original["qr_url"]
        assert describe(qr["qr_payload"])["amount"] == "12500"
        assert base64.b64decode(qr["static_qr_url"].split(",")[1]) == render_qr_png(settings.qris_static)
        assert base64.b64decode(qr["qr_url"].split(",")[1]) == render_qr_png(qr["qr_payload"])
        assert "static_qr_url" not in generate(static_qr=qr["qr_payload"], include_static=True)
