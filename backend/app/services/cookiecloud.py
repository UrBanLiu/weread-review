"""CookieCloud client: fetch & decrypt WeRead cookies automatically.

CookieCloud (https://github.com/easychen/CookieCloud) is a browser extension
that syncs cookies to a self-hosted or community server.

Current server protocol (used by all recent servers + the official plugin):

  GET  {cc_url}/get/{uuid}          -> {"encrypted": "<base64>", "crypto_type": "legacy"|"aes-128-cbc-fixed"}
  POST {cc_url}/get/{uuid} + {password} -> server decrypts and returns plaintext JSON

We deliberately use the **GET + client-side decrypt** flow (not POST-with-password)
so that the password and plaintext cookies never leave our machine. This keeps the
security model intact even when talking to a third-party server: the server only
ever stores and returns ciphertext.

Two encryption schemes exist (selected by `crypto_type`):
  * "legacy"           : key = MD5(uuid+'-'+password)[0:16] used as a CryptoJS
                         passphrase (OpenSSL EVP_BytesToKey, MD5, Salted__ wrapper).
  * "aes-128-cbc-fixed": key = MD5(uuid+'-'+password)[0:16] (16-byte UTF-8),
                         fixed zero IV, raw base64 ciphertext (no Salted__ wrapper).
Both are AES-128-CBC with PKCS7 padding.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Optional

import httpx
from Crypto.Cipher import AES
from Crypto.Util.Padding import unpad

from app.config import settings

logger = logging.getLogger(__name__)

WEREAD_DOMAIN = "weread.qq.com"


@dataclass
class CookieResult:
    cookie_header: str
    cookies: dict[str, str]
    source: str  # "cookiecloud" or "env"


# --------------------------------------------------------------------------
# crypto helpers (client-side decryption, mirrors the CookieCloud server)
# --------------------------------------------------------------------------

def _md5_hex(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def _evp_bytes_to_key(password: bytes, salt: bytes, key_len: int = 16, iv_len: int = 16):
    """OpenSSL-compatible EVP_BytesToKey (MD5, 1 iteration)."""
    d = b""
    prev = b""
    needed = key_len + iv_len
    while len(d) < needed:
        prev = hashlib.md5(prev + password + salt).digest()
        d += prev
    return d[:key_len], d[key_len : key_len + iv_len]


def _legacy_decrypt(encrypted_b64: str, uuid: str, password: str) -> dict:
    """Decrypt a 'legacy' CookieCloud blob (CryptoJS OpenSSL string-key format).

    Important: CryptoJS treats the 16-char hex string as a *passphrase* and runs
    OpenSSL EVP_BytesToKey. Its AES default is 256-bit, so it derives a 32-byte
    key (+16-byte IV). Some senders (older plugin builds) instead derive a 16-byte
    key (AES-128). We try AES-256 first, then fall back to AES-128.
    """
    the_key = _md5_hex(f"{uuid}-{password}")[:16]  # 16-char hex string = CryptoJS passphrase
    raw = base64.b64decode(encrypted_b64)
    if raw[:8] != b"Salted__":
        raise ValueError("legacy encrypted data missing 'Salted__' header")
    salt = raw[8:16]
    ciphertext = raw[16:]
    last_err: Exception | None = None
    for key_len in (32, 16):  # AES-256 first, then AES-128
        key, iv = _evp_bytes_to_key(the_key.encode("utf-8"), salt, key_len=key_len, iv_len=16)
        try:
            plain = unpad(AES.new(key, AES.MODE_CBC, iv).decrypt(ciphertext), AES.block_size)
            return json.loads(plain.decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            last_err = exc
    raise last_err  # type: ignore[misc]


def _aes128_fixed_decrypt(encrypted_b64: str, uuid: str, password: str) -> dict:
    """Decrypt an 'aes-128-cbc-fixed' CookieCloud blob (raw ciphertext, zero IV)."""
    the_key = _md5_hex(f"{uuid}-{password}")[:16]  # 16 ASCII hex chars = key
    iv = b"\x00" * 16
    ciphertext = base64.b64decode(encrypted_b64)
    plain = unpad(AES.new(the_key.encode("utf-8"), AES.MODE_CBC, iv).decrypt(ciphertext), AES.block_size)
    return json.loads(plain.decode("utf-8"))


def _decrypt_payload(payload: dict, uuid: str, password: str) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("payload is not a dict")
    # Already-decrypted payload (some deployments / POST flow)
    if "cookie_data" in payload and "encrypted" not in payload:
        return payload
    encrypted = payload.get("encrypted")
    if not encrypted:
        raise ValueError("payload missing 'encrypted'")
    crypto_type = payload.get("crypto_type", "legacy")
    if crypto_type == "aes-128-cbc-fixed":
        return _aes128_fixed_decrypt(encrypted, uuid, password)
    return _legacy_decrypt(encrypted, uuid, password)


# --------------------------------------------------------------------------
# cookie extraction
# --------------------------------------------------------------------------

def _extract_weread_cookies(decrypted: dict) -> dict[str, str]:
    """Walk the decrypted CookieCloud payload and collect weread cookies."""
    result: dict[str, str] = {}
    cookie_data = decrypted.get("cookie_data", decrypted)
    if not isinstance(cookie_data, dict):
        return result
    for domain, entries in cookie_data.items():
        if not isinstance(entries, list):
            entries = [entries]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            value = entry.get("value")
            if not name or value is None:
                continue
            if WEREAD_DOMAIN in str(entry.get("domain", domain)) or WEREAD_DOMAIN in str(domain):
                result[name] = value
    return result


def _parse_cookie_header(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in raw.split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def _cookies_to_header(cookies: dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in cookies.items())


# --------------------------------------------------------------------------
# network fetch
# --------------------------------------------------------------------------

async def fetch_from_cookiecloud() -> Optional[CookieResult]:
    """Fetch the encrypted cookie blob from a configured CookieCloud server and
    decrypt it locally (password never leaves this machine)."""
    if not (settings.cc_id and settings.cc_password):
        return None
    base = settings.cc_url.rstrip("/")
    url = f"{base}/get/{settings.cc_id}"
    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.warning("CookieCloud fetch failed: %s", exc)
        return None

    if not isinstance(payload, dict) or "encrypted" not in payload and "cookie_data" not in payload:
        logger.warning("CookieCloud response missing 'encrypted'/'cookie_data' (uuid not found?)")
        return None

    try:
        decrypted = _decrypt_payload(payload, settings.cc_id, settings.cc_password)
    except Exception as exc:  # noqa: BLE001
        logger.warning("CookieCloud decrypt failed (wrong password?): %s", exc)
        return None

    cookies = _extract_weread_cookies(decrypted)
    if not cookies:
        logger.warning("No weread cookies found in CookieCloud payload")
        return None
    return CookieResult(cookie_header=_cookies_to_header(cookies), cookies=cookies, source="cookiecloud")


async def peek_wr_skey() -> Optional[str]:
    """Return only the current ``wr_skey`` value from CookieCloud.

    Used by the cookie watcher: a re-login on weread.qq.com issues a brand-new
    wr_skey, so watching this single value lets us detect a fresh login and fire
    an immediate sync. Cheaper and far less noisy than watching the whole
    payload's ``update_time`` (the browser extension re-uploads every few
    minutes even when the cookie content is unchanged).
    """
    if not (settings.cc_id and settings.cc_password):
        return None
    base = settings.cc_url.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            resp = await client.get(f"{base}/get/{settings.cc_id}")
            resp.raise_for_status()
            payload = resp.json()
    except Exception as exc:  # noqa: BLE001
        logger.debug("peek_wr_skey: fetch failed: %s", exc)
        return None
    try:
        decrypted = _decrypt_payload(payload, settings.cc_id, settings.cc_password)
    except Exception as exc:  # noqa: BLE001
        logger.debug("peek_wr_skey: decrypt failed: %s", exc)
        return None
    value = _extract_weread_cookies(decrypted).get("wr_skey")
    return value or None


async def resolve_cookies() -> CookieResult:
    """Resolve WeRead cookies: prefer CookieCloud, fall back to env WEREAD_COOKIE."""
    cc = await fetch_from_cookiecloud()
    if cc and cc.cookies:
        return cc
    if settings.weread_cookie:
        cookies = _parse_cookie_header(settings.weread_cookie)
        return CookieResult(
            cookie_header=settings.weread_cookie,
            cookies=cookies,
            source="env",
        )
    return CookieResult(cookie_header="", cookies={}, source="none")


def is_valid_weread_cookie(cookies: dict[str, str]) -> bool:
    """A usable WeRead cookie must at least contain wr_vid and wr_skey."""
    return bool(cookies.get("wr_vid") and cookies.get("wr_skey"))
