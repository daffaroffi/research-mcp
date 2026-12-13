"""Lapisan HTTP bersama: client keep-alive per host, cache respons SQLite, retry/backoff.

Kenapa ada:
- Client baru tiap request = TLS handshake ulang (~1 s per call ke GARUDA).
- Tanpa cache, query yang sama diulang tetap bayar penuh.
- 429 dari OpenAlex/S2 harus dihormati (Retry-After), bukan diulang membabi buta.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

import httpx

from . import config as cfg

_CLIENTS: dict[str, httpx.AsyncClient] = {}
_CACHE: sqlite3.Connection | None = None
_LOCKS: dict[str, asyncio.Lock] = {}

DEFAULT_TTL = int(cfg.HTTP_CACHE_TTL)
TTL_BY_HOST = {
    "api.openalex.org": 24 * 3600,
    "garuda.kemdiktisaintek.go.id": 6 * 3600,
    "sinta.kemdiktisaintek.go.id": 12 * 3600,
    "api.crossref.org": 24 * 3600,
    "api.unpaywall.org": 24 * 3600,
    "api.semanticscholar.org": 12 * 3600,
}
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_RETRY_WAIT = float(cfg.MAX_RETRY_WAIT)


def _cache() -> sqlite3.Connection:
    global _CACHE
    if _CACHE is None:
        path = Path(cfg.HTTP_CACHE_PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        _CACHE = sqlite3.connect(str(path), check_same_thread=False)
        _CACHE.execute("PRAGMA journal_mode=WAL")
        _CACHE.execute(
            "CREATE TABLE IF NOT EXISTS http_cache("
            "k TEXT PRIMARY KEY, url TEXT, status INTEGER, headers TEXT, body BLOB, t REAL)"
        )
        _CACHE.commit()
    return _CACHE


CACHE_VERSION = "2"  # naikkan bila encoding/cara decode berubah agar entri lama tak terpakai


def _key(method: str, url: str, params: dict | None, data: Any) -> str:
    raw = json.dumps([CACHE_VERSION, method, url, sorted((params or {}).items()), data], default=str, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def cache_get(key: str, ttl: int) -> dict | None:
    if not cfg.HTTP_CACHE_ENABLED or ttl <= 0:
        return None
    row = _cache().execute("SELECT url, status, headers, body, t FROM http_cache WHERE k=?", (key,)).fetchone()
    if not row or time.time() - row[4] > ttl:
        return None
    return {"url": row[0], "status": row[1], "headers": json.loads(row[2]), "content": row[3], "cached": True}


def cache_put(key: str, url: str, status: int, headers: dict, body: bytes) -> None:
    if not cfg.HTTP_CACHE_ENABLED:
        return
    if len(body) > cfg.HTTP_CACHE_MAX_BODY:
        return
    db = _cache()
    db.execute("INSERT OR REPLACE INTO http_cache VALUES(?,?,?,?,?,?)",
               (key, url, status, json.dumps(headers), body, time.time()))
    db.commit()


def _ttl_for(url: str) -> int:
    for host, ttl in TTL_BY_HOST.items():
        if host in url:
            return ttl
    return DEFAULT_TTL


def _accept_encoding() -> str:
    """Hanya minta kompresi yang bisa didekode httpx (br/zstd butuh paket opsional)."""
    enc = ["gzip", "deflate"]
    try:
        import brotli  # noqa: F401
        enc.insert(0, "br")
    except ImportError:
        pass
    try:
        import zstandard  # noqa: F401
        enc.append("zstd")
    except ImportError:
        pass
    return ", ".join(enc)


def client(host_key: str, headers: dict[str, str] | None = None,
           timeout: float | None = None) -> httpx.AsyncClient:
    """Satu AsyncClient per host_key, dipakai ulang → keep-alive TLS.

    headers hanya dipakai saat client pertama kali dibuat untuk host_key itu.
    """
    c = _CLIENTS.get(host_key)
    if c is None or c.is_closed:
        h = {"Accept-Encoding": _accept_encoding(), **(headers or {})}
        c = httpx.AsyncClient(
            headers=h,
            timeout=httpx.Timeout(timeout or cfg.HTTP_TIMEOUT, connect=15.0),
            follow_redirects=True,
            limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
        )
        _CLIENTS[host_key] = c
    return c


async def request(method: str, url: str, *, params: dict | None = None,
                  headers: dict[str, str] | None = None, data: Any = None,
                  host_key: str | None = None, timeout: float | None = None,
                  cache_ttl: int | None = None, retries: int = 2,
                  use_cache: bool = True) -> dict[str, Any]:
    """GET/POST dengan cache, retry 429/5xx (hormati Retry-After), return dict.

    Hasil: {"url","status","headers","content"(bytes),"cached"(bool)}
    Raise httpx.HTTPError bila gagal setelah retry.
    """
    hk = host_key or url.split("/")[2]
    ttl = _ttl_for(url) if cache_ttl is None else cache_ttl
    key = _key(method, url, params, data)
    if use_cache:
        hit = cache_get(key, ttl)
        if hit:
            return hit
    lock = _LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        if use_cache:
            hit = cache_get(key, ttl)
            if hit:
                return hit
        last_exc: Exception | None = None
        for attempt in range(retries + 1):
            try:
                r = await client(hk, headers=headers, timeout=timeout).request(
                    method, url, params=params, headers=headers, data=data,
                )
            except httpx.HTTPError as e:
                last_exc = e
                await asyncio.sleep(min(2 ** attempt, 4))
                continue
            if r.status_code in RETRY_STATUS and attempt < retries:
                wait = parse_retry_after(r.headers.get("retry-after"), default=float(2 ** attempt))
                # Kuota habis (Retry-After besar) → jangan tidur 20 s, langsung kembalikan.
                if wait <= MAX_RETRY_WAIT:
                    await asyncio.sleep(wait)
                    continue
            out = {"url": str(r.url), "status": r.status_code,
                   "headers": dict(r.headers), "content": r.content, "cached": False}
            if r.status_code == 200 and method == "GET":
                cache_put(key, str(r.url), r.status_code, {"content-type": r.headers.get("content-type", "")}, r.content)
            return out
        if last_exc:
            raise last_exc
        raise httpx.HTTPError(f"gagal: {method} {url}")


async def get_json(url: str, params: dict | None = None, headers: dict | None = None,
                   host_key: str | None = None, cache_ttl: int | None = None,
                   retries: int = 2) -> Any:
    r = await request("GET", url, params=params, headers=headers, host_key=host_key,
                      cache_ttl=cache_ttl, retries=retries)
    if r["status"] == 404:
        return None
    if r["status"] >= 400:
        raise httpx.HTTPStatusError(
            f"HTTP {r['status']} for {url}",
            request=httpx.Request("GET", url),
            response=httpx.Response(r["status"]),
        )
    return json.loads(r["content"])


async def get_text(url: str, params: dict | None = None, headers: dict | None = None,
                   host_key: str | None = None, cache_ttl: int | None = None,
                   retries: int = 2, timeout: float | None = None,
                   use_cache: bool = True) -> dict[str, Any]:
    r = await request("GET", url, params=params, headers=headers, host_key=host_key,
                      cache_ttl=cache_ttl, retries=retries, timeout=timeout, use_cache=use_cache)
    return {**r, "text": r["content"].decode("utf-8", "replace")}


async def aclose_all() -> None:
    global _CACHE
    for c in list(_CLIENTS.values()):
        try:
            await c.aclose()
        except Exception:
            pass
    _CLIENTS.clear()
    if _CACHE is not None:
        try:
            _CACHE.close()
        except Exception:
            pass
        _CACHE = None


def cache_stats() -> dict[str, Any]:
    db = _cache()
    n, size = db.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(body)),0) FROM http_cache").fetchone()
    return {"entries": n, "bytes": size, "path": str(cfg.HTTP_CACHE_PATH),
            "enabled": cfg.HTTP_CACHE_ENABLED}


def cache_clear() -> int:
    """Delete every cached HTTP response; returns the number of rows removed."""
    db = _cache()
    cur = db.execute("DELETE FROM http_cache")
    db.commit()
    return cur.rowcount


def parse_retry_after(value: str | None, default: float = 2.0) -> float:
    """Parse a Retry-After header: seconds or an HTTP-date; else ``default``."""
    if not value:
        return default
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime

        when = parsedate_to_datetime(value)
        return max(0.0, when.timestamp() - time.time())
    except (TypeError, ValueError):
        return default


def cache_prune(max_entries: int) -> int:
    """Keep only the ``max_entries`` newest rows; returns rows removed."""
    if max_entries < 1:
        max_entries = 1
    db = _cache()
    cur = db.execute(
        "DELETE FROM http_cache WHERE k NOT IN ("
        "SELECT k FROM http_cache ORDER BY t DESC LIMIT ?)",
        (max_entries,),
    )
    db.commit()
    return cur.rowcount
