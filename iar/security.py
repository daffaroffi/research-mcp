"""Guard keamanan: SSRF, nama file aman, validasi PDF."""
from __future__ import annotations

import ipaddress
import re
import socket
from pathlib import Path
from urllib.parse import urlparse

import httpx

ALLOWED_SCHEMES = {"http", "https"}
PRIVATE_NETS = [
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8",
              "169.254.0.0/16", "::1/128", "fc00::/7", "fe80::/10", "0.0.0.0/8")
]
BLOCKED_HOSTNAMES = {"localhost", "metadata.google.internal", "metadata.azure.com"}


class UnsafeURLError(ValueError):
    pass


def _is_private_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    return any(addr in net for net in PRIVATE_NETS)


def validate_url(url: str, allow_any_host: bool = False) -> str:
    p = urlparse(url)
    if p.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeURLError(f"skema tidak diizinkan: {p.scheme!r} (hanya http/https)")
    host = (p.hostname or "").lower()
    if not host:
        raise UnsafeURLError("URL tanpa host")
    if host in BLOCKED_HOSTNAMES:
        raise UnsafeURLError(f"host diblokir: {host}")
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            ip = info[4][0]
            if _is_private_ip(ip):
                raise UnsafeURLError(f"host {host} resolve ke IP privat/loopback ({ip})")
    except socket.gaierror as e:
        raise UnsafeURLError(f"DNS gagal untuk {host}: {e}") from e
    return url


def safe_filename(name: str, default: str = "paper") -> str:
    s = re.sub(r"[^\w\-. ]+", "_", name or "").strip().strip(".")
    s = re.sub(r"\s+", "_", s)[:120]
    if not s or s in (".", ".."):
        return default
    return s


def resolve_under(base: Path, candidate: str) -> Path:
    base = base.resolve()
    target = (base / safe_filename(candidate)).resolve()
    if base != target.parent and base not in target.parents:
        raise UnsafeURLError("path traversal terdeteksi")
    return target


def is_pdf_bytes(head: bytes) -> bool:
    return head[:5].startswith(b"%PDF-")


async def stream_download(url: str, dest: Path, max_bytes: int, client: httpx.AsyncClient) -> dict:
    """Unduh aman: validasi URL, ikuti redirect manual, batasi ukuran, cek signature."""
    validate_url(url)
    total = 0
    tmp = dest.with_suffix(dest.suffix + ".part")
    async with client.stream("GET", url, follow_redirects=False) as r:
        redirects = 0
        while r.is_redirect and redirects < 5:
            nxt = str(r.next_request.url) if r.next_request else r.headers.get("location", "")
            if not nxt:
                break
            validate_url(nxt)
            redirects += 1
            r = await client.send(client.build_request("GET", nxt), stream=True)
        ctype = r.headers.get("content-type", "")
        if r.status_code != 200:
            return {"status": "gagal", "reason": f"HTTP {r.status_code}", "url": str(r.url)}
        if "html" in ctype.lower():
            return {"status": "gagal", "reason": f"konten HTML (login/landing): {ctype}", "url": str(r.url)}
        with open(tmp, "wb") as f:
            async for chunk in r.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    f.close()
                    tmp.unlink(missing_ok=True)
                    return {"status": "gagal", "reason": f"melebihi batas {max_bytes} byte", "url": str(r.url)}
                f.write(chunk)
    with open(tmp, "rb") as f:
        head = f.read(8)
    if not is_pdf_bytes(head):
        tmp.unlink(missing_ok=True)
        return {"status": "gagal", "reason": "signature PDF tidak valid", "url": url}
    tmp.replace(dest)
    return {"status": "ok", "bytes": total, "path": str(dest), "url": url, "content_type": ctype}
