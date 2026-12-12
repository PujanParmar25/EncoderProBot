"""
Media Downloaders:
1. SSRF-safe streaming & resumable HTTP/HTTPS Direct Download Link (DDL) downloader (>4GB supported).
2. Telegram media downloader using Pyrogram stream_media() to avoid Windows WinError 32 file locks.
"""

import asyncio
import logging
import os
import re
import time
from typing import Awaitable, Callable
from urllib.parse import unquote, urlparse

import aiohttp

from .utils import sanitize_filename, validate_ddl_url

logger = logging.getLogger("ENCODERXPRO")


def _extract_filename_from_headers(headers: dict, url: str) -> str:
    cd = headers.get("Content-Disposition") or headers.get("content-disposition") or ""
    m = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', cd, re.IGNORECASE)
    if m:
        return sanitize_filename(unquote(m.group(1)))
    path_name = os.path.basename(urlparse(url).path)
    if path_name:
        return sanitize_filename(unquote(path_name))
    return "ddl_video.mkv"


async def inspect_ddl_url(url: str) -> dict:
    """
    Validate a DDL URL against SSRF and retrieve filename, size, content-type, and range support.
    """
    ok, res = validate_ddl_url(url)
    if not ok:
        raise ValueError(res)

    timeout = aiohttp.ClientTimeout(total=25, connect=10)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.head(res, allow_redirects=True) as resp:
            final_url = str(resp.url)
            ok2, res2 = validate_ddl_url(final_url)
            if not ok2:
                raise ValueError(f"Redirect blocked: {res2}")
            if resp.status >= 400:
                # Some servers reject HEAD; fall back to a 0-byte Range GET
                async with session.get(res, headers={"Range": "bytes=0-0"}, allow_redirects=True) as gresp:
                    final_url = str(gresp.url)
                    ok3, res3 = validate_ddl_url(final_url)
                    if not ok3:
                        raise ValueError(f"Redirect blocked: {res3}")
                    if gresp.status >= 400:
                        raise RuntimeError(f"HTTP {gresp.status} while inspecting URL.")
                    cr = gresp.headers.get("Content-Range", "")
                    total_size = int(cr.split("/")[-1]) if "/" in cr and cr.split("/")[-1].isdigit() else int(gresp.headers.get("Content-Length") or 0)
                    return {
                        "url": final_url,
                        "filename": _extract_filename_from_headers(gresp.headers, final_url),
                        "size": total_size,
                        "content_type": gresp.headers.get("Content-Type", "application/octet-stream"),
                        "accept_ranges": gresp.status == 206 or gresp.headers.get("Accept-Ranges", "").lower() == "bytes",
                    }

            return {
                "url": final_url,
                "filename": _extract_filename_from_headers(resp.headers, final_url),
                "size": int(resp.headers.get("Content-Length") or 0),
                "content_type": resp.headers.get("Content-Type", "application/octet-stream"),
                "accept_ranges": resp.headers.get("Accept-Ranges", "").lower() == "bytes",
            }


async def download_ddl(
    url: str,
    dest_path: str,
    on_progress: Callable[[int, int, float], Awaitable[None]] | None = None,
    cancel_event: asyncio.Event | None = None,
    max_retries: int = 4,
) -> str:
    """
    Streaming, resumable HTTP/HTTPS download supporting >4GB files.
    """
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    ok, clean_url = validate_ddl_url(url)
    if not ok:
        raise ValueError(clean_url)

    chunk_size = 1024 * 1024  # 1 MiB
    attempt = 0

    while True:
        if cancel_event and cancel_event.is_set():
            raise asyncio.CancelledError("Download cancelled by owner.")

        existing = os.path.getsize(dest_path) if os.path.exists(dest_path) else 0
        headers = {"Range": f"bytes={existing}-"} if existing > 0 else {}
        timeout = aiohttp.ClientTimeout(total=None, sock_connect=20, sock_read=60)

        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(clean_url, headers=headers, allow_redirects=True) as resp:
                    ok2, final_err = validate_ddl_url(str(resp.url))
                    if not ok2:
                        raise ValueError(f"Redirect blocked: {final_err}")

                    if resp.status == 416:
                        # Already complete
                        return dest_path
                    if resp.status not in (200, 206):
                        raise RuntimeError(f"DDL download failed with HTTP {resp.status}")

                    if resp.status == 200 and existing > 0:
                        # Server ignored Range; restart from 0
                        existing = 0
                        mode = "wb"
                    else:
                        mode = "ab" if existing > 0 else "wb"

                    content_len = int(resp.headers.get("Content-Length") or 0)
                    total_size = existing + content_len if content_len > 0 else 0
                    downloaded = existing
                    start_t = time.time()
                    last_cb = 0.0

                    with open(dest_path, mode) as f:
                        async for chunk in resp.content.iter_chunked(chunk_size):
                            if cancel_event and cancel_event.is_set():
                                raise asyncio.CancelledError("Download cancelled by owner.")
                            f.write(chunk)
                            downloaded += len(chunk)
                            now = time.time()
                            if on_progress and (now - last_cb >= 2.0):
                                elapsed = max(0.1, now - start_t)
                                speed = (downloaded - existing) / elapsed
                                await on_progress(downloaded, total_size, speed)
                                last_cb = now

                    if on_progress:
                        elapsed = max(0.1, time.time() - start_t)
                        await on_progress(downloaded, total_size or downloaded, (downloaded - existing) / elapsed)
                    return dest_path

        except asyncio.CancelledError:
            raise
        except Exception as e:
            attempt += 1
            if attempt > max_retries:
                raise RuntimeError(f"DDL download failed after {max_retries} retries: {e}") from e
            logger.warning(f"DDL download retry {attempt}/{max_retries} after error: {e}")
            await asyncio.sleep(min(10, 2 * attempt))


async def download_telegram_media(
    client,
    message,
    dest_path: str,
    on_progress: Callable[[int, int, float], Awaitable[None]] | None = None,
    cancel_event: asyncio.Event | None = None,
) -> str:
    """
    Download Telegram media using stream_media() directly to dest_path.
    Avoids Pyrogram's .temp -> shutil.move() WinError 32 lock bug on Windows.
    """
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    media = message.video or message.document
    total_size = getattr(media, "file_size", 0) or 0
    downloaded = 0
    start_t = time.time()
    last_cb = 0.0

    with open(dest_path, "wb") as f:
        async for chunk in client.stream_media(message):
            if cancel_event and cancel_event.is_set():
                raise asyncio.CancelledError("Telegram download cancelled by owner.")
            f.write(chunk)
            downloaded += len(chunk)
            now = time.time()
            if on_progress and (now - last_cb >= 2.5):
                elapsed = max(0.1, now - start_t)
                await on_progress(downloaded, total_size, downloaded / elapsed)
                last_cb = now

    if on_progress:
        elapsed = max(0.1, time.time() - start_t)
        await on_progress(downloaded, total_size or downloaded, downloaded / elapsed)
    return dest_path
