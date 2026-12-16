"""Tuya bulut OpenAPI istemcisi (async, aiohttp) - evim_klima icin.

Imza: HMAC-SHA256(client_id + access_token + t + stringToSign, secret), buyuk harf.
stringToSign = METHOD \n sha256(govde) \n \n yol?sirali_sorgu
Gizli deger hicbir yere yazdirilmaz.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time

import aiohttp

REGION_URL = {
    "eu": "https://openapi.tuyaeu.com",
    "eu-w": "https://openapi-weaz.tuyaeu.com",
    "us": "https://openapi.tuyaus.com",
    "us-e": "https://openapi-ueaz.tuyaus.com",
    "cn": "https://openapi.tuyacn.com",
    "in": "https://openapi.tuyain.com",
}

TOKEN_INVALID = {1010, 1011, 1012}


class TuyaCloudError(Exception):
    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


class TuyaCloud:
    def __init__(self, session: aiohttp.ClientSession, access_id: str, access_secret: str,
                 region: str = "eu", timeout: float = 15):
        self._s = session
        self._id = access_id
        self._secret = access_secret.encode()
        self._base = REGION_URL.get(region, REGION_URL["eu"])
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._token = None
        self._token_exp = 0.0
        self._lock = asyncio.Lock()

    def _sign(self, method, path, query, body, token):
        t = str(int(time.time() * 1000))
        url = path
        if query:
            url += "?" + "&".join(f"{k}={query[k]}" for k in sorted(query))
        sts = "\n".join([method, hashlib.sha256(body.encode()).hexdigest(), "", url])
        msg = (self._id + (token or "") + t + sts).encode()
        sign = hmac.new(self._secret, msg, hashlib.sha256).hexdigest().upper()
        h = {"client_id": self._id, "sign": sign, "t": t, "sign_method": "HMAC-SHA256"}
        if token:
            h["access_token"] = token
        if method != "GET":
            h["Content-Type"] = "application/json"
        return h

    async def _raw(self, method, path, query=None, body=None, token=None):
        b = "" if body is None else json.dumps(body, separators=(",", ":"))
        h = self._sign(method, path, query, b, token)
        try:
            async with self._s.request(method, self._base + path, params=query, data=b or None,
                                       headers=h, timeout=self._timeout) as r:
                data = await r.json(content_type=None)
        except (aiohttp.ClientError, ValueError) as e:   # ClientError'larin hepsi OSError degil
            raise TuyaCloudError(f"baglanti hatasi: {type(e).__name__}") from e
        if not isinstance(data, dict):
            raise TuyaCloudError("bos/gecersiz yanit")
        return data

    async def _get_token(self, force=False):
        async with self._lock:
            if not force and self._token and time.time() < self._token_exp - 60:
                return self._token
            r = await self._raw("GET", "/v1.0/token", {"grant_type": "1"})
            if not r.get("success"):
                raise TuyaCloudError(f"token alinamadi: {r.get('msg')}", r.get("code"))
            self._token = r["result"]["access_token"]
            self._token_exp = time.time() + int(r["result"].get("expire_time", 3600))
            return self._token

    async def request(self, method, path, query=None, body=None):
        for attempt in (0, 1):
            tok = await self._get_token(force=attempt == 1)
            r = await self._raw(method, path, query, body, tok)
            if r.get("success"):
                return r.get("result")
            if r.get("code") in TOKEN_INVALID and attempt == 0:
                continue
            raise TuyaCloudError(str(r.get("msg") or "bilinmeyen hata"), r.get("code"))
        raise TuyaCloudError("token yenilenemedi")
