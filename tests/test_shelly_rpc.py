"""Tests for the minimal Shelly Gen2 RPC client."""

from __future__ import annotations

import asyncio
from hashlib import sha256

import aiohttp
import pytest
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMockResponse,
)

from custom_components.zone_heating_control.shelly_rpc import (
    ShellyRpc,
    ShellyRpcError,
)

URL = "http://10.0.0.5:80/rpc"
REALM = "shellypro4pm-a1b2c3d4e5f6"
CHALLENGE = f'Digest qop="auth", realm="{REALM}", nonce="1700000000", algorithm=SHA-256'


def _sha256(value: str) -> str:
    return sha256(value.encode()).hexdigest()


async def test_call_returns_result(hass, aioclient_mock):
    aioclient_mock.post(URL, json={"id": 1, "result": {"was_on": False}})
    rpc = ShellyRpc(async_get_clientsession(hass), "10.0.0.5")
    assert await rpc.call("Switch.Set", {"id": 0, "on": True}) == {"was_on": False}
    assert aioclient_mock.mock_calls[0][2] == {
        "id": 1,
        "method": "Switch.Set",
        "params": {"id": 0, "on": True},
    }


async def test_id_increments_per_call(hass, aioclient_mock):
    aioclient_mock.post(URL, json={"result": {}})
    rpc = ShellyRpc(async_get_clientsession(hass), "10.0.0.5")
    await rpc.call("Shelly.GetStatus")
    await rpc.call("Shelly.GetStatus")
    assert [call[2]["id"] for call in aioclient_mock.mock_calls] == [1, 2]
    assert aioclient_mock.mock_calls[0][2]["params"] == {}


async def test_device_error_raises_with_code(hass, aioclient_mock):
    aioclient_mock.post(
        URL,
        json={"id": 1, "error": {"code": -105, "message": "Argument 'id' not found"}},
    )
    with pytest.raises(ShellyRpcError) as err:
        await ShellyRpc(async_get_clientsession(hass), "10.0.0.5").call(
            "Switch.Set", {"id": 9}
        )
    assert err.value.code == -105
    assert err.value.message == "Argument 'id' not found"


async def test_digest_retry_sends_auth(hass, aioclient_mock):
    async def respond(method, url, data):
        if "auth" not in data:
            return AiohttpClientMockResponse(
                method,
                url,
                status=401,
                headers={"WWW-Authenticate": CHALLENGE},
            )
        return AiohttpClientMockResponse(
            method, url, json={"id": data["id"], "result": {"ok": True}}
        )

    aioclient_mock.post(URL, side_effect=respond)
    rpc = ShellyRpc(async_get_clientsession(hass), "10.0.0.5", password="pw")

    assert await rpc.call("Switch.GetConfig", {"id": 0}) == {"ok": True}

    assert len(aioclient_mock.mock_calls) == 2
    first, second = aioclient_mock.mock_calls[0][2], aioclient_mock.mock_calls[1][2]
    assert "auth" not in first
    assert second["id"] == first["id"]
    assert second["method"] == "Switch.GetConfig"
    assert second["params"] == {"id": 0}

    auth = second["auth"]
    assert auth["username"] == "admin"
    assert auth["algorithm"] == "SHA-256"
    assert auth["realm"] == REALM
    assert auth["nonce"] == 1700000000
    assert isinstance(auth["cnonce"], int)
    assert auth["nc"] == 1

    ha1 = _sha256(f"admin:{REALM}:pw")
    ha2 = _sha256("dummy_method:dummy_uri")
    expected = _sha256(f"{ha1}:1700000000:1:{auth['cnonce']}:auth:{ha2}")
    assert auth["response"] == expected


async def test_digest_cnonce_is_random_per_request(hass, aioclient_mock):
    async def respond(method, url, data):
        if "auth" not in data:
            return AiohttpClientMockResponse(
                method, url, status=401, headers={"WWW-Authenticate": CHALLENGE}
            )
        return AiohttpClientMockResponse(method, url, json={"result": {}})

    aioclient_mock.post(URL, side_effect=respond)
    rpc = ShellyRpc(async_get_clientsession(hass), "10.0.0.5", password="pw")
    await rpc.call("Shelly.GetStatus")
    await rpc.call("Shelly.GetStatus")
    cnonces = {
        call[2]["auth"]["cnonce"]
        for call in aioclient_mock.mock_calls
        if "auth" in call[2]
    }
    assert len(cnonces) == 2


async def test_401_without_password_raises(hass, aioclient_mock):
    aioclient_mock.post(
        URL, status=401, headers={"WWW-Authenticate": CHALLENGE}, text=""
    )
    with pytest.raises(ShellyRpcError) as err:
        await ShellyRpc(async_get_clientsession(hass), "10.0.0.5").call(
            "Shelly.GetStatus"
        )
    assert err.value.code is None
    assert len(aioclient_mock.mock_calls) == 1


async def test_401_after_retry_raises_without_looping(hass, aioclient_mock):
    aioclient_mock.post(
        URL, status=401, headers={"WWW-Authenticate": CHALLENGE}, text=""
    )
    rpc = ShellyRpc(async_get_clientsession(hass), "10.0.0.5", password="wrong")
    with pytest.raises(ShellyRpcError) as err:
        await rpc.call("Shelly.GetStatus")
    assert err.value.code is None
    assert len(aioclient_mock.mock_calls) == 2


async def test_timeout_raises_rpc_error(hass, aioclient_mock):
    aioclient_mock.post(URL, exc=asyncio.TimeoutError())
    with pytest.raises(ShellyRpcError) as err:
        await ShellyRpc(async_get_clientsession(hass), "10.0.0.5").call(
            "Shelly.GetStatus"
        )
    assert err.value.code is None


async def test_client_error_raises_rpc_error(hass, aioclient_mock):
    aioclient_mock.post(URL, exc=aiohttp.ClientConnectionError("boom"))
    with pytest.raises(ShellyRpcError) as err:
        await ShellyRpc(async_get_clientsession(hass), "10.0.0.5").call(
            "Shelly.GetStatus"
        )
    assert err.value.code is None
