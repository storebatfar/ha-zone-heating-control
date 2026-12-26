"""Minimal Shelly Gen2+ RPC client over HTTP."""

from __future__ import annotations

import asyncio
import re
import secrets
from hashlib import sha256
from typing import Any, Protocol

import aiohttp

TIMEOUT_SECONDS = 10
_CHALLENGE_PARAM = re.compile(r'(\w+)=(?:"([^"]*)"|([^\s,]+))')


class ShellyRpcError(Exception):
    """A failed Shelly RPC call. `code` is None for transport and auth failures."""

    def __init__(self, code: int | None, message: str) -> None:
        super().__init__(f"{code}: {message}" if code is not None else message)
        self.code = code
        self.message = message


class RpcCaller(Protocol):
    async def call(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Run one RPC method on the device."""


def _sha256(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def _parse_challenge(header: str) -> dict[str, str]:
    return {
        key: quoted or bare for key, quoted, bare in _CHALLENGE_PARAM.findall(header)
    }


class ShellyRpc:
    """Talks to one Shelly device through its /rpc endpoint."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int = 80,
        password: str | None = None,
    ) -> None:
        self._session = session
        self._url = f"http://{host}:{port}/rpc"
        self._password = password
        self._next_id = 0

    async def call(
        self, method: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self._next_id += 1
        body: dict[str, Any] = {
            "id": self._next_id,
            "method": method,
            "params": params or {},
        }
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                status, headers, payload = await self._post(body)
                if status == 401:
                    if not self._password:
                        raise ShellyRpcError(None, "Authentication required")
                    auth = self._digest_auth(headers.get("WWW-Authenticate"))
                    status, headers, payload = await self._post({**body, "auth": auth})
                    if status == 401:
                        raise ShellyRpcError(None, "Authentication failed")
        except TimeoutError as err:
            raise ShellyRpcError(None, "Request timed out") from err
        except aiohttp.ClientError as err:
            raise ShellyRpcError(None, str(err) or type(err).__name__) from err
        except ValueError as err:
            raise ShellyRpcError(None, "Invalid JSON in response") from err

        if status != 200 and "error" not in payload:
            raise ShellyRpcError(None, f"HTTP {status}")
        if "error" in payload:
            error = payload["error"]
            raise ShellyRpcError(error.get("code"), str(error.get("message", "")))
        return payload.get("result", {})

    async def _post(self, body: dict[str, Any]) -> tuple[int, Any, dict[str, Any]]:
        async with self._session.post(self._url, json=body) as response:
            if response.status == 401:
                return 401, response.headers, {}
            return response.status, response.headers, await response.json()

    def _digest_auth(self, header: str | None) -> dict[str, Any]:
        challenge = _parse_challenge(header or "")
        realm = challenge.get("realm")
        nonce = challenge.get("nonce")
        if not realm or not nonce:
            raise ShellyRpcError(None, "Malformed authentication challenge")
        cnonce = secrets.randbelow(2**32)
        ha1 = _sha256(f"admin:{realm}:{self._password}")
        ha2 = _sha256("dummy_method:dummy_uri")
        response = _sha256(f"{ha1}:{nonce}:1:{cnonce}:auth:{ha2}")
        return {
            "realm": realm,
            "username": "admin",
            "nonce": int(nonce) if nonce.isdigit() else nonce,
            "cnonce": cnonce,
            "nc": 1,
            "response": response,
            "algorithm": "SHA-256",
        }
